"""Tài liệu do harness tự sinh (không qua tác tử, nên không thể bị 'bịa'):
ma trận truy vết (RTM) và SBOM dạng CycloneDX.
"""
from __future__ import annotations

import ast
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .sensors import REQ_ID


def _test_results(workdir: Path) -> dict[str, str]:
    junit = workdir / "evidence" / "junit.xml"
    if not junit.exists():
        return {}
    out = {}
    for case in ET.parse(junit).iter("testcase"):
        status = "KHÔNG ĐẠT" if case.find("failure") is not None or case.find("error") is not None else "ĐẠT"
        for req in REQ_ID.findall(case.get("name", "").replace("_", "-")):
            out[req] = "KHÔNG ĐẠT" if out.get(req) == "KHÔNG ĐẠT" else status
    return out


def _symbols_by_req(path: Path) -> dict[str, list[str]]:
    if not path.exists():
        return {}
    found: dict[str, list[str]] = {}
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            for req in REQ_ID.findall(ast.get_docstring(node) or ""):
                found.setdefault(req, []).append(node.name)
    return found


def write_rtm(workdir: Path) -> None:
    srs = (workdir / "docs/SRS.md").read_text(encoding="utf-8")
    sad = (workdir / "docs/SAD.md").read_text(encoding="utf-8")
    reqs = sorted(set(REQ_ID.findall(srs)))
    code = _symbols_by_req(workdir / "product/src/app.py")
    tests = _symbols_by_req(workdir / "product/tests/test_acceptance.py")
    results = _test_results(workdir)
    rows = []
    for r in reqs:
        design = "có" if r in sad else "THIẾU"
        rows.append(f"| {r} | {design} | {', '.join(code.get(r, [])) or 'THIẾU'} | "
                    f"{', '.join(tests.get(r, [])) or 'THIẾU'} | {results.get(r, 'CHƯA CHẠY')} |")
    (workdir / "docs/RTM.md").write_text(
        "# Ma trận truy vết yêu cầu (RTM)\n\nDo harness tự sinh từ SRS, SAD, mã nguồn và kết quả kiểm thử.\n\n"
        "| Yêu cầu | Thiết kế (SAD) | Mã nguồn | Ca kiểm thử | Kết quả |\n| --- | --- | --- | --- | --- |\n"
        + "\n".join(rows) + "\n", encoding="utf-8")


def write_sbom(workdir: Path) -> None:
    imports: set[str] = set()
    for py in (workdir / "product").rglob("*.py"):
        for node in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                imports.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                imports.add(node.module.split(".")[0])
    import sys
    third_party = sorted(i for i in imports if i not in sys.stdlib_module_names and i != "app")
    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "metadata": {"component": {"type": "library", "name": workdir.name}},
        "components": [{"type": "library", "name": n, "scope": "required" if n != "pytest" else "optional"}
                       for n in third_party],
    }
    (workdir / "docs/SBOM.json").write_text(json.dumps(sbom, indent=2), encoding="utf-8")
