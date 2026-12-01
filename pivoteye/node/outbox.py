"""Store-and-forward outbox: nothing un-sent is ever deleted."""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Callable


class Outbox:
    def __init__(self, root: Path, max_bytes: int):
        self.root = Path(root)
        self.max_bytes = max_bytes
        self.pending = self.root / "pending"
        self.sent = self.root / "sent"
        self.pending.mkdir(parents=True, exist_ok=True)
        self.sent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._last = 0

    def _new_id(self) -> str:
        # Zero-padded ns timestamp: sorts chronologically; forced strictly
        # increasing so same-millisecond adds stay unique and ordered.
        with self._lock:
            now = time.time_ns()
            self._last = max(now, self._last + 1)
            return f"{self._last:020d}"

    def add(self, file: Path, meta: dict) -> str:
        file = Path(file)
        while True:
            item_id = self._new_id()
            side = self.pending / f"{item_id}.json"
            if not side.exists() and not (self.sent / side.name).exists():
                break
        name = f"{item_id}_{file.name}"  # underscore distinguishes data from sidecar
        dest = self.pending / name
        shutil.move(str(file), str(dest))
        tmp = self.pending / f"{item_id}.tmp"
        tmp.write_text(json.dumps({"meta": meta, "original_name": file.name, "file": name}))
        os.replace(tmp, side)  # sidecar appears atomically; flush only sees complete items
        return item_id

    @staticmethod
    def _sidecars(folder: Path) -> list[Path]:
        return sorted(p for p in folder.glob("*.json") if "_" not in p.stem)

    def flush(self, send: Callable[[Path, dict], bool]) -> int:
        count = 0
        for side in self._sidecars(self.pending):
            try:
                info = json.loads(side.read_text())
                data = self.pending / info["file"]
                ok = bool(send(data, info["meta"]))
            except Exception:
                ok = False
            if not ok:
                break
            shutil.move(str(data), str(self.sent / data.name))
            shutil.move(str(side), str(self.sent / side.name))
            count += 1
        return count

    def _total(self) -> int:
        return sum(p.stat().st_size for d in (self.pending, self.sent)
                   for p in d.iterdir() if p.is_file())

    def prune(self) -> int:
        """Delete oldest sent items until under max_bytes. Never touches pending."""
        deleted = 0
        total = self._total()
        files = sorted(p for p in self.sent.iterdir() if p.is_file())  # id prefix => oldest first
        for p in files:
            if total <= self.max_bytes:
                break
            size = p.stat().st_size
            p.unlink()
            total -= size
            deleted += 1
        return deleted
