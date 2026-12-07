"""Which copybook fields a program uses in its logic, and what each one means.

A field counts as used when the PROCEDURE DIVISION names it. The meaning comes from, in order:
a note saved in the knowledge store, then the comment lines directly above the field in the
copybook. Fields with no meaningful text are left for the document search.
"""
from __future__ import annotations

import re

from ..documents.search import DocumentIndex, meaning_in_line
from ..parser import normalize
from ..values.working_storage import names_in_code
from .layout import layout_of_copybook

PROCEDURE_WORDS = ("DISPLAY", "CALL", "MOVE", "IF", "GOBACK", "STOP", "PERFORM", "EXEC", "COMPUTE", "GO", "ELSE")
PLACEHOLDER = re.compile(r"[\W_]*|TBD.*|N/?A|TODO.*|\?+", re.IGNORECASE)


def meaningful(text: str, name: str = "") -> bool:
    """True when the text says something about the field: at least two real words, not just its own
    name, not a placeholder (a revision tag such as 'AK124201' does not count)."""
    text = (text or "").strip()
    if len(text) < 8 or text.upper() == name.upper():
        return False
    if len(re.findall(r"[A-Za-z]{3,}", text)) < 2:
        return False
    return PLACEHOLDER.fullmatch(text) is None


def copybook_kind(layout, text: str) -> str:
    """data: declares fields. procedure: holds statements and no fields. empty: neither."""
    if layout.has_data:
        return "data"
    words = {w.upper() for line in normalize(text) for w in line.text.split()}
    return "procedure" if any(w in words for w in PROCEDURE_WORDS) else "empty"


DATA_ENTRY = re.compile(r"^\s*\d\d\s+[A-Z0-9-]+|\bPIC(TURE)?\b", re.IGNORECASE)


SQL_INCLUDE = re.compile(r"EXEC\s+SQL\s+INCLUDE\s+([A-Za-z0-9_-]+)", re.IGNORECASE)


def sql_includes(analysis) -> list[tuple[str, int]]:
    """(member name, program line) for every EXEC SQL INCLUDE, in program order. The statement may run
    over several lines, so the search is on the joined text."""
    numbers = sorted(analysis.program.source_lines)
    whole = "\n".join(analysis.program.source_lines[n] for n in numbers)
    found, seen = [], set()
    for match in SQL_INCLUDE.finditer(whole):
        name = match.group(1).upper()
        if name in seen:
            continue
        seen.add(name)
        index = whole.count("\n", 0, match.start())
        found.append((name, numbers[index]))
    return found


def referenced_names(analysis) -> set[str]:
    """Every data-name-like word used by a statement in the PROCEDURE DIVISION, after copybook expansion.
    Data entries that a copybook placed in the procedure text are declarations, not uses, so they are skipped."""
    statements = [line for p in analysis.program.paragraphs for line in p.source_text.splitlines()
                  if not DATA_ENTRY.search(line)]
    return set(names_in_code("\n".join(statements)))


def comment_above(lines: list[str], line: int) -> str:
    """The comment block directly above a field's line in its copybook (column 7 is '*')."""
    parts: list[str] = []
    index = line - 2  # line numbers are 1-based; the line above is index line-2
    while index >= 0:
        raw = lines[index]
        if len(raw) < 7 or raw[6] != "*":
            break
        raw_content = raw[7:].strip()
        index -= 1
        content = raw_content.strip(" *-=")
        if not content:
            break  # a separator line ends the block: the comments above it belong to something else
        if re.match(r"\d\d\s", content) or " PIC" in content.upper():
            continue  # commented-out data entries are not descriptions
        parts.insert(0, content)
    text = " ".join(parts)
    return text[:300]


def _field(item, notes: dict, lines: list[str], layout, documents) -> dict:
    name = item.name.upper()
    note = notes.get(item.path)
    mentions: list[dict] = []
    if note and meaningful(note["meaning"], name):
        meaning, source = note["meaning"].strip(), "note"
        category = note.get("category", "")
        stale = note.get("fingerprint") not in (None, layout.fingerprint)
    else:
        comment = comment_above(lines, item.line) if item.line else ""
        category, stale = "", False
        if meaningful(comment, name):
            meaning, source = comment, "comment"
        else:
            # No saved note and no comment: the documents are the next place to look.
            mentions = documents.search(name) if documents is not None else []
            found = next((m for m in mentions if m["kind"] == "definition"
                          and meaningful(meaning_in_line(m["text"], name), name)), None)
            if found:
                meaning, source = meaning_in_line(found["text"], name), "document"
            else:
                meaning, source = "", "none"
    return {
        "name": name,
        "path": item.path,
        "level": item.level,
        "pic": item.pic,
        "type": item.type_label,
        "offset": item.offset,
        "length": item.length,
        "meaning": meaning,
        "meaning_source": source,
        "category": category,
        "stale_note": stale,
        "mentions": mentions,
    }


def _procedure_result(name: str, library) -> dict:
    """The procedural copybook analysed like the main program, or the reason it could not be."""
    from .procedure import analyse_procedure_copybook
    try:
        return analyse_procedure_copybook(name, library)
    except ValueError as exc:
        return {"error": str(exc)}


def copybook_usage(analysis, library, knowledge, documents=None) -> list[dict]:
    """One entry per copybook the program copies: its kind, its file, and the fields the program uses.
    `documents` is a DocumentIndex; it is only read when a field has no meaning of its own."""
    if analysis.copybooks is None:
        return []
    referenced = referenced_names(analysis)
    entries: dict[str, dict] = {}
    for use in analysis.copybooks.used:
        key = use.name.upper()
        if key in entries:
            entries[key]["uses"] += 1
            continue
        entries[key] = {"name": key, "source": use.source, "line": use.line, "depth": use.depth,
                        "uses": 1, "kind": "missing", "file": None, "fields": []}
    for name, _statement in sql_includes(analysis):
        if name not in entries:
            entries[name] = {"name": name, "source": "EXEC SQL INCLUDE", "line": None, "depth": 0,
                             "uses": 1, "kind": "missing", "file": None, "fields": []}

    for key, entry in entries.items():
        found = library.resolve(key) if library is not None else None
        if found is None:
            continue
        label, text = found
        layout = layout_of_copybook(key, text)
        entry["file"] = label
        entry["kind"] = copybook_kind(layout, text)
        if entry["source"] == "EXEC SQL INCLUDE" and entry["kind"] == "data":
            entry["kind"] = "dclgen"
        if entry["kind"] == "procedure":
            entry["procedure"] = _procedure_result(key, library)
            continue
        if entry["kind"] not in ("data", "dclgen"):
            continue
        notes = knowledge.get_fields(key) if knowledge is not None else {}
        lines = text.splitlines()
        entry["fields"] = [
            _field(item, notes, lines, layout, documents)
            for item in layout.items
            if item.name.upper() in referenced
        ]
    return list(entries.values())
