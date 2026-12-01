import json
import sqlite3
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from export_for_labeling import export_for_labeling, pick_photos  # noqa: E402

from pivoteye.hub import db  # noqa: E402

LABELS = ["late_blight", "early_blight", "virus", "wilt", "healthy"]


def _make(tmp_path, scores):
    dbp, data = tmp_path / "hub.db", tmp_path / "data"
    db.init_db(dbp)
    data.mkdir()
    con = db.connect(dbp)
    for i, s in enumerate(scores):
        pid = f"cheap-{i:02d}-20261201T100000000-color"
        img = data / f"{pid}.jpg"
        cv2.imwrite(str(img), np.zeros((100, 200, 3), np.uint8))
        meta = {"image": "color", "capture_id": pid[:-6], "processed": True, "disease_score": s,
                "detections": [{"label": "late_blight", "score": s, "box": [20, 10, 60, 50]},
                               {"label": "pest_aphid", "score": 0.9, "box": [0, 0, 10, 10]}]}
        con.execute("INSERT INTO photos(id,unit_id,kind,ts,angle,radius_m,pass_id,path,meta_json,"
                    "image,processed) VALUES(?,?,?,?,?,?,?,?,?,?,1)",
                    (pid, f"cheap-{i:02d}", "cheap", "2026-12-01T10:00:00.000000+00:00", 10.0,
                     50.0, 1, str(img), json.dumps(meta), "color"))
    # rows that must never be exported
    con.execute("INSERT INTO photos(id,unit_id,kind,ts,path,meta_json,image,processed) "
                "VALUES('t-1','trap-1','trap','2026-12-01T10:00:00.000000+00:00','x','{}','color',1)")
    con.execute("INSERT INTO photos(id,unit_id,kind,ts,path,meta_json,image,processed) "
                "VALUES('n-1','smart-1','smart','2026-12-01T10:00:00.000000+00:00','x','{}','nir',1)")
    con.commit()
    return con, data


def test_pick_takes_top_uncertain_and_random_without_duplicates(tmp_path):
    con, _ = _make(tmp_path, [0.95, 0.9, 0.5, 0.48, 0.1, 0.05, 0.0, 0.0])
    ids = pick_photos(con, since=None, top=2, seed=1)
    scores = {r["id"]: json.loads(r["meta_json"])["disease_score"] for r in
              con.execute("SELECT id, meta_json FROM photos WHERE kind='cheap'")}
    picked = [scores[i] for i in ids]
    assert len(ids) == len(set(ids)) == 6            # 2 highest + 2 most uncertain + 2 random
    assert {0.95, 0.9, 0.5, 0.48} <= set(picked)
    assert all(not i.startswith(("t-", "n-")) for i in ids)


def test_export_writes_cvat_yolo_bundle(tmp_path):
    con, data = _make(tmp_path, [0.95, 0.4])
    out = tmp_path / "out"
    n = export_for_labeling(con, data, out, since=None, top=5, labels=LABELS, seed=0)
    assert n == 2
    assert (out / "obj.names").read_text().split() == LABELS
    assert "classes = 5" in (out / "obj.data").read_text()
    imgs = sorted((out / "obj_train_data").glob("*.jpg"))
    assert len(imgs) == 2
    lines = (out / "obj_train_data" / (imgs[0].stem + ".txt")).read_text().split("\n")
    lines = [l for l in lines if l]
    assert len(lines) == 1                           # pest_aphid isn't in LABELS → dropped
    cls, cx, cy, w, h = lines[0].split()
    assert cls == "0"                                # late_blight
    assert [round(float(v), 3) for v in (cx, cy, w, h)] == [0.2, 0.3, 0.2, 0.4]
    train = (out / "train.txt").read_text().split()
    assert all(t.startswith("obj_train_data/") for t in train) and len(train) == 2
