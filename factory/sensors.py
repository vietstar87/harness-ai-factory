"""Cảm biến (feedback controls) của harness.

Mỗi cảm biến nhận ngữ cảnh lần chạy và trả về (đạt?, thông điệp). Thông điệp
được gửi lại cho tác tử ở lần thử sau, nên phải nói rõ cần sửa gì.
Ưu tiên cảm biến tính toán (deterministic); cảm biến suy luận (LLM chấm) chỉ
dùng khi máy không đo được và luôn được ghi nhật ký.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

REQ_ID = re.compile(r"\bREQ-\d{3}\b")
SECRET_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN (RSA|EC|OPENSSH) PRIVATE KEY-----"),
    re.compile(r"(?i)(api[_-]?key|password|secret)\s*=\s*['\"][^'\"]{8,}['\"]"),
]


@dataclass
class Ctx:
    workdir: Path
    templates: Path
    stage: dict
    locks: dict  # đường dẫn -> sha256 lúc khoá
    changed: list[str] = field(default_factory=list)  # tệp tác tử vừa tạo, sửa hoặc xoá
    policy: dict = field(default_factory=dict)  # ngưỡng do người đặt trong pipeline.json


Result = tuple[bool, str]


def _read(ctx: Ctx, rel: str) -> str:
    p = ctx.workdir / rel
    return p.read_text(encoding="utf-8") if p.exists() else ""


def _requirement_ids(ctx: Ctx) -> set[str]:
    return set(REQ_ID.findall(_read(ctx, "docs/SRS.md")))


def doc_complete(ctx: Ctx) -> Result:
    """Mọi mục bắt buộc trong mẫu ISO 15289 có mặt và có nội dung."""
    problems = []
    for out, tpl in ctx.stage.get("templates", {}).items():
        text = _read(ctx, out)
        if not text:
            problems.append(f"{out}: thiếu tệp")
            continue
        headings = [h for h in (ctx.templates / tpl).read_text(encoding="utf-8").splitlines() if h.startswith("## ")]
        for h in headings:
            m = re.search(re.escape(h) + r"\n(.*?)(?=\n## |\Z)", text, re.S)
            if not m or not m.group(1).strip():
                problems.append(f"{out}: mục '{h[3:]}' thiếu hoặc trống")
        if "TODO" in text or "TBD" in text:
            problems.append(f"{out}: còn TODO/TBD")
    return (not problems, "; ".join(problems) or "đủ mục")


def requirements_quality(ctx: Ctx) -> Result:
    """ISO 29148: mỗi yêu cầu có mã duy nhất, dùng 'phải', có tiêu chí chấp nhận."""
    text = _read(ctx, "docs/SRS.md")
    lines = [l for l in text.splitlines() if REQ_ID.search(l) and l.lstrip().startswith(("-", "|"))]
    ids = [REQ_ID.search(l).group() for l in lines if "Given" not in l]
    problems = []
    if not ids:
        problems.append("không có yêu cầu nào dạng REQ-xxx")
    dups = {i for i in ids if ids.count(i) > 1}
    if dups:
        problems.append(f"mã trùng: {sorted(dups)}")
    for l in lines:
        if "Given" not in l and " phải " not in l:
            problems.append(f"yêu cầu không dùng 'phải': {l.strip()[:60]}")
    for i in set(ids):
        if not re.search(rf"{i}.*Given.*When.*Then", text):
            problems.append(f"{i} thiếu tiêu chí Given/When/Then")
    return (not problems, "; ".join(problems) or f"{len(set(ids))} yêu cầu đạt chuẩn")


def design_covers_requirements(ctx: Ctx) -> Result:
    missing = _requirement_ids(ctx) - set(REQ_ID.findall(_read(ctx, "docs/SAD.md")))
    return (not missing, f"SAD chưa ánh xạ: {sorted(missing)}" if missing else "mọi yêu cầu có thành phần")


def tests_cover_requirements(ctx: Ctx) -> Result:
    tests = _read(ctx, "product/tests/test_acceptance.py")
    missing = _requirement_ids(ctx) - set(REQ_ID.findall(tests))
    return (not missing, f"chưa có ca kiểm thử cho: {sorted(missing)}" if missing else "mọi yêu cầu có ca kiểm thử")


def outputs_only(ctx: Ctx) -> Result:
    """Quyền tối thiểu: tác tử chỉ được tạo/sửa đúng các tệp đầu ra của giai đoạn.

    Chặn cả việc sửa tài liệu đã duyệt ở giai đoạn trước, AGENTS.md, hay ca kiểm thử đã khoá.
    """
    allowed = set(ctx.stage["outputs"])
    extra = [p for p in ctx.changed if p not in allowed]
    return (not extra, f"tác tử đã đụng vào tệp ngoài phạm vi giai đoạn: {extra}" if extra else "chỉ sửa đầu ra được giao")


def locked_files_unchanged(ctx: Ctx) -> Result:
    """Chống 'sửa test cho xanh': tệp đã khoá sau duyệt không được đổi."""
    changed = [
        rel for rel, digest in ctx.locks.items()
        if hashlib.sha256((ctx.workdir / rel).read_bytes()).hexdigest() != digest
    ]
    return (not changed, f"tệp đã khoá bị sửa: {changed}" if changed else "tệp khoá nguyên vẹn")


def secret_scan(ctx: Ctx) -> Result:
    hits = []
    for p in (ctx.workdir / "product").rglob("*"):
        if p.is_file():
            text = p.read_text(encoding="utf-8", errors="ignore")
            if any(pat.search(text) for pat in SECRET_PATTERNS):
                hits.append(str(p.relative_to(ctx.workdir)))
    return (not hits, f"nghi lộ bí mật: {hits}" if hits else "không thấy bí mật")


def unit_tests(ctx: Ctx) -> Result:
    product = ctx.workdir / "product"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--junitxml=../evidence/junit.xml", "tests"],
        cwd=product, capture_output=True, text=True, timeout=600,
    )
    (ctx.workdir / "evidence").mkdir(exist_ok=True)
    (ctx.workdir / "evidence" / "pytest.txt").write_text(proc.stdout + proc.stderr, encoding="utf-8")
    tail = (proc.stdout.strip().splitlines() or ["(không có đầu ra)"])[-1]
    return (proc.returncode == 0, tail if proc.returncode == 0 else proc.stdout[-1500:])


def _evidence(ctx: Ctx) -> Path:
    d = ctx.workdir / "evidence"
    d.mkdir(exist_ok=True)
    return d


def sast(ctx: Ctx) -> Result:
    """Phân tích tĩnh bảo mật bằng Bandit (ISO/IEC 27001 A.8.28 lập trình an toàn)."""
    proc = subprocess.run(
        [sys.executable, "-m", "bandit", "-r", "src", "-f", "json", "-q"],
        cwd=ctx.workdir / "product", capture_output=True, text=True, timeout=600,
    )
    if "No module named bandit" in proc.stderr:
        return False, "chưa cài bandit trên máy chạy nhà máy (pip install bandit); không được bỏ qua cảm biến này"
    (_evidence(ctx) / "bandit.json").write_text(proc.stdout, encoding="utf-8")
    try:
        issues = json.loads(proc.stdout).get("results", [])
    except json.JSONDecodeError:
        return False, f"bandit lỗi: {proc.stderr[-500:]}"
    fail_on = set(ctx.policy.get("sast_fail_on", ["MEDIUM", "HIGH"]))
    bad = [i for i in issues if i["issue_severity"] in fail_on]
    msg = "; ".join(f"{i['filename']}:{i['line_number']} {i['test_id']} {i['issue_text']}" for i in bad)
    return (not bad, msg or f"không có lỗi bảo mật mức {sorted(fail_on)} ({len(issues)} cảnh báo thấp)")


def coverage(ctx: Ctx) -> Result:
    """Độ phủ dòng lệnh của mã sản phẩm qua bộ kiểm thử, ngưỡng do người đặt."""
    product, ev = ctx.workdir / "product", _evidence(ctx)
    data = ev / ".coverage"
    run = subprocess.run(
        [sys.executable, "-m", "coverage", "run", f"--data-file={data}", "--source=src", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"],
        cwd=product, capture_output=True, text=True, timeout=600,
    )
    if "No module named coverage" in run.stderr:
        return False, "chưa cài coverage trên máy chạy nhà máy (pip install coverage)"
    subprocess.run([sys.executable, "-m", "coverage", "json", f"--data-file={data}", "-o", str(ev / "coverage.json")],
                   cwd=product, capture_output=True, text=True)
    try:
        report = json.loads((ev / "coverage.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False, f"không đo được độ phủ: {run.stdout[-500:]}"
    pct = report["totals"]["percent_covered"]
    need = ctx.policy.get("coverage_min_percent", 80)
    weak = [f"{f} {v['summary']['percent_covered']:.0f}%" for f, v in report["files"].items() if v["summary"]["percent_covered"] < need]
    ok = pct >= need
    return ok, f"độ phủ {pct:.1f}% (ngưỡng {need}%)" + ("" if ok else f"; tệp thiếu: {weak}")


def architecture_rules(ctx: Ctx) -> Result:
    """Quy tắc kiến trúc kiểm bằng máy: cấm import/lệnh nguy hiểm, mọi mô-đun phải có trong SAD."""
    import ast
    forbidden_imports = set(ctx.policy.get("forbidden_imports", []))
    forbidden_calls = set(ctx.policy.get("forbidden_calls", []))
    sad = _read(ctx, "docs/SAD.md")
    problems = []
    for py in sorted((ctx.workdir / "product" / "src").rglob("*.py")):
        rel = py.relative_to(ctx.workdir / "product").as_posix()
        if py.stem != "__init__" and py.stem not in sad:
            problems.append(f"{rel}: mô-đun '{py.stem}' không có trong SAD")
        try:
            tree = ast.parse(py.read_text(encoding="utf-8"))
        except SyntaxError as e:
            problems.append(f"{rel}: lỗi cú pháp {e}")
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [(node.module or "").split(".")[0]]
            else:
                names = []
            for n in names:
                if n in forbidden_imports:
                    problems.append(f"{rel}:{node.lineno} import bị cấm '{n}'")
            if isinstance(node, ast.Call):
                f = node.func
                name = f.id if isinstance(f, ast.Name) else (
                    f"{f.value.id}.{f.attr}" if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else "")
                if name in forbidden_calls:
                    problems.append(f"{rel}:{node.lineno} lời gọi bị cấm '{name}'")
    return (not problems, "; ".join(problems) or "đúng quy tắc kiến trúc")


def traceability_complete(ctx: Ctx) -> Result:
    """Mỗi yêu cầu xuất hiện trong SAD, ca kiểm thử, mã và RTM."""
    sources = {
        "SAD": _read(ctx, "docs/SAD.md"),
        "test": _read(ctx, "product/tests/test_acceptance.py"),
        "code": _read(ctx, "product/src/app.py"),
        "RTM": _read(ctx, "docs/RTM.md"),
    }
    gaps = [f"{r} thiếu ở {name}" for r in sorted(_requirement_ids(ctx)) for name, txt in sources.items() if r not in txt]
    return (not gaps, "; ".join(gaps) or "truy vết đầy đủ")


def sbom_present(ctx: Ctx) -> Result:
    try:
        data = json.loads(_read(ctx, "docs/SBOM.json") or "{}")
    except json.JSONDecodeError as e:
        return False, f"SBOM không phải JSON: {e}"
    ok = data.get("bomFormat") == "CycloneDX" and "components" in data
    return ok, "SBOM CycloneDX hợp lệ" if ok else "SBOM thiếu bomFormat=CycloneDX hoặc components"


REGISTRY: dict[str, Callable[[Ctx], Result]] = {
    f.__name__: f for f in [
        doc_complete, requirements_quality, design_covers_requirements, tests_cover_requirements,
        outputs_only, locked_files_unchanged, secret_scan, sast, coverage, architecture_rules, unit_tests, traceability_complete, sbom_present,
    ]
}
