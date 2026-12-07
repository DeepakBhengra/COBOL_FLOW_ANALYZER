import json

from src.analyzer.flow_analyzer import trace_execution
from src.copybooks import CopybookLibrary
from src.pipeline import SCHEMA_VERSION, analyze_source

PROGRAM = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. JSONTEST.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-A                 PIC X(01).
       PROCEDURE DIVISION.
       MAIN-PARA.
           COPY NOSUCHBK.
           PERFORM WORK-PARA.
           STOP RUN.
       WORK-PARA.
           MOVE 'Y' TO WS-A.
       UNUSED-PARA.
           MOVE 'N' TO WS-A.
"""


def _analysis():
    library = CopybookLibrary.from_environment(texts={})
    return analyze_source(PROGRAM, "jsontest.cbl", library=library)


def test_warnings_collect_the_missing_copybook_and_the_unreachable_paragraph():
    codes = {w.code: w for w in _analysis().warnings()}
    assert codes["COPYBOOK_MISSING"].severity == "warning"
    assert "NOSUCHBK" in codes["COPYBOOK_MISSING"].message
    assert codes["UNREACHABLE_PARAGRAPH"].paragraph == "UNUSED-PARA"


def test_to_dict_has_a_fixed_schema_and_serialises_to_json():
    data = _analysis().to_dict()
    assert data["schema_version"] == SCHEMA_VERSION
    for key in ("program", "summary", "limits", "warnings", "paragraphs", "call_sites",
                "trace", "data_items", "copybooks", "commarea", "field_meanings"):
        assert key in data
    assert data["summary"]["paragraphs"] == 3
    assert data["copybooks"]["missing"] == ["NOSUCHBK"]
    json.dumps(data)


def test_source_text_is_left_out_unless_asked_for():
    analysis = _analysis()
    light = analysis.to_dict()
    full = analysis.to_dict(include_source=True)
    assert "source" not in light["paragraphs"][0]
    assert "source" not in light
    assert "source" in full["paragraphs"][0]
    assert any("MOVE 'Y' TO WS-A" in line["text"] for line in full["source"])
    assert len(json.dumps(light)) < len(json.dumps(full))


def test_a_trace_that_hits_its_limit_stops_cleanly_and_says_so():
    analysis = _analysis()
    analysis.trace = trace_execution(analysis.program, analysis.analyzer, max_events=2)
    assert analysis.trace[-1].kind == "NOTE"
    assert analysis.trace_truncated is True
    assert analysis.to_dict()["limits"]["trace_truncated"] is True
    assert any(w.code == "TRACE_TRUNCATED" for w in analysis.warnings())


def test_a_saved_analysis_is_rebuilt_after_the_server_forgets_it(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import api.server as server

    monkeypatch.setattr(server, "ANALYSIS_DIR", str(tmp_path))
    client = TestClient(server.app)
    analysed = client.post("/api/analyze", json={"name": "jsontest.cbl", "source": PROGRAM})
    assert analysed.status_code == 200
    analysis_id = analysed.json()["id"]
    assert (tmp_path / f"{analysis_id}.json").exists()

    server._analyses.clear()  # as after a restart
    reloaded = client.get(f"/api/analyses/{analysis_id}/json")
    assert reloaded.status_code == 200
    assert reloaded.json()["summary"]["paragraphs"] == 3
    assert "source" not in reloaded.json()["paragraphs"][0]

    assert client.get("/api/analyses/not-an-id/json").status_code == 404
