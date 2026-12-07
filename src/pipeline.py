"""End-to-end analysis: source text in, every derived view out."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import networkx as nx

from .analyzer.flow_analyzer import ParagraphStatus, build_graph, paragraph_statuses, trace_execution
from .analyzer.reference_analyzer import ReferenceAnalyzer
from .commarea import CommareaReport, analyze_commarea
from .commarea.data_layout import build_layout
from .copybooks import CopybookLibrary, ExpansionResult, expand_copybooks
from .copybooks.knowledge import KnowledgeStore
from .copybooks.meanings import field_meanings
from .models.flow_node import CallSite, ExecEvent, ExternalCall
from .models.program import Program
from .parser import build_paragraphs, normalize, parse_structure, tokenize
from .parser.description import program_description

# Version of the JSON that Analysis.to_dict() returns. Bump it when a field changes meaning or is removed.
SCHEMA_VERSION = 1
# The static execution trace stops after this many events; the result says so.
TRACE_MAX_EVENTS = 1500


@dataclass
class AnalysisWarning:
    severity: str          # error, warning, info
    code: str              # a short stable code, e.g. COPYBOOK_MISSING
    message: str
    paragraph: str | None = None
    line: int | None = None


@dataclass
class Analysis:
    program: Program
    analyzer: ReferenceAnalyzer
    call_sites: list[CallSite] = field(default_factory=list)
    external_calls: list[ExternalCall] = field(default_factory=list)
    graph: nx.DiGraph = field(default_factory=nx.DiGraph)
    statuses: dict[str, ParagraphStatus] = field(default_factory=dict)
    trace: list[ExecEvent] = field(default_factory=list)
    commarea: CommareaReport | None = None
    copybooks: ExpansionResult | None = None
    field_meanings: dict = field(default_factory=dict)   # expanded field path -> saved note
    data_roots: list = field(default_factory=list)       # DATA DIVISION items with sizes and offsets
    data_entries: list = field(default_factory=list)     # raw DATA DIVISION entries (for VALUE clauses)
    library: CopybookLibrary | None = None               # where the COPY members were read from
    knowledge: KnowledgeStore | None = None              # saved field notes, read when the JSON is built

    @property
    def never_called(self) -> list[str]:
        return [n for n, s in self.statuses.items() if s.never_called]

    @property
    def unreachable(self) -> list[str]:
        return [n for n, s in self.statuses.items() if not s.reachable]

    @property
    def trace_truncated(self) -> bool:
        """True when the execution trace hit its event limit and later steps are missing."""
        return bool(self.trace) and self.trace[-1].kind == "NOTE" and self.trace[-1].detail.startswith("Trace stopped")

    def warnings(self) -> list["AnalysisWarning"]:
        """Every problem the analysis noticed, in one list: missing or broken copybooks, COMMAREA findings,
        a truncated trace and paragraphs that can never run."""
        found: list[AnalysisWarning] = []
        if self.copybooks is not None:
            for problem in self.copybooks.problems:
                code = "COPYBOOK_MISSING" if "was not found" in problem else "COPYBOOK_PROBLEM"
                found.append(AnalysisWarning("warning", code, problem))
        if self.commarea is not None:
            for finding in self.commarea.findings:
                if finding.severity in ("error", "warning"):
                    found.append(AnalysisWarning(finding.severity, finding.code, finding.message,
                                                 finding.paragraph, finding.line))
        if self.trace_truncated:
            found.append(AnalysisWarning("warning", "TRACE_TRUNCATED",
                                         f"The execution trace stopped after {len(self.trace) - 1} events; "
                                         "later steps are not shown."))
        if self.library is not None:
            from .copybooks.usage import sql_includes
            for name, _statement in sql_includes(self):
                if self.library.resolve(name) is None:
                    found.append(AnalysisWarning("warning", "DCLGEN_MISSING",
                                                 f"EXEC SQL INCLUDE {name} was not found in the copybook library."))
        for name in self.unreachable:
            found.append(AnalysisWarning("info", "UNREACHABLE_PARAGRAPH",
                                         f"{name} can never be reached from the start of the program.",
                                         paragraph=name))
        return found

    def to_dict(self, include_source: bool = False) -> dict:
        """The whole analysis as plain JSON data with a fixed schema (see SCHEMA_VERSION).

        Source text is left out unless include_source is True, so the result stays small enough to
        send to a model. Use the per-paragraph views to fetch the source of one paragraph at a time."""
        from dataclasses import asdict
        from .commarea import to_dict as commarea_to_dict
        from .copybooks.usage import copybook_usage
        from .documents.search import DocumentIndex
        from .values.local_values import MAX_STEPS

        documents = DocumentIndex()

        program = self.program
        paragraphs = []
        for para in program.paragraphs:
            status = self.statuses.get(para.name)
            entry = {
                "name": para.name,
                "start_line": para.start_line,
                "end_line": para.end_line,
                "reachable": status.reachable if status else None,
                "never_called": status.never_called if status else None,
            }
            if include_source:
                entry["source"] = para.source_text
            paragraphs.append(entry)

        data_items = []
        for root in self.data_roots:
            for item in root.walk():
                data_items.append({
                    "name": item.name.upper(),
                    "level": item.level,
                    "section": item.section,
                    "line": item.line,
                    "pic": item.pic,
                    "usage": item.usage,
                    "occurs": item.occurs,
                    "redefines": item.redefines,
                    "offset": item.offset,
                    "length": item.total_length if item.children else item.element_length,
                    "is_group": bool(item.children),
                })

        warnings = [asdict(w) for w in self.warnings()]
        copybooks = self.copybooks
        result = {
            "schema_version": SCHEMA_VERSION,
            "program": {
                "name": program.name,
                "source_name": program.source_name,
                "line_count": program.line_count,
                "description": program.description,
                "divisions": [asdict(d) for d in program.divisions],
                "sections": [asdict(s) for s in program.sections],
                "data_item_count": program.data_item_count,
            },
            "summary": {
                "paragraphs": len(paragraphs),
                "never_called": len(self.never_called),
                "unreachable": len(self.unreachable),
                "call_sites": len(self.call_sites),
                "external_calls": len(self.external_calls),
                "data_items": len(data_items),
                "warnings": len(warnings),
            },
            "limits": {
                "trace_max_events": TRACE_MAX_EVENTS,
                "trace_truncated": self.trace_truncated,
                "value_trace_max_steps": MAX_STEPS,
                "note": "A per-paragraph value trace reports exhausted=true when it stops at the step limit.",
            },
            "warnings": warnings,
            "paragraphs": paragraphs,
            "call_sites": [asdict(c) for c in self.call_sites],
            "external_calls": [asdict(c) for c in self.external_calls],
            "trace": [asdict(e) for e in self.trace],
            "data_items": data_items,
            "copybooks": {
                "expanded": bool(copybooks and copybooks.expanded),
                "used": copybook_usage(self, self.library, self.knowledge, documents),
                "missing": list(copybooks.missing) if copybooks else [],
                "problems": list(copybooks.problems) if copybooks else [],
                "documents": {"folders": documents.folders, "files_read": documents.files_read},
                "ignored_folders": list(getattr(self.library, "ignored", []) or []),
            },
            "commarea": commarea_to_dict(self.commarea) if self.commarea is not None else None,
            "field_meanings": {str(k): str(v) for k, v in self.field_meanings.items()},
        }
        if include_source:
            result["source"] = [
                {"line": n, "origin": program.line_origin.get(n, ""), "text": text}
                for n, text in sorted(program.source_lines.items())
            ]
        return result


def analyze_source(text: str, source_name: str = "program.cbl",
                   library: CopybookLibrary | None = None,
                   knowledge: KnowledgeStore | None = None) -> Analysis:
    """Analyse program text. COPY statements are expanded from `library`
    (default: the COBOL_COPYBOOKS folders)."""
    if library is None:
        library = CopybookLibrary.from_environment()

    expansion = expand_copybooks(normalize(text), library, source_name)
    lines = expansion.lines

    if expansion.expanded:
        # Line numbers now refer to the expanded text; show that text, with origins.
        source_map = {line.number: line.text for line in lines}
        origins = {line.number: line.origin or "" for line in lines}
        line_count = len(lines)
    else:
        physical = text.expandtabs(8).splitlines()
        source_map = {i: line for i, line in enumerate(physical, start=1)}
        origins = {}
        line_count = len(physical)

    tokens = tokenize(lines)
    structure = parse_structure(tokens)
    paragraphs = build_paragraphs(structure.procedure_blocks)

    for para in paragraphs:
        para.source_text = "\n".join(
            source_map[n] for n in range(para.start_line, para.end_line + 1) if n in source_map)

    program = Program(
        name=structure.program_id,
        source_name=source_name,
        line_count=line_count,
        divisions=structure.divisions,
        sections=structure.sections,
        paragraphs=paragraphs,
        data_item_count=structure.data_item_count,
        procedure_start_line=structure.procedure_start_line,
        source_lines=source_map,
        line_origin=origins,
        description=program_description(text),
    )

    roots, _ = build_layout(structure.data_entries)
    meanings: dict = {}
    if knowledge is not None and expansion.expanded:
        items = [item for root in roots for item in root.walk()]
        meanings = field_meanings(items, program.line_origin, source_name, library, knowledge)

    analyzer = ReferenceAnalyzer(program)
    call_sites = analyzer.call_sites()
    graph = build_graph(program, call_sites)
    return Analysis(
        program=program,
        analyzer=analyzer,
        commarea=analyze_commarea(program, analyzer, structure.data_entries, meanings),
        call_sites=call_sites,
        external_calls=analyzer.external_calls(),
        graph=graph,
        statuses=paragraph_statuses(program, graph, call_sites),
        trace=trace_execution(program, analyzer, TRACE_MAX_EVENTS),
        copybooks=expansion,
        field_meanings=meanings,
        data_roots=roots,
        data_entries=structure.data_entries,
        library=library,
        knowledge=knowledge,
    )


def analyze_file(path: str, copybook_dirs: list[str] | None = None) -> Analysis:
    """Analyse a file. Copybooks are looked up next to the program, in a 'copybooks'
    folder beside it, in `copybook_dirs`, and in the COBOL_COPYBOOKS folders."""
    folder = os.path.dirname(os.path.abspath(path))
    search = [folder, os.path.join(folder, "copybooks")] + list(copybook_dirs or [])
    library = CopybookLibrary.from_environment(extra=search)
    with open(path, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    return analyze_source(text, source_name=os.path.basename(path), library=library)
