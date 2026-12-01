import json
import sqlite3

import cv2
import numpy as np

from pivoteye.config import load_config
from pivoteye.hub import db
from pivoteye.hub.worker import BATCH, process_new


class NoDet:
    def detect(self, img):
        return []


def _db(tmp_path):
    p = tmp_path / "hub.db"
    db.init_db(p)
    return db.connect(p)


def test_worker_processes_in_batches(tmp_path):
    cfg = load_config("farm.example.yaml")
    con = _db(tmp_path)
    cv2.imwrite(str(tmp_path / "c.jpg"), np.full((20, 20, 3), 90, np.uint8))
    n = BATCH + 50
    for i in range(n):
        for k in ("color", "nir"):
            con.execute(
                "INSERT INTO photos(id,unit_id,kind,ts,angle,radius_m,pass_id,path,meta_json,image)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (f"c{i:04d}-{k}", "cheap-01", "cheap", f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}",
                 10.0, 55.0, 1, str(tmp_path / "c.jpg"),
                 json.dumps({"capture_id": f"c{i:04d}", "image": k}), k))
    con.commit()
    assert process_new(con, NoDet(), cfg, tmp_path / "data") == BATCH
    assert con.execute("SELECT COUNT(*) FROM cells WHERE pass_id=1").fetchone()[0] > 0
    assert process_new(con, NoDet(), cfg, tmp_path / "data") == 50
    assert process_new(con, NoDet(), cfg, tmp_path / "data") == 0
    left = con.execute("SELECT COUNT(*) FROM photos WHERE processed=0").fetchone()[0]
    assert left == 0                                    # siblings were marked too
    m = json.loads(con.execute("SELECT meta_json FROM photos WHERE id='c0000-nir'").fetchone()[0])
    assert m["processed"] is True


def test_rows_already_processed_in_meta_are_skipped(tmp_path):
    cfg = load_config("farm.example.yaml")
    con = _db(tmp_path)
    con.execute(
        "INSERT INTO photos(id,unit_id,kind,ts,angle,radius_m,pass_id,path,meta_json)"
        " VALUES('x','cheap-01','cheap','2026-01-01T00:00:00',1,1,1,'nope.jpg',?)",
        (json.dumps({"image": "color", "processed": True}),))
    con.commit()

    class Boom:
        def detect(self, img):
            raise AssertionError("must not run")

    assert process_new(con, Boom(), cfg, tmp_path / "data") == 0
    assert con.execute("SELECT processed FROM photos").fetchone()[0] == 1


def test_init_db_migrates_old_photos_table(tmp_path):
    p = tmp_path / "old.db"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE photos(id TEXT PRIMARY KEY, unit_id TEXT NOT NULL, kind TEXT NOT NULL,"
                " ts TEXT NOT NULL, angle REAL, radius_m REAL, pass_id INTEGER, path TEXT NOT NULL,"
                " meta_json TEXT NOT NULL)")
    con.execute("INSERT INTO photos VALUES('a','u','cheap','t',NULL,NULL,NULL,'p',?)",
                (json.dumps({"image": "color", "processed": True}),))
    con.execute("INSERT INTO photos VALUES('b','u','cheap','t',NULL,NULL,NULL,'p',?)",
                (json.dumps({"image": "nir"}),))
    con.commit()
    con.close()
    db.init_db(p)
    db.init_db(p)                                        # idempotent
    con = db.connect(p)
    got = {r["id"]: (r["image"], r["processed"]) for r in con.execute("SELECT * FROM photos")}
    assert got == {"a": ("color", 1), "b": ("nir", 0)}
    idx = {r[1] for r in con.execute("PRAGMA index_list(photos)")}
    assert "photos_processed" in idx
