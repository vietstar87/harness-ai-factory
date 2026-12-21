"""Nhật ký kiểm toán dạng chuỗi băm (ISO/IEC 27001 A.8.15, ISO/IEC 42001).

Mỗi dòng JSON chứa băm của dòng trước, nên sửa hay xoá một dòng sẽ làm
`verify()` báo lỗi. Đây là bằng chứng "ai làm gì, lúc nào" cho đánh giá viên.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

GENESIS = "0" * 64


class AuditLog:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def _last_hash(self) -> str:
        lines = self.path.read_text(encoding="utf-8").splitlines()
        return json.loads(lines[-1])["hash"] if lines else GENESIS

    def record(self, actor: str, action: str, **details) -> dict:
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "actor": actor,
            "action": action,
            "details": details,
            "prev": self._last_hash(),
        }
        body = json.dumps(entry, ensure_ascii=False, sort_keys=True)
        entry["hash"] = hashlib.sha256(body.encode()).hexdigest()
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
        return entry

    def verify(self) -> bool:
        prev = GENESIS
        for line in self.path.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            digest = entry.pop("hash")
            if entry["prev"] != prev:
                return False
            body = json.dumps(entry, ensure_ascii=False, sort_keys=True)
            if hashlib.sha256(body.encode()).hexdigest() != digest:
                return False
            prev = digest
        return True
