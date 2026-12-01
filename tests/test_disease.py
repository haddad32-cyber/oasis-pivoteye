import json
from dataclasses import replace

import cv2
import numpy as np

from pivoteye.config import load_config
from pivoteye.hub import db
from pivoteye.hub.disease import Detection, OnnxDetector, decode_yolo, tiles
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


def test_process_new_forces_suspected_from_config(tmp_path):
    cfg = load_config("farm.example.yaml")
    assert cfg.disease_model_is_field_trained is False
    con = _setup(tmp_path)
    det = FakeDetector([Detection("late_blight", 0.9, (1, 2, 30, 40), False)],
                       suspected=False)
    process_new(con, det, cfg, tmp_path / "data")
    m = json.loads(con.execute("SELECT meta_json FROM photos WHERE id='p0'").fetchone()[0])
    assert m["detections"][0]["suspected"] is True
    trained = replace(cfg, disease_model_is_field_trained=True)
    con.execute("UPDATE photos SET processed=0, meta_json=json_remove(meta_json,'$.processed')")
    con.commit()
    process_new(con, det, trained, tmp_path / "data")
    m = json.loads(con.execute("SELECT meta_json FROM photos WHERE id='p0'").fetchone()[0])
    assert m["detections"][0]["suspected"] is False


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
    assert m["detections"][0]["crop"] == "crops/p0/0_late_blight.jpg"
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


def test_process_new_detector_error_isolated(tmp_path):
    cfg = load_config("farm.example.yaml")
    con = _setup(tmp_path)
    for i, k in enumerate(("color", "nir")):
        con.execute(
            "INSERT INTO photos(id,unit_id,kind,ts,angle,radius_m,pass_id,path,meta_json)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (f"q{i}", "cheap-02", "cheap", "2026-01-01T00:01:00", 100.0, 155.0, 1,
             str(tmp_path / "c.jpg"), json.dumps({"capture_id": "capB", "image": k})))
    con.commit()

    class Flaky:
        n = 0

        def detect(self, img):
            Flaky.n += 1
            if Flaky.n == 2:
                raise RuntimeError("boom")
            return [Detection("late_blight", 0.6, (1, 1, 20, 20), True)]

    assert process_new(con, Flaky(), cfg, tmp_path / "data") == 2
    bad = json.loads(con.execute("SELECT meta_json FROM photos WHERE id='q0'").fetchone()[0])
    assert bad["processed"] is True and "boom" in bad["error"]
    good = json.loads(con.execute("SELECT meta_json FROM photos WHERE id='p0'").fetchone()[0])
    assert good["disease_score"] == 0.6
    n = con.execute("SELECT COUNT(*) FROM cells WHERE metric='disease_score'").fetchone()[0]
    assert n == 1  # aggregation still ran for the good photo


class _In:
    name = "images"


class FakeSession:
    """Returns canned output per call (one call per tile, in tile order)."""

    def __init__(self, per_call, nc=3):
        self.per_call, self.nc, self.calls = per_call, nc, 0

    def get_inputs(self):
        return [_In()]

    def run(self, _names, _feed):
        dets = self.per_call[self.calls] if self.calls < len(self.per_call) else []
        self.calls += 1
        out = np.zeros((1, 4 + self.nc, max(1, len(dets))), np.float32)
        for j, (cx, cy, w, h, cls, sc) in enumerate(dets):
            out[0, :4, j] = (cx, cy, w, h)
            out[0, 4 + cls, j] = sc
        return [out]


LABELS = ["healthy", "late_blight", "flower"]


def test_onnx_tile_origin_mapped_to_full_image():
    img = np.zeros((300, 700, 3), np.uint8)  # tiles: x0=0 and x0=60
    sess = FakeSession([[], [(100, 100, 40, 40, 1, 0.9)]])
    det = OnnxDetector("unused", LABELS, True, session=sess)
    out = det.detect(img)
    assert sess.calls == 2
    assert len(out) == 1 and out[0].label == "late_blight"
    assert out[0].box == (140, 80, 180, 120)


def test_onnx_overlap_duplicates_suppressed():
    img = np.zeros((300, 700, 3), np.uint8)
    # same object at full-image x 300..340: tile0 cx=320, tile1 cx=260
    sess = FakeSession([[(320, 120, 40, 40, 1, 0.9)], [(260, 120, 40, 40, 1, 0.8)]])
    out = OnnxDetector("unused", LABELS, True, session=sess).detect(img)
    assert len(out) == 1 and out[0].box == (300, 100, 340, 140)


def test_onnx_nms_is_per_label():
    img = np.zeros((300, 300, 3), np.uint8)
    sess = FakeSession([[(150, 150, 60, 60, 1, 0.6), (152, 150, 60, 60, 2, 0.9)]])
    out = OnnxDetector("unused", LABELS, True, session=sess).detect(img)
    assert sorted(d.label for d in out) == ["flower", "late_blight"]
