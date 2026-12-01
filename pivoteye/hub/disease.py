"""Suspected disease / pest / flower detection on tiled high-resolution photos."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

DISEASE_LABELS = frozenset({"late_blight", "early_blight", "virus", "wilt"})
PEST_PREFIX = "pest_"
FLOWER_LABEL = "flower"


@dataclass(frozen=True)
class Detection:
    label: str
    score: float
    box: tuple[int, int, int, int]  # x0, y0, x1, y1 in full-image pixels
    suspected: bool


class Detector(Protocol):
    def detect(self, img: np.ndarray) -> list[Detection]: ...


def _starts(length: int, size: int, overlap: int) -> list[int]:
    if length <= size:
        return [0]
    step = size - overlap
    out = list(range(0, length - size, step))
    out.append(length - size)  # last tile flush to the edge
    return out


def tiles(width: int, height: int, size: int = 640,
          overlap: int = 64) -> list[tuple[int, int, int, int]]:
    """(x0, y0, x1, y1) tiles covering the whole image; none exceeds the image."""
    return [(x, y, min(x + size, width), min(y + size, height))
            for y in _starts(height, size, overlap) for x in _starts(width, size, overlap)]


def decode_yolo(output: np.ndarray, conf: float,
                labels: list[str]) -> list[tuple[str, float, tuple[float, float, float, float]]]:
    """Decode YOLOv8-style output [1, 4+nc, N] (cx, cy, w, h, class scores).

    Returns (label, score, (x0, y0, x1, y1)) in the model input's pixel space for
    each candidate whose best class score is at least conf. No NMS here.
    """
    a = np.asarray(output)
    if a.ndim == 3:
        a = a[0]
    a = a.T  # [N, 4+nc]
    scores = a[:, 4:4 + len(labels)]
    cls = scores.argmax(axis=1)
    best = scores[np.arange(len(a)), cls]
    res = []
    for i in np.nonzero(best >= conf)[0]:
        cx, cy, w, h = (float(v) for v in a[i, :4])
        res.append((labels[int(cls[i])], float(best[i]),
                    (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)))
    return res


class OnnxDetector:
    """YOLO-format ONNX model run per tile on CPU, with NMS across all tiles."""

    INPUT = 640

    def __init__(self, model_path, labels: list[str], suspected: bool,
                 conf: float = 0.25, iou: float = 0.45, session=None):
        if session is None:
            import onnxruntime as ort  # lazy: optional "ai" extra
            session = ort.InferenceSession(str(model_path),
                                           providers=["CPUExecutionProvider"])
        self.session = session
        self.input_name = self.session.get_inputs()[0].name
        self.labels = list(labels)
        self.suspected = suspected
        self.conf = conf
        self.iou = iou

    def _run_tile(self, tile: np.ndarray):
        n = self.INPUT
        h, w = tile.shape[:2]
        scale = n / max(h, w)
        nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
        canvas = np.full((n, n, 3), 114, np.uint8)
        canvas[:nh, :nw] = cv2.resize(tile, (nw, nh))
        blob = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        out = self.session.run(None, {self.input_name: blob.transpose(2, 0, 1)[None]})[0]
        return decode_yolo(out, self.conf, self.labels), scale

    def detect(self, img: np.ndarray) -> list[Detection]:
        height, width = img.shape[:2]
        boxes, scores, labs = [], [], []
        for x0, y0, x1, y1 in tiles(width, height, self.INPUT):
            cands, scale = self._run_tile(img[y0:y1, x0:x1])
            for lab, score, (bx0, by0, bx1, by1) in cands:
                fx0, fy0 = x0 + bx0 / scale, y0 + by0 / scale
                fx1, fy1 = x0 + bx1 / scale, y0 + by1 / scale
                boxes.append([fx0, fy0, fx1 - fx0, fy1 - fy0])
                scores.append(score)
                labs.append(lab)
        if not boxes:
            return []
        out = []
        for lab in dict.fromkeys(labs):  # NMS per label so classes never suppress each other
            idx = [i for i, la in enumerate(labs) if la == lab]
            keep = cv2.dnn.NMSBoxes([boxes[i] for i in idx], [scores[i] for i in idx],
                                    self.conf, self.iou)
            for k in np.asarray(keep).flatten():
                i = idx[int(k)]
                x, y, w, h = boxes[i]
                box = (max(0, int(x)), max(0, int(y)),
                       min(width, int(round(x + w))), min(height, int(round(y + h))))
                out.append(Detection(lab, scores[i], box, self.suspected))
        return out


def save_crop(img: np.ndarray, det: Detection, path: Path) -> bool:
    x0, y0, x1, y1 = det.box
    crop = img[max(0, y0):y1, max(0, x0):x1]
    if crop.size == 0:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    return bool(cv2.imwrite(str(path), crop))
