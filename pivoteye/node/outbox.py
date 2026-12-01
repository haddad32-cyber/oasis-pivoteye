"""Store-and-forward outbox: nothing un-sent is ever deleted."""
from __future__ import annotations

import json
import re
import logging
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)
_ID_LEN = 20
_SIDE_TMP = re.compile(r"^\d{20}\.tmp$")


def _id_of(name: str) -> str | None:
    head = name[:_ID_LEN]
    return head if len(head) == _ID_LEN and head.isdigit() else None


class Outbox:
    def __init__(self, root: Path, max_bytes: int):
        self.root = Path(root)
        self.max_bytes = max_bytes
        self.pending = self.root / "pending"
        self.sent = self.root / "sent"
        self.bad = self.root / "bad"
        self.incoming = self.root / "incoming"  # holds the only copy mid-add
        self.scratch = self.root / "scratch"  # cross-device copies; source still exists
        for d in (self.pending, self.sent, self.bad, self.incoming, self.scratch):
            d.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._last = 0
        self._seed_counter()
        self._recover()

    # ---- ids ----
    def _seed_counter(self) -> None:
        # keep ids ordered even if the clock went backwards after a reboot
        for d in (self.pending, self.sent, self.bad, self.incoming):
            for p in d.iterdir():
                i = _id_of(p.name)
                if i is not None:
                    self._last = max(self._last, int(i))

    def _new_id(self) -> str:
        with self._lock:
            self._last = max(time.time_ns(), self._last + 1)
            return f"{self._last:0{_ID_LEN}d}"

    # ---- helpers ----
    @staticmethod
    def _is_sidecar(p: Path) -> bool:
        return p.suffix == ".json" and "_" not in p.stem

    def _sidecars(self, folder: Path) -> list[Path]:
        return sorted(p for p in folder.glob("*.json") if self._is_sidecar(p))

    def _write_sidecar(self, side: Path, info: dict) -> None:
        tmp = side.with_suffix(".tmp")
        with open(tmp, "w") as f:
            f.write(json.dumps(info))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, side)

    def _quarantine(self, side: Path, why: str) -> None:
        log.warning("outbox: quarantining sidecar %s: %s", side.name, why)
        try:
            os.replace(side, self.bad / side.name)
        except OSError:
            log.exception("outbox: could not quarantine %s", side.name)

    def _recover(self) -> None:
        """Reconcile after a crash/power loss. Never deletes photo data."""
        for p in self.scratch.iterdir():  # partial copies; the source still exists
            p.unlink()
        for p in self.pending.iterdir():  # only our own sidecar scratch files
            if _SIDE_TMP.match(p.name):
                p.unlink()
        for p in sorted(self.incoming.iterdir()):  # sole copy of an interrupted add
            dest = self.pending / p.name
            if dest.exists():
                log.warning("outbox: %s already in pending; leaving %s in incoming", dest.name, p)
                continue
            log.warning("outbox: recovering interrupted add %s", p.name)
            os.replace(p, dest)
        self._repair_sidecars()
        sides = {p.stem for p in self._sidecars(self.pending)}
        for p in sorted(self.pending.iterdir()):
            i = _id_of(p.name)
            if i is None or self._is_sidecar(p) or i in sides:
                continue
            log.warning("outbox: adopting sidecar-less file %s", p.name)
            self._write_sidecar(self.pending / f"{i}.json", {
                "meta": {}, "original_name": p.name[_ID_LEN + 1:], "file": p.name})

    def _repair_sidecars(self) -> None:
        for side in self._sidecars(self.pending):
            self._check_sidecar(side)

    def _check_sidecar(self, side: Path) -> dict | None:
        """Return info if the item is intact and pending; fix or quarantine otherwise."""
        try:
            info = json.loads(side.read_text())
            name = info["file"]
            info["meta"]
        except Exception as e:
            self._quarantine(side, f"unreadable ({e!r})")
            return None
        if (self.pending / name).exists():
            return info
        if (self.sent / name).exists():  # crash mid-flush: finish the move
            log.warning("outbox: finishing interrupted flush of %s", side.stem)
            os.replace(side, self.sent / side.name)
        else:
            self._quarantine(side, "data file missing")
        return None

    # ---- API ----
    def add(self, file: Path, meta: dict) -> str:
        file = Path(file)
        item_id = self._new_id()
        name = f"{item_id}_{file.name}"  # underscore distinguishes data from sidecar
        part = self.incoming / name  # separate dir: no filename-suffix ambiguity
        try:
            os.rename(file, part)
        except OSError:  # cross-device: copy to scratch, publish, then drop source
            tmp = self.scratch / name
            shutil.copy2(file, tmp)
            os.replace(tmp, part)
            file.unlink()
        os.replace(part, self.pending / name)
        # sidecar last and atomic: flush only sees complete items; a crash before
        # this leaves a data file that startup recovery adopts.
        self._write_sidecar(self.pending / f"{item_id}.json",
                            {"meta": meta, "original_name": file.name, "file": name})
        return item_id

    def flush(self, send: Callable[[Path, dict], bool]) -> int:
        count = 0
        for side in self._sidecars(self.pending):
            info = self._check_sidecar(side)
            if info is None:
                continue
            data = self.pending / info["file"]
            try:
                ok = bool(send(data, info["meta"]))
            except Exception:
                log.exception("outbox: send raised for item %s", side.stem)
                ok = False
            if not ok:
                break
            shutil.move(str(data), str(self.sent / data.name))
            os.replace(side, self.sent / side.name)
            count += 1
        return count

    def _total(self) -> int:
        return sum(p.stat().st_size for d in (self.pending, self.sent)
                   for p in d.iterdir() if p.is_file())

    def prune(self) -> int:
        """Delete oldest sent files until under max_bytes. Never touches pending."""
        deleted = 0
        total = self._total()
        for p in sorted(q for q in self.sent.iterdir() if q.is_file()):
            if total <= self.max_bytes:
                break
            size = p.stat().st_size
            p.unlink()
            total -= size
            deleted += 1
        return deleted
