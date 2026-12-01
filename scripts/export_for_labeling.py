"""Export field photos for labeling in CVAT (season-1 disease model, Task 14).

Picks the photos most worth an agronomist's time — the highest disease scores,
the ones the model is least sure about (score near 0.5), and a random sample
for balance — and writes a CVAT "YOLO 1.1" bundle with the current detections
as pre-annotations, so the labeler corrects boxes instead of drawing them all.

Usage (on the hub):
  .venv/bin/python scripts/export_for_labeling.py --db /var/lib/pivoteye/hub.db \
      --data /var/lib/pivoteye/data --out ~/label-2026-12 --since 2026-11-01 --top 200
Then zip the output folder and import it in CVAT as "YOLO 1.1".
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import sqlite3
from datetime import date, datetime, UTC
from pathlib import Path

import cv2

DEFAULT_LABELS = ["late_blight", "early_blight", "virus", "wilt", "flower", "healthy"]


def _candidates(con: sqlite3.Connection, since: datetime | None) -> list[sqlite3.Row]:
    q = ("SELECT id, ts, path, meta_json FROM photos "
         "WHERE kind != 'trap' AND image = 'color' AND processed = 1")
    args: list = []
    if since is not None:
        q += " AND ts >= ?"
        args.append(since.astimezone(UTC).isoformat(timespec="microseconds"))
    return list(con.execute(q, args))


def _score(row) -> float:
    try:
        s = json.loads(row["meta_json"]).get("disease_score")
        return float(s) if s is not None else 0.0
    except (ValueError, TypeError, AttributeError):
        return 0.0


def pick_photos(con: sqlite3.Connection, since: datetime | None, top: int,
                seed: int = 0) -> list[str]:
    """`top` highest scores, then `top` closest to 0.5, then `top` random others."""
    rows = _candidates(con, since)
    by_id = {r["id"]: _score(r) for r in rows}
    chosen: list[str] = []
    for key in (lambda i: -by_id[i], lambda i: abs(by_id[i] - 0.5)):
        rest = sorted((i for i in by_id if i not in chosen), key=lambda i: (key(i), i))
        chosen += rest[:top]
    rest = sorted(i for i in by_id if i not in chosen)
    chosen += random.Random(seed).sample(rest, min(top, len(rest)))
    return chosen


def _resolve(path: str, data_dir: Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() or p.exists() else data_dir / p


def export_for_labeling(con: sqlite3.Connection, data_dir: Path, out_dir: Path,
                        since: datetime | None, top: int, labels: list[str],
                        seed: int = 0) -> int:
    """Write the CVAT YOLO 1.1 bundle; returns the number of images exported."""
    img_dir = Path(out_dir) / "obj_train_data"
    img_dir.mkdir(parents=True, exist_ok=True)
    index = {lab: n for n, lab in enumerate(labels)}
    rows = {r["id"]: r for r in _candidates(con, since)}
    train: list[str] = []
    for pid in pick_photos(con, since, top, seed):
        row = rows[pid]
        src = _resolve(row["path"], Path(data_dir))
        img = cv2.imread(str(src)) if src.exists() else None
        if img is None:
            continue
        h, w = img.shape[:2]
        shutil.copyfile(src, img_dir / f"{pid}.jpg")
        lines = []
        for d in json.loads(row["meta_json"]).get("detections") or []:
            if d.get("label") not in index or not d.get("box"):
                continue
            x0, y0, x1, y1 = d["box"]
            lines.append(f"{index[d['label']]} {(x0 + x1) / 2 / w:.6f} {(y0 + y1) / 2 / h:.6f} "
                         f"{(x1 - x0) / w:.6f} {(y1 - y0) / h:.6f}")
        (img_dir / f"{pid}.txt").write_text("\n".join(lines) + ("\n" if lines else ""))
        train.append(f"obj_train_data/{pid}.jpg")
    out = Path(out_dir)
    (out / "obj.names").write_text("\n".join(labels) + "\n")
    (out / "obj.data").write_text(f"classes = {len(labels)}\ntrain = train.txt\n"
                                  "names = obj.names\nbackup = backup/\n")
    (out / "train.txt").write_text("\n".join(train) + ("\n" if train else ""))
    return len(train)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--since", type=date.fromisoformat, default=None,
                    help="only photos on/after this date (YYYY-MM-DD, UTC)")
    ap.add_argument("--top", type=int, default=200, help="photos per group (x3 total)")
    ap.add_argument("--labels", help="labels.txt (one label per line); default: built-in list")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    labels = (Path(a.labels).read_text().split() if a.labels else DEFAULT_LABELS)
    since = datetime(a.since.year, a.since.month, a.since.day, tzinfo=UTC) if a.since else None
    con = sqlite3.connect(a.db)
    con.row_factory = sqlite3.Row
    n = export_for_labeling(con, Path(a.data), Path(a.out), since, a.top, labels, a.seed)
    print(f"exported {n} photos to {a.out}; zip the folder and import it in CVAT as YOLO 1.1")


if __name__ == "__main__":
    main()
