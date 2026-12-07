"""A copybook that holds procedure statements, analysed the way the main program is: its statements
become one paragraph named after the copybook, and that paragraph gets a summary, business logic,
a flow chart, the Python module and the same warnings, call sites and trace as a program."""
from __future__ import annotations

from ..parser import normalize


class NoStatements(ValueError):
    """The copybook has no statements to analyse."""


class NotStatements(ValueError):
    """The copybook's text could not be read as a paragraph."""


def analyse_procedure_copybook(name: str, library) -> dict:
    from ..business.logic_extraction import extract as extract_logic
    from ..convert.python_gen import generate as generate_python
    from ..pipeline import analyze_source
    from ..summary.paragraph_summary import paragraph_summary

    found = library.resolve(name)
    if found is None:
        raise NoStatements(f"Copybook {name} was not found.")
    body = [line.text.rstrip() for line in normalize(found[1])]
    if not any(line.strip() for line in body):
        raise NoStatements(f"Copybook {name} has no statements.")

    paragraph = name.upper()
    source = "\n".join(
        ["       IDENTIFICATION DIVISION.", f"       PROGRAM-ID. {paragraph}.", "       PROCEDURE DIVISION.",
         f"       {paragraph}."] + ["       " + line for line in body]) + "\n"
    analysis = analyze_source(source, f"{paragraph}.txt", library=library)
    if paragraph not in analysis.program.paragraph_map:
        raise NotStatements(f"Copybook {name} could not be read as statements.")

    summary = paragraph_summary(analysis, paragraph, library=library)
    generated = generate_python(analysis, [paragraph])
    logic = extract_logic(generated["module"], generated["paragraphs"], {})
    para = next((p for p in logic["paragraphs"] if p["name"] == paragraph), None)
    inner = analysis.to_dict()
    return {
        "name": paragraph,
        "summary": summary["summary"] if summary else "",
        "explanation": para["explanation"] if para else [],
        "flow": para["flow"] if para else {"nodes": [], "edges": []},
        "findings": logic["findings"],
        "python": generated["module"],
        "notes": generated["notes"],
        "paragraphs": inner["paragraphs"],
        "call_sites": inner["call_sites"],
        "external_calls": inner["external_calls"],
        "trace": inner["trace"],
        "warnings": inner["warnings"],
    }
