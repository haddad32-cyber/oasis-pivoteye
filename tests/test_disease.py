import json
from dataclasses import replace

import cv2
import numpy as np

from pivoteye.config import load_config
from pivoteye.hub import db
from pivoteye.hub.disease import Detection, decode_yolo, tiles
from pivoteye.hub.worker import process_new


def test_tiles_cover_image():
    w, h = 4608, 2592
    ts = tiles(w, h)
    cover = np.zeros((h, w), bool)
    for x0, y0, x1, y1 in ts:
        assert 0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h
        cover[y0:y1, x0:x1] = True
    assert cover.all()


def test_tiles_small_image_single_tile():
    assert tiles(300, 200) == [(0, 0, 300, 200)]


class FakeDetector:
    def __init__(self, dets, suspected=True):
        self.dets = dets
        self.suspected = suspected

    def detect(self, img):
        return [replace(d, suspected=self.suspected) for d in self.dets]


def test_detections_marked_suspected_by_default():
    cfg = load_config("farm.example.yaml")
    assert cfg.disease_model_is_field_trained is False
    d = FakeDetector([Detection("late_blight", 0.9, (1, 2, 30, 40), True)],
                     suspected=not cfg.disease_model_is_field_trained)
    out = d.detect(np.zeros((50, 50, 3), np.uint8))
    assert out[0].suspected is True


def test_config_field_trained_flag(tmp_path):
    p = tmp_path / "f.yaml"
    p.write_text(open("farm.example.yaml", encoding="utf-8").read()
                 + "disease: {model_is_field_trained: true}\n", encoding="utf-8")
    assert load_config(str(p)).disease_model_is_field_trained is True


def test_decode_yolo_synthetic():
    labels = ["healthy", "late_blight", "flower"]
    out = np.zeros((1, 4 + 3, 4), np.float32)
    out[0, :4, 0] = (100, 200, 40, 20)
    out[0, 5, 0] = 0.8                      # late_blight
    out[0, :4, 1] = (50, 50, 10, 10)
    out[0, 4, 1] = 0.1                      # below conf
    out[0, :4, 2] = (300, 300, 60, 60)
    out[0, 6, 2] = 0.6                      # flower
    res = decode_yolo(out, 0.25, labels)
    assert len(res) == 2
    lab, score, box = res[0]
    assert lab == "late_blight" and abs(score - 0.8) < 1e-6
    assert box == (80.0, 190.0, 120.0, 210.0)
    assert res[1][0] == "flower"


def _setup(tmp_path):
    p = tmp_path / "hub.db"
    db.init_db(p)
    con = db.connect(p)
    img = np.full((100, 120, 3), 90, np.uint8)
    cv2.imwrite(str(tmp_path / "c.jpg"), img)
    for i, k in enumerate(("color", "nir", "thermal")):
        con.execute(
            "INSERT INTO photos(id,unit_id,kind,ts,angle,radius_m,pass_id,path,meta_json)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (f"p{i}", "cheap-01", "cheap", "2026-01-01T00:00:00", 10.0, 55.0, 1,
             str(tmp_path / ("c.jpg" if k == "color" else "missing.jpg")),
             json.dumps({"capture_id": "capA", "image": k})))
    con.commit()
    return con


def test_process_new_end_to_end(tmp_path):
    cfg = load_config("farm.example.yaml")
    con = _setup(tmp_path)
    det = FakeDetector([
        Detection("late_blight", 0.7, (10, 10, 60, 60), True),
        Detection("pest_aphid", 0.5, (20, 20, 40, 40), True),
        Detection("flower", 0.9, (70, 10, 90, 30), True),
        Detection("flower", 0.8, (90, 40, 110, 60), True),
        Detection("healthy", 0.99, (0, 0, 5, 5), True),
        Detection("mystery", 0.99, (0, 0, 5, 5), True)])
    data = tmp_path / "data"
    assert process_new(con, det, cfg, data) == 1
    for r in con.execute("SELECT meta_json FROM photos"):
        m = json.loads(r[0])
        assert m["disease_score"] == 0.7 and m["pest_score"] == 0.5
        assert m["flowers"] == 2 and m["processed"] is True
    m = json.loads(con.execute("SELECT meta_json FROM photos WHERE id='p0'").fetchone()[0])
    assert len(m["detections"]) == 2  # disease + pest only
    assert m["detections"][0]["suspected"] is True
    assert (data / "crops" / "p0" / "0_late_blight.jpg").exists()
    cells = {r["metric"]: r["value"] for r in con.execute("SELECT * FROM cells WHERE pass_id=1")}
    assert cells["disease_score"] == 0.7
    assert process_new(con, det, cfg, data) == 0


def test_process_new_no_detections_scores_zero(tmp_path):
    cfg = load_config("farm.example.yaml")
    con = _setup(tmp_path)
    process_new(con, FakeDetector([]), cfg, tmp_path / "data")
    m = json.loads(con.execute("SELECT meta_json FROM photos WHERE id='p1'").fetchone()[0])
    assert m["disease_score"] == 0.0 and m["pest_score"] == 0.0 and m["flowers"] == 0


def test_process_new_missing_file(tmp_path):
    cfg = load_config("farm.example.yaml")
    con = _setup(tmp_path)
    (tmp_path / "c.jpg").unlink()
    assert process_new(con, FakeDetector([]), cfg, tmp_path / "data") == 1
    m = json.loads(con.execute("SELECT meta_json FROM photos WHERE id='p0'").fetchone()[0])
    assert m["processed"] is True and "error" in m
    assert process_new(con, FakeDetector([]), cfg, tmp_path / "data") == 0
