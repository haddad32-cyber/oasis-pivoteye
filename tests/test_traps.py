import json

import cv2
import numpy as np

from pivoteye.config import load_config
from pivoteye.hub import db
from pivoteye.hub.traps import count_insects
from pivoteye.hub.worker import process_new


def yellow(h=300, w=400):
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = (0, 220, 255)  # BGR yellow
    return img


def test_count_insects_synthetic():
    img = yellow()
    for i in range(7):
        cv2.circle(img, (30 + i * 50, 60), 6, (0, 0, 0), -1)
    cv2.circle(img, (200, 200), 70, (0, 0, 0), -1)  # huge blob ignored
    assert count_insects(img) == 7


def test_count_insects_blank_card():
    assert count_insects(yellow()) == 0


def test_process_new_counts_traps(tmp_path):
    cfg = load_config("farm.example.yaml")
    p = tmp_path / "hub.db"
    db.init_db(p)
    con = db.connect(p)
    img = yellow()
    for i in range(3):
        cv2.circle(img, (40 + i * 60, 80), 6, (0, 0, 0), -1)
    cv2.imwrite(str(tmp_path / "t.jpg"), img)
    con.execute(
        "INSERT INTO photos(id,unit_id,kind,ts,angle,radius_m,pass_id,path,meta_json)"
        " VALUES('t1','trap-1','trap','2026-01-01T00:00:00',NULL,NULL,NULL,?,?)",
        (str(tmp_path / "t.jpg"), json.dumps({"image": "color"})))
    con.commit()

    class NoDet:
        def detect(self, img):
            raise AssertionError("traps must not hit the disease detector")

    assert process_new(con, NoDet(), cfg, tmp_path / "data") == 1
    row = con.execute("SELECT ts, unit_id, count FROM trap_counts").fetchone()
    assert row["unit_id"] == "trap-1" and row["count"] == 3
    assert process_new(con, NoDet(), cfg, tmp_path / "data") == 0
    assert con.execute("SELECT COUNT(*) FROM trap_counts").fetchone()[0] == 1
