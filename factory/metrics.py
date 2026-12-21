"""Vòng ngoài (ISO 9001 §9.1 đo lường, §10.3 cải tiến liên tục).

Gom audit.jsonl của mọi lần chạy để trả lời: giai đoạn nào tác tử hay phải thử lại,
cảm biến nào hay trượt, bao nhiêu lần phải chuyển cho người, người duyệt từ chối gì,
và chi phí mô hình. Cảm biến trượt nhiều là tín hiệu cần thêm quy tắc vào AGENTS.md
hoặc mẫu tài liệu (dẫn hướng), để tác tử làm đúng ngay lần đầu.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path


def collect(runs_root: Path) -> dict:
    runs = sorted(p.parent for p in runs_root.rglob("audit.jsonl"))
    attempts: dict[str, list[int]] = defaultdict(list)
    sensor_fail: Counter = Counter()
    sensor_total: Counter = Counter()
    escalations: Counter = Counter()
    rejections: list[dict] = []
    cost = 0.0
    done = 0
    for run in runs:
        per_stage: Counter = Counter()
        for line in (run / "audit.jsonl").read_text(encoding="utf-8").splitlines():
            e = json.loads(line)
            d = e["details"]
            if e["action"] == "stage_attempt":
                per_stage[d["stage"]] += 1
                cost += d.get("cost_usd") or 0.0
            elif e["action"] == "sensor":
                sensor_total[d["sensor"]] += 1
                if not d["passed"]:
                    sensor_fail[d["sensor"]] += 1
            elif e["action"] == "escalated_to_human":
                escalations[d["stage"]] += 1
            elif e["action"] == "gate_rejected":
                rejections.append({"run": run.name, "gate": d["gate"], "by": d["by"], "reason": d["reason"]})
            elif e["action"] == "run_completed":
                done += 1
        for stage, n in per_stage.items():
            attempts[stage].append(n)
    return {"runs": len(runs), "completed": done, "attempts": dict(attempts), "sensor_fail": sensor_fail,
            "sensor_total": sensor_total, "escalations": escalations, "rejections": rejections, "cost_usd": cost}


def report(runs_root: Path) -> str:
    m = collect(runs_root)
    lines = [
        "# Báo cáo số liệu nhà máy (vòng cải tiến)", "",
        f"Lần chạy: {m['runs']} · hoàn tất: {m['completed']} · chi phí mô hình: {m['cost_usd']:.2f} USD", "",
        "## Số lần thử theo giai đoạn", "",
        "| Giai đoạn | Lần chạy | Thử trung bình | Thử nhiều nhất | Chuyển cho người |",
        "| --- | --- | --- | --- | --- |",
    ]
    for stage in sorted(m["attempts"]):
        xs = m["attempts"][stage]
        lines.append(f"| {stage} | {len(xs)} | {sum(xs) / len(xs):.1f} | {max(xs)} | {m['escalations'].get(stage, 0)} |")
    lines += ["", "## Cảm biến hay trượt", "", "| Cảm biến | Trượt | Tổng lần chạy | Tỉ lệ trượt |", "| --- | --- | --- | --- |"]
    for name, total in sorted(m["sensor_total"].items(), key=lambda kv: -m["sensor_fail"][kv[0]] / kv[1]):
        fail = m["sensor_fail"][name]
        lines.append(f"| {name} | {fail} | {total} | {100 * fail / total:.0f}% |")
    lines += ["", "## Từ chối ở cổng duyệt", ""]
    lines += [f"- {r['run']} {r['gate']} bởi {r['by']}: {r['reason']}" for r in m["rejections"]] or ["Không có."]
    worst = max(m["sensor_total"], key=lambda n: m["sensor_fail"][n] / m["sensor_total"][n], default=None)
    lines += ["", "## Đề xuất cải tiến harness", ""]
    if worst and m["sensor_fail"][worst]:
        lines.append(f"- Cảm biến `{worst}` trượt nhiều nhất: bổ sung quy tắc hoặc ví dụ tương ứng vào AGENTS.md hay mẫu tài liệu.")
    if m["escalations"]:
        lines.append(f"- {sum(m['escalations'].values())} lần chuyển cho người: xem lại phản hồi cảm biến có đủ rõ để tác tử tự sửa không.")
    if m["rejections"]:
        lines.append("- Người duyệt đã từ chối: biến lý do từ chối lặp lại thành cảm biến tự động.")
    if len(lines) and lines[-1] == "":
        lines.append("Chưa có tín hiệu cần cải tiến.")
    return "\n".join(lines) + "\n"
