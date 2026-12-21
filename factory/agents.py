"""Tác tử AI theo vai trò.

- `ClaudeAgent`: gọi Claude Code ở chế độ không giao diện (`claude -p`), chỉ
  được dùng công cụ đọc/ghi tệp trong thư mục làm việc. Đây là tác tử thật.
- `MockAgent`: tác tử giả lập, sinh đầu ra cố định cho ví dụ "chia tiền hoá
  đơn" để chạy thử toàn bộ dây chuyền mà không tốn chi phí mô hình. Tác tử
  developer cố ý viết sai ở lần thử đầu để minh hoạ vòng lặp tự sửa.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

ROLE_PROMPTS = {
    "analyst": "Bạn là Business Analyst. Viết tài liệu yêu cầu theo ISO/IEC/IEEE 29148. Mỗi yêu cầu có mã REQ-xxx, dùng từ 'phải', và có tiêu chí chấp nhận Given/When/Then.",
    "architect": "Bạn là Kiến trúc sư phần mềm. Viết mô tả kiến trúc theo ISO/IEC/IEEE 42010, ánh xạ mọi REQ-xxx tới thành phần, ghi ADR và mô hình mối đe doạ.",
    "tester": "Bạn là Test Designer. Viết kế hoạch kiểm thử theo ISO/IEC/IEEE 29119-3 và ca kiểm thử pytest; tên mỗi hàm kiểm thử chứa mã yêu cầu (ví dụ test_REQ_001_...) và docstring ghi REQ-xxx.",
    "developer": "Bạn là Developer. Viết mã nguồn cho tới khi mọi ca kiểm thử qua. KHÔNG được sửa tệp kiểm thử. Ghi mã REQ-xxx trong docstring của hàm hiện thực yêu cầu đó.",
    "qa": "Bạn là QA. Chạy và đọc bằng chứng kiểm thử trong evidence/, viết báo cáo kiểm thử theo ISO/IEC/IEEE 29119-3.",
    "release": "Bạn là Release Manager. Viết ghi chú phát hành, hạn chế đã biết và hướng dẫn vận hành.",
}


# Quyền tối thiểu theo vai trò (ISO/IEC 27001 A.8.2). Chỉ developer và qa được chạy pytest;
# không vai trò nào được chạy shell tuỳ ý, mạng hay git.
BASE_TOOLS = ["Read", "Write", "Edit", "Glob", "Grep"]
ROLE_TOOLS = {
    "developer": BASE_TOOLS + ["Bash(python -m pytest:*)"],
    "qa": ["Read", "Write", "Edit", "Glob", "Grep", "Bash(python -m pytest:*)"],
}
DENIED_TOOLS = ["WebFetch", "WebSearch", "Bash(git:*)", "Bash(curl:*)", "Bash(rm:*)"]


def tools_for(role: str) -> list[str]:
    return ROLE_TOOLS.get(role, BASE_TOOLS)


class Agent:
    def __init__(self, role: str):
        self.role = role

    def run(self, stage: dict, workdir: Path, templates: Path, feedback: str, attempt: int) -> dict:
        raise NotImplementedError


class ClaudeAgent(Agent):
    def __init__(self, role: str, model: str | None = None, max_budget_usd: float | None = None):
        super().__init__(role)
        self.model = model
        self.max_budget_usd = max_budget_usd

    def run(self, stage, workdir, templates, feedback, attempt):
        if not shutil.which("claude"):
            raise RuntimeError("Không tìm thấy lệnh 'claude'. Cài Claude Code hoặc dùng --agent mock.")
        tpl_text = "\n\n".join(
            f"### Mẫu cho {out}\n{(templates / tpl).read_text(encoding='utf-8')}"
            for out, tpl in stage.get("templates", {}).items()
        )
        prompt = (
            f"{ROLE_PROMPTS[self.role]}\n\n"
            f"Giai đoạn: {stage['id']} ({stage['iso_process']}).\n"
            f"Đọc AGENTS.md, request.md và các tài liệu trong docs/.\n"
            f"Tạo hoặc cập nhật đúng các tệp: {', '.join(stage['outputs'])}.\n"
            f"Giữ nguyên mọi tiêu đề '## ' của mẫu và điền nội dung thật cho từng mục.\n\n{tpl_text}\n"
        )
        if feedback:
            prompt += f"\nLần thử {attempt}. Cảm biến của harness báo lỗi ở lần trước, hãy sửa:\n{feedback}\n"
        cmd = ["claude", "-p", prompt, "--output-format", "json",
               "--allowedTools", ",".join(tools_for(self.role)),
               "--disallowedTools", ",".join(DENIED_TOOLS),
               "--permission-mode", "acceptEdits"]
        if self.model:
            cmd += ["--model", self.model]
        if self.max_budget_usd:
            cmd += ["--max-budget-usd", str(self.max_budget_usd)]
        proc = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True, timeout=3600)
        try:
            meta = json.loads(proc.stdout)
        except json.JSONDecodeError:
            meta = {"raw": proc.stdout[-2000:], "stderr": proc.stderr[-2000:]}
        if proc.returncode != 0 and not meta.get("result"):
            # Lỗi hạ tầng (thiếu khoá API, hết hạn mức...) không phải lỗi của đầu ra: dừng hẳn để người xử lý.
            raise RuntimeError(f"claude thoát mã {proc.returncode}: {proc.stderr[-500:] or proc.stdout[-500:]}")
        # Ghi vết AI theo ISO/IEC 42001: mô hình, băm lời nhắc, chi phí, số lượt.
        return {"model": self.model or "default", "prompt_sha": _sha(prompt),
                "cost_usd": meta.get("total_cost_usd"), "turns": meta.get("num_turns"),
                "session_id": meta.get("session_id"), "exit": proc.returncode}


class MockAgent(Agent):
    def run(self, stage, workdir, templates, feedback, attempt):
        files = MOCK_OUTPUTS[stage["id"]](attempt)
        for rel, text in files.items():
            p = workdir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return {"model": "mock", "files": list(files)}


def _sha(s: str) -> str:
    import hashlib
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def make_agent(kind: str, role: str, **kw) -> Agent:
    return ClaudeAgent(role, **kw) if kind == "claude" else MockAgent(role)


# ---------------------------------------------------------------- dữ liệu giả lập
def _strs(_):
    return {"docs/StRS.md": """# Đặc tả nhu cầu bên liên quan (StRS)
## Mục đích
Giúp nhóm bạn chia tiền hoá đơn nhanh và công bằng.
## Phạm vi
Thư viện Python, không có giao diện, không lưu dữ liệu.
## Bên liên quan
Người dùng cuối (nhóm bạn), lập trình viên tích hợp thư viện.
## Nhu cầu
- N1: Biết mỗi người phải trả bao nhiêu, kể cả tiền tip.
- N2: Không bị thiếu tiền khi làm tròn.
- N3: Nhận thông báo lỗi dễ hiểu khi nhập sai.
## Ràng buộc
Python 3.10 trở lên, không phụ thuộc thư viện ngoài.
## Thuật ngữ
Tip: tiền boa tính theo phần trăm tổng hoá đơn.
"""}


def _srs(_):
    return {"docs/SRS.md": """# Đặc tả yêu cầu phần mềm (SRS)
## Mục đích
Đặc tả thư viện chia tiền hoá đơn, truy vết từ StRS N1 đến N3.
## Phạm vi
Hàm `split_bill(total, people, tip_percent=0)`.
## Yêu cầu chức năng
- REQ-001 (N1): Hệ thống phải trả về số tiền mỗi người trả, bằng (tổng + tip) chia số người.
- REQ-002 (N2): Hệ thống phải làm tròn lên tới bội số 1.000 đồng để tổng thu không nhỏ hơn hoá đơn.
- REQ-003 (N3): Hệ thống phải báo ValueError khi số người nhỏ hơn 1 hoặc tổng tiền âm.
## Yêu cầu phi chức năng (ISO/IEC 25010)
- REQ-004 (Hiệu năng): Hệ thống phải tính xong trong dưới 1 ms cho mỗi lần gọi.
## Tiêu chí chấp nhận
- REQ-001: Given tổng 300.000, 3 người, tip 10 When gọi split_bill Then trả 110.000.
- REQ-002: Given tổng 100.000, 3 người When gọi split_bill Then trả 34.000.
- REQ-003: Given 0 người When gọi split_bill Then báo ValueError.
- REQ-004: Given 10.000 lần gọi When đo thời gian Then trung bình dưới 1 ms.
"""}


def _sad(_):
    return {"docs/SAD.md": """# Mô tả kiến trúc (SAD)
## Bên liên quan và mối quan tâm
Lập trình viên tích hợp: API đơn giản, không phụ thuộc ngoài.
## Góc nhìn thành phần
Một mô-đun `src/app.py` chứa hàm thuần `split_bill`.
## Ánh xạ yêu cầu tới thành phần
| Yêu cầu | Thành phần |
| --- | --- |
| REQ-001 | app.split_bill |
| REQ-002 | app._round_up |
| REQ-003 | app._validate |
| REQ-004 | app.split_bill (hàm thuần, O(1)) |
## Quyết định kiến trúc (ADR)
ADR-001: Dùng số nguyên đồng thay số thực để tránh sai số làm tròn.
## Mô hình mối đe doạ
Không có mạng, không lưu dữ liệu; rủi ro chính là đầu vào sai kiểu, được chặn bởi REQ-003.
"""}


def _stp(_):
    return {
        "docs/STP.md": """# Kế hoạch và đặc tả kiểm thử (STP)
## Phạm vi kiểm thử
REQ-001 đến REQ-004.
## Chiến lược
Kiểm thử chấp nhận tự động bằng pytest, mỗi yêu cầu ít nhất một ca.
## Ca kiểm thử
| Ca | Yêu cầu |
| --- | --- |
| test_REQ_001_split_with_tip | REQ-001 |
| test_REQ_002_round_up | REQ-002 |
| test_REQ_003_invalid_input | REQ-003 |
| test_REQ_004_performance | REQ-004 |
## Tiêu chí đạt
100% ca kiểm thử qua.
""",
        "product/tests/test_acceptance.py": '''import sys, time
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app import split_bill


def test_REQ_001_split_with_tip():
    """REQ-001"""
    assert split_bill(300_000, 3, 10) == 110_000


def test_REQ_002_round_up():
    """REQ-002"""
    assert split_bill(100_000, 3) == 34_000


@pytest.mark.parametrize("total,people", [(100_000, 0), (-1, 2)])
def test_REQ_003_invalid_input(total, people):
    """REQ-003"""
    with pytest.raises(ValueError):
        split_bill(total, people)


def test_REQ_004_performance():
    """REQ-004"""
    start = time.perf_counter()
    for _ in range(10_000):
        split_bill(123_456, 7, 5)
    assert (time.perf_counter() - start) / 10_000 < 0.001
''',
    }


def _app(attempt):
    rounding = "-(-amount // 1000) * 1000" if attempt > 1 else "round(amount / 1000) * 1000"
    return {"product/src/app.py": f'''"""Thư viện chia tiền hoá đơn."""


def _validate(total: int, people: int) -> None:
    """REQ-003: báo lỗi khi đầu vào không hợp lệ."""
    if people < 1:
        raise ValueError("Số người phải từ 1 trở lên")
    if total < 0:
        raise ValueError("Tổng tiền không được âm")


def _round_up(amount: int) -> int:
    """REQ-002: làm tròn lên tới 1.000 đồng."""
    return {rounding}


def split_bill(total: int, people: int, tip_percent: int = 0) -> int:
    """REQ-001, REQ-004: số tiền mỗi người trả, hàm thuần O(1)."""
    _validate(total, people)
    grand = total * (100 + tip_percent) // 100
    return _round_up(-(-grand // people))
'''}


def _str(_):
    return {"docs/STR.md": """# Báo cáo kiểm thử (STR)
## Tóm tắt
Toàn bộ ca kiểm thử chấp nhận cho REQ-001 đến REQ-004 đã chạy.
## Kết quả chi tiết
Xem evidence/pytest.txt và evidence/junit.xml (bằng chứng gốc do harness lưu).
## Sai lệch và lỗi
Lần hiện thực đầu làm tròn sai (REQ-002), đã sửa ở lần thử thứ hai.
## Kết luận
Đạt tiêu chí trong STP; đề nghị duyệt cổng G3.
"""}


def _rn(_):
    return {"docs/RN.md": """# Ghi chú phát hành (RN)
## Phiên bản
1.0.0
## Thay đổi
Phát hành đầu tiên: split_bill với tip và làm tròn lên 1.000 đồng.
## Hạn chế đã biết
Chỉ hỗ trợ tiền đồng (số nguyên).
## Hướng dẫn cài đặt và vận hành
Sao chép src/app.py vào dự án và gọi split_bill(total, people, tip_percent).
"""}


MOCK_OUTPUTS = {
    "S1-needs": _strs, "S2-requirements": _srs, "S3-architecture": _sad, "S4-test-design": _stp,
    "S5-implementation": _app, "S6-verification": _str, "S7-release": _rn,
}
