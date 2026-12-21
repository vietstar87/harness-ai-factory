"""Bộ điều phối: máy trạng thái 7 giai đoạn với vòng lặp tự sửa và cổng người duyệt.

Vòng lặp trong mỗi giai đoạn (PDCA):
  Plan/Do  -> tác tử tạo đầu ra
  Check    -> mọi cảm biến của giai đoạn chạy
  Act      -> đạt: sang giai đoạn sau (hoặc dừng chờ cổng); không đạt: gửi lỗi
              cho tác tử và thử lại, tối đa `max_attempts` lần rồi chuyển cho người.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path

from . import sensors
from .agents import make_agent
from .audit import AuditLog
from .trace import write_rtm, write_sbom

ROOT = Path(__file__).resolve().parent.parent
PIPELINE = json.loads((ROOT / "factory" / "pipeline.json").read_text(encoding="utf-8"))
TEMPLATES = ROOT / "templates"
HARNESS_OUTPUTS = {"rtm": write_rtm, "sbom": write_sbom}


# Tệp do harness quản lý hoặc do công cụ sinh ra, không tính là thay đổi của tác tử.
HARNESS_OWNED = ("audit.jsonl", "state.json", "approvals/", "evidence/")
NOISE = ("__pycache__", ".pytest_cache")


def snapshot(workdir: Path) -> dict[str, str]:
    out = {}
    for p in workdir.rglob("*"):
        rel = p.relative_to(workdir).as_posix()
        if p.is_file() and not rel.startswith(HARNESS_OWNED) and not any(n in p.parts for n in NOISE):
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class Run:
    def __init__(self, workdir: Path):
        self.dir = workdir
        self.audit = AuditLog(workdir / "audit.jsonl")
        self.state_path = workdir / "state.json"

    # ---------------------------------------------------------------- trạng thái
    @property
    def state(self) -> dict:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def save(self, st: dict) -> None:
        self.state_path.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def create(cls, workdir: Path, request: Path) -> "Run":
        if workdir.exists():
            raise SystemExit(f"{workdir} đã tồn tại")
        (workdir / "docs").mkdir(parents=True)
        shutil.copy(request, workdir / "request.md")
        shutil.copy(ROOT / "AGENTS.md", workdir / "AGENTS.md")
        run = cls(workdir)
        locks = {rel: hashlib.sha256((workdir / rel).read_bytes()).hexdigest() for rel in ("request.md", "AGENTS.md")}
        run.save({"stage": 0, "status": "ready", "locks": locks, "feedback": "", "history": []})
        run.audit.record("factory", "run_created", request=request.name)
        return run

    # ---------------------------------------------------------------- vòng lặp
    def advance(self, agent_kind: str = "mock", **agent_kw) -> str:
        """Chạy tiếp cho tới khi xong, gặp cổng, hoặc phải chuyển cho người."""
        st = self.state
        if st["status"] in ("awaiting_approval", "escalated", "done"):
            return st["status"]
        while st["stage"] < len(PIPELINE["stages"]):
            stage = PIPELINE["stages"][st["stage"]]
            ok = self._run_stage(stage, st, agent_kind, agent_kw)
            if not ok:
                st["status"] = "escalated"
                self.save(st)
                self.audit.record("factory", "escalated_to_human", stage=stage["id"], feedback=st["feedback"])
                return "escalated"
            for rel in stage.get("locks_after", []):
                st["locks"][rel] = hashlib.sha256((self.dir / rel).read_bytes()).hexdigest()
                self.audit.record("harness", "file_locked", path=rel, sha256=st["locks"][rel])
            if stage["gate"]:
                st["status"] = "awaiting_approval"
                self.save(st)
                self._write_gate_packet(stage, st)
                self.audit.record("factory", "gate_opened", gate=stage["gate"], stage=stage["id"])
                return "awaiting_approval"
            st["stage"] += 1
            self.save(st)
        st["status"] = "done"
        self.save(st)
        self.audit.record("factory", "run_completed")
        return "done"

    def _run_stage(self, stage: dict, st: dict, agent_kind: str, agent_kw: dict) -> bool:
        agent = make_agent(agent_kind, stage["agent"], **agent_kw)
        for attempt in range(1, PIPELINE["max_attempts"] + 1):
            before = snapshot(self.dir)
            meta = agent.run(stage, self.dir, TEMPLATES, st["feedback"], attempt)
            after = snapshot(self.dir)
            changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
            self.audit.record(f"agent:{stage['agent']}", "stage_attempt", stage=stage["id"], attempt=attempt, **meta)
            for name in stage.get("harness_outputs", []):
                HARNESS_OUTPUTS[name](self.dir)
            ctx = sensors.Ctx(self.dir, TEMPLATES, stage, st["locks"], changed, PIPELINE.get("policy", {}))
            # Hai cảm biến quyền hạn luôn chạy ở mọi giai đoạn: tác tử chỉ đụng vào đầu ra của mình
            # và không tệp đã khoá nào (yêu cầu gốc, AGENTS.md, ca kiểm thử đã duyệt) bị đổi.
            always = ["outputs_only", "locked_files_unchanged"]
            names = always + [n for n in stage["sensors"] if n not in always]
            results = {name: sensors.REGISTRY[name](ctx) for name in names}
            for name, (passed, msg) in results.items():
                self.audit.record("harness", "sensor", stage=stage["id"], attempt=attempt, sensor=name, passed=passed, message=msg[:500])
            failed = {n: m for n, (p, m) in results.items() if not p}
            st["history"].append({"stage": stage["id"], "attempt": attempt, "failed": list(failed), "ts": time.time()})
            st["last_results"] = {n: {"passed": p, "message": m} for n, (p, m) in results.items()}
            if not failed:
                st["feedback"] = ""
                self.save(st)
                return True
            st["feedback"] = "\n".join(f"- [{n}] {m}" for n, m in failed.items())
            self.save(st)
        return False

    # ---------------------------------------------------------------- cổng duyệt
    def _write_gate_packet(self, stage: dict, st: dict) -> None:
        d = self.dir / "approvals"
        d.mkdir(exist_ok=True)
        rows = "\n".join(
            f"| {n} | {'ĐẠT' if r['passed'] else 'KHÔNG ĐẠT'} | {r['message']} |" for n, r in st["last_results"].items()
        )
        attempts = sum(1 for h in st["history"] if h["stage"] == stage["id"])
        outs = "\n".join(f"- [{o}](../{o})" for o in stage["outputs"] + [
            {"rtm": "docs/RTM.md", "sbom": "docs/SBOM.json"}[h] for h in stage.get("harness_outputs", [])])
        (d / f"{stage['gate']}-packet.md").write_text(f"""# Gói duyệt {stage['gate']} — {stage['id']}

Quy trình ISO: {stage['iso_process']}
Số lần thử của tác tử: {attempts}

## Tài liệu cần đọc
{outs}

## Kết quả cảm biến
| Cảm biến | Kết quả | Chi tiết |
| --- | --- | --- |
{rows}

## Quyết định
Duyệt:   python -m factory approve {self.dir} {stage['gate']} --by "<tên>"
Từ chối: python -m factory reject {self.dir} {stage['gate']} --by "<tên>" --reason "<lý do>"
""", encoding="utf-8")

    def decide(self, gate: str, by: str, approve: bool, reason: str = "") -> None:
        st = self.state
        stage = PIPELINE["stages"][st["stage"]]
        if st["status"] != "awaiting_approval" or stage["gate"] != gate:
            raise SystemExit(f"Không có cổng {gate} đang chờ (trạng thái: {st['status']}, giai đoạn {stage['id']})")
        record = {"gate": gate, "stage": stage["id"], "by": by, "approved": approve, "reason": reason,
                  "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        (self.dir / "approvals" / f"{gate}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        self.audit.record(f"human:{by}", "gate_approved" if approve else "gate_rejected", **record)
        if approve:
            st["stage"] += 1
            st["feedback"] = ""
        else:
            st["feedback"] = f"- [người duyệt {by}] {reason}"
        st["status"] = "ready"
        self.save(st)

    def resume_after_escalation(self, by: str, note: str) -> None:
        st = self.state
        if st["status"] != "escalated":
            raise SystemExit("Lần chạy không ở trạng thái chuyển cho người")
        st["status"] = "ready"
        st["feedback"] += f"\n- [hướng dẫn của {by}] {note}"
        self.save(st)
        self.audit.record(f"human:{by}", "escalation_resolved", note=note)
