"""Dòng lệnh của nhà máy.

  python -m factory new runs/chia-tien --request examples/calculator/request.md
  python -m factory run runs/chia-tien [--agent claude --model claude-sonnet-5-5 --max-budget-usd 5]
  python -m factory approve runs/chia-tien G1 --by "Viet"
  python -m factory reject  runs/chia-tien G1 --by "Viet" --reason "REQ-002 chưa rõ"
  python -m factory resume  runs/chia-tien --by "Viet" --note "dùng số nguyên"
  python -m factory status  runs/chia-tien
  python -m factory verify  runs/chia-tien
  python -m factory metrics runs [-o metrics.md]
"""
import argparse
import json
import sys
from pathlib import Path

from .orchestrator import PIPELINE, Run

MESSAGES = {
    "awaiting_approval": "Dừng ở cổng duyệt. Đọc gói duyệt trong approvals/ rồi approve hoặc reject.",
    "escalated": "Tác tử không đạt sau số lần thử tối đa. Đọc state.json (feedback) rồi resume với hướng dẫn.",
    "done": "Hoàn tất. Toàn bộ hồ sơ nằm trong docs/, bằng chứng trong evidence/, nhật ký trong audit.jsonl.",
}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="factory")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("new"); a.add_argument("run"); a.add_argument("--request", required=True)
    a = sub.add_parser("run"); a.add_argument("run"); a.add_argument("--agent", choices=["mock", "claude"], default="mock")
    a.add_argument("--model"); a.add_argument("--max-budget-usd", type=float)
    for name in ("approve", "reject"):
        a = sub.add_parser(name); a.add_argument("run"); a.add_argument("gate"); a.add_argument("--by", required=True)
        a.add_argument("--reason", default="", required=(name == "reject"))
    a = sub.add_parser("resume"); a.add_argument("run"); a.add_argument("--by", required=True); a.add_argument("--note", required=True)
    a = sub.add_parser("status"); a.add_argument("run")
    a = sub.add_parser("verify"); a.add_argument("run")
    a = sub.add_parser("metrics"); a.add_argument("run", help="thư mục chứa các lần chạy"); a.add_argument("-o", "--output")
    args = p.parse_args(argv)
    wd = Path(args.run)

    if args.cmd == "new":
        Run.create(wd, Path(args.request)); print(f"Đã tạo {wd}")
    elif args.cmd == "run":
        kw = {} if args.agent == "mock" else {"model": args.model, "max_budget_usd": args.max_budget_usd}
        status = Run(wd).advance(args.agent, **kw)
        st = Run(wd).state
        print(f"[{status}] giai đoạn {PIPELINE['stages'][min(st['stage'], 6)]['id']}: {MESSAGES.get(status, '')}")
        return 0 if status in ("done", "awaiting_approval") else 2
    elif args.cmd in ("approve", "reject"):
        Run(wd).decide(args.gate, args.by, args.cmd == "approve", args.reason); print(f"{args.cmd} {args.gate} bởi {args.by}")
    elif args.cmd == "resume":
        Run(wd).resume_after_escalation(args.by, args.note); print("Đã ghi hướng dẫn, chạy lại bằng lệnh run")
    elif args.cmd == "status":
        print(json.dumps(Run(wd).state, ensure_ascii=False, indent=2))
    elif args.cmd == "metrics":
        from .metrics import report
        text = report(wd)
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8"); print(f"Đã ghi {args.output}")
        else:
            print(text)
    elif args.cmd == "verify":
        ok = Run(wd).audit.verify(); print("Nhật ký kiểm toán nguyên vẹn" if ok else "NHẬT KÝ ĐÃ BỊ SỬA"); return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
