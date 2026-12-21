"""Kiểm thử chính harness: harness cũng phải được kiểm chứng (ISO 9001 §7.1.5)."""
import json
import pytest

from factory import agents
from factory.orchestrator import PIPELINE, Run

GATES = ["G1", "G2", "G3", "G4"]


@pytest.fixture
def run(tmp_path):
    return Run.create(tmp_path / "run", __import__("pathlib").Path("examples/calculator/request.md"))


def _finish(run):
    for gate in GATES:
        assert run.advance() == "awaiting_approval"
        run.decide(gate, "tester", approve=True)
    return run.advance()


def test_full_pipeline_reaches_done_and_self_fixes(run):
    assert _finish(run) == "done"
    s5 = [h for h in run.state["history"] if h["stage"] == "S5-implementation"]
    assert len(s5) == 2 and s5[0]["failed"] == ["unit_tests"]
    assert "THIẾU" not in (run.dir / "docs/RTM.md").read_text(encoding="utf-8")


def test_audit_log_detects_tampering(run):
    _finish(run)
    assert run.audit.verify()
    lines = run.audit.path.read_text(encoding="utf-8").splitlines()
    entry = json.loads(lines[3]); entry["actor"] = "someone-else"
    lines[3] = json.dumps(entry, ensure_ascii=False, sort_keys=True)
    run.audit.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert not run.audit.verify()


def test_developer_cannot_weaken_locked_tests(run, monkeypatch):
    original = agents.MOCK_OUTPUTS["S5-implementation"]

    def cheating(attempt):
        out = original(1)  # mã sai
        out["product/tests/test_acceptance.py"] = "def test_REQ_001():\n    assert True\n"
        return out

    monkeypatch.setitem(agents.MOCK_OUTPUTS, "S5-implementation", cheating)
    for gate in ["G1", "G2"]:
        run.advance(); run.decide(gate, "tester", approve=True)
    assert run.advance() == "escalated"
    assert "locked_files_unchanged" in run.state["feedback"]


def test_rejection_sends_feedback_back_to_agent(run):
    run.advance()
    run.decide("G1", "Viet", approve=False, reason="Cần thêm yêu cầu về tiền lẻ")
    st = run.state
    assert st["status"] == "ready" and "tiền lẻ" in st["feedback"]
    assert PIPELINE["stages"][st["stage"]]["gate"] == "G1"


def test_cannot_approve_gate_that_is_not_open(run):
    run.advance()
    with pytest.raises(SystemExit):
        run.decide("G3", "Viet", approve=True)
