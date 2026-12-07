from src.copybooks import CopybookLibrary
from src.copybooks.knowledge import KnowledgeStore
from src.copybooks.usage import meaningful
from src.pipeline import analyze_source

ACCT = """      * ACCOUNT RECORD
       01  ACCT-REC.
      * ACCOUNT BALANCE IN PENNIES, AS POSTED TONIGHT
           05  ACCT-BAL             PIC S9(9) COMP-3.
           05  ACCT-NAME            PIC X(20).
           05  ACCT-FLAG            PIC X(1).
      * TBD
           05  ACCT-NOTE            PIC X(4).
"""

PROGRAM = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. USAGETST.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-A                 PIC X(01).
       PROCEDURE DIVISION.
       MAIN-PARA.
           COPY ACCT.
           IF ACCT-BAL > 0
              MOVE 'Y' TO ACCT-FLAG
           END-IF.
           STOP RUN.
"""


def _entry(analysis, name):
    return next(c for c in analysis.to_dict()["copybooks"]["used"] if c["name"] == name)


def test_only_the_fields_the_logic_uses_are_listed(tmp_path):
    library = CopybookLibrary.from_environment(texts={"ACCT": ACCT})
    analysis = analyze_source(PROGRAM, "usagetst.cbl", library=library,
                              knowledge=KnowledgeStore(str(tmp_path / "k.db")))
    names = [f["name"] for f in _entry(analysis, "ACCT")["fields"]]
    assert names == ["ACCT-BAL", "ACCT-FLAG"]


def test_a_saved_note_is_the_meaning_and_wins_over_a_comment(tmp_path):
    store = KnowledgeStore(str(tmp_path / "k.db"))
    store.upsert_field("ACCT", "ACCT-REC.ACCT-BAL", "Balance held in pennies after tonight's posting",
                       "", [], None)
    library = CopybookLibrary.from_environment(texts={"ACCT": ACCT})
    analysis = analyze_source(PROGRAM, "usagetst.cbl", library=library, knowledge=store)
    bal = next(f for f in _entry(analysis, "ACCT")["fields"] if f["name"] == "ACCT-BAL")
    assert bal["meaning_source"] == "note"
    assert bal["meaning"].startswith("Balance held")


def test_a_comment_above_the_field_is_used_when_no_note_exists(tmp_path):
    library = CopybookLibrary.from_environment(texts={"ACCT": ACCT})
    analysis = analyze_source(PROGRAM, "usagetst.cbl", library=library,
                              knowledge=KnowledgeStore(str(tmp_path / "k.db")))
    bal = next(f for f in _entry(analysis, "ACCT")["fields"] if f["name"] == "ACCT-BAL")
    assert bal["meaning_source"] == "comment"
    assert "BALANCE IN PENNIES" in bal["meaning"]


def test_placeholders_and_revision_tags_are_not_meanings():
    assert not meaningful("TBD", "ACCT-NOTE")
    assert not meaningful("AK124201", "ACCT-NOTE")
    assert not meaningful("ACCT-NOTE", "ACCT-NOTE")
    assert meaningful("Account balance held in pennies", "ACCT-BAL")


def test_a_procedural_copybook_gets_the_same_results_as_a_program():
    abend = "       DISPLAY 'BAD RETURN'.\n       STOP RUN.\n"
    program = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. PROCUSE.
       PROCEDURE DIVISION.
       MAIN-PARA.
           COPY ABEND.
           GOBACK.
"""
    library = CopybookLibrary.from_environment(texts={"ABEND": abend})
    analysis = analyze_source(program, "procuse.cbl", library=library)
    entry = _entry(analysis, "ABEND")
    assert entry["kind"] == "procedure"
    result = entry["procedure"]
    assert result["name"] == "ABEND"
    assert "ABEND" in [p["name"] for p in result["paragraphs"]]
    assert result["python"] and "trace" in result and "warnings" in result


def test_a_document_definition_is_the_meaning_when_the_copybook_has_none(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "glossary.txt").write_text(
        "Field glossary\n"
        "ACCT-NOTE means the teller's note on the account\n"
        "The nightly run is described in the ops guide.\n", encoding="utf-8")
    monkeypatch.setattr("src.documents.search.DOCUMENT_DIR", str(docs))
    library = CopybookLibrary.from_environment(texts={"ACCT": ACCT})
    analysis = analyze_source(PROGRAM.replace("MOVE 'Y' TO ACCT-FLAG", "MOVE ACCT-NOTE TO WS-A"),
                              "usagetst.cbl", library=library, knowledge=KnowledgeStore(str(tmp_path / "k.db")))
    note = next(f for f in _entry(analysis, "ACCT")["fields"] if f["name"] == "ACCT-NOTE")
    assert note["meaning_source"] == "document"
    assert note["meaning"] == "the teller's note on the account"
    assert note["mentions"][0]["kind"] == "definition"
    assert note["mentions"][0]["file"] == "glossary.txt"


def test_a_word_document_is_searched_too(tmp_path, monkeypatch):
    import zipfile
    docs = tmp_path / "docs"
    docs.mkdir()
    with zipfile.ZipFile(docs / "spec.docx", "w") as archive:
        archive.writestr("word/document.xml",
                         "<w:document><w:body><w:p><w:r><w:t>ACCT-FLAG means the account is frozen</w:t>"
                         "</w:r></w:p></w:body></w:document>")
    monkeypatch.setattr("src.documents.search.DOCUMENT_DIR", str(docs))
    library = CopybookLibrary.from_environment(texts={"ACCT": ACCT})
    analysis = analyze_source(PROGRAM, "usagetst.cbl", library=library,
                              knowledge=KnowledgeStore(str(tmp_path / "k.db")))
    flag = next(f for f in _entry(analysis, "ACCT")["fields"] if f["name"] == "ACCT-FLAG")
    assert flag["meaning"] == "the account is frozen"
    assert flag["meaning_source"] == "document"


def test_a_mention_without_a_definition_is_listed_but_not_used_as_a_meaning(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "ops.md").write_text("Check ACCT-NOTE in the nightly run.\n", encoding="utf-8")
    monkeypatch.setattr("src.documents.search.DOCUMENT_DIR", str(docs))
    library = CopybookLibrary.from_environment(texts={"ACCT": ACCT})
    analysis = analyze_source(PROGRAM.replace("MOVE 'Y' TO ACCT-FLAG", "MOVE ACCT-NOTE TO WS-A"),
                              "usagetst.cbl", library=library, knowledge=KnowledgeStore(str(tmp_path / "k.db")))
    note = next(f for f in _entry(analysis, "ACCT")["fields"] if f["name"] == "ACCT-NOTE")
    assert note["meaning_source"] == "none"
    assert note["mentions"] and note["mentions"][0]["kind"] == "mention"


def test_listings_and_code_lines_are_not_definitions():
    from src.documents.search import DocumentIndex
    import os, tempfile
    folder = tempfile.mkdtemp()
    with open(os.path.join(folder, "listing.txt"), "w", encoding="utf-8") as h:
        h.write("021770 793110 IF = SPACES ROR07289 8388 IMP\n"
                "026755: MOVE ACCT-NOTE TO WS-A\n"
                "ACCT-NOTE means the teller's note on the account\n")
    hits = DocumentIndex([folder]).search("ACCT-NOTE")
    kinds = [h["kind"] for h in hits]
    assert kinds.count("definition") == 1
    assert [h["text"] for h in hits if h["kind"] == "definition"][0].startswith("ACCT-NOTE means")


def test_a_folder_named_in_the_environment_outside_the_application_is_ignored(tmp_path, monkeypatch):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    monkeypatch.setenv("COBOL_COPYBOOKS", str(outside))
    library = CopybookLibrary.from_environment()
    assert library.ignored == [str(outside)]


def test_an_exec_sql_include_is_a_dclgen_with_its_fields_and_a_missing_one_is_a_warning():
    dclgen = "       01  DCL-ACCT.\n           10  DCL-ACCT-NO  PIC X(10).\n"
    program = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. SQLUSE.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
           EXEC SQL
                INCLUDE ACCTDCL
           END-EXEC.
           EXEC SQL
                INCLUDE NOTTHERE
           END-EXEC.
       PROCEDURE DIVISION.
       MAIN-PARA.
           MOVE DCL-ACCT-NO TO WS-X.
           STOP RUN.
"""
    library = CopybookLibrary.from_environment(texts={"ACCTDCL": dclgen})
    analysis = analyze_source(program, "sqluse.cbl", library=library)
    entry = _entry(analysis, "ACCTDCL")
    assert entry["kind"] == "dclgen"
    assert [f["name"] for f in entry["fields"]] == ["DCL-ACCT-NO"]
    assert any(w.code == "DCLGEN_MISSING" and "NOTTHERE" in w.message for w in analysis.warnings())
