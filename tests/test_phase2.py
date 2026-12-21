"""Pha 2: cảm biến SAST, độ phủ, kiến trúc và báo cáo vòng ngoài."""
from pathlib import Path

import pytest

from factory import agents
from factory.metrics import report
from factory.orchestrator import Run

REQUEST = Path("examples/calculator/request.md")
GOOD_APP = agents.MOCK_OUTPUTS["S5-implementation"](2)["product/src/app.py"]


@pytest.fixture
def run(tmp_path):
    return Run.create(tmp_path / "runs" / "r1", REQUEST)


def _to_implementation(run):
    for gate in ("G1", "G2"):
        run.advance(); run.decide(gate, "tester", approve=True)


def _always(app_source):
    return lambda attempt: {"product/src/app.py": app_source}


@pytest.mark.parametrize("bad_code, sensor, expect", [
    ("\ndef _debug(s):\n    return eval(s)\n", "sast", "B307"),
    ("\nimport subprocess\n", "architecture_rules", "subprocess"),
    ("\ndef unused(a):\n" + "".join(f"    x{i} = a + {i}\n" for i in range(60)) + "    return a\n",
     "coverage", "ngưỡng 80%"),
])
def test_implementation_sensors_block_bad_code(run, monkeypatch, bad_code, sensor, expect):
    monkeypatch.setitem(agents.MOCK_OUTPUTS, "S5-implementation", _always(GOOD_APP + bad_code))
    _to_implementation(run)
    assert run.advance() == "escalated"
    assert sensor in run.state["feedback"] and expect in run.state["feedback"]


def test_module_missing_from_architecture_is_blocked(run, monkeypatch):
    def extra_module(attempt):
        return {"product/src/app.py": GOOD_APP, "product/src/helpers.py": "X = 1\n"}

    monkeypatch.setitem(agents.MOCK_OUTPUTS, "S5-implementation", extra_module)
    _to_implementation(run)
    assert run.advance() == "escalated"
    assert "architecture_rules" in run.state["feedback"] and "'helpers' không có trong SAD" in run.state["feedback"]


def test_metrics_report_points_at_weakest_sensor(run):
    for gate in ("G1", "G2", "G3", "G4"):
        run.advance(); run.decide(gate, "tester", approve=True)
    run.advance()
    text = report(run.dir.parent)
    assert "Lần chạy: 1 · hoàn tất: 1" in text
    assert "| S5-implementation | 1 | 2.0 | 2 | 0 |" in text
    assert "`unit_tests` trượt nhiều nhất" in text
