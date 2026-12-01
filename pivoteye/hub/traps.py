"""Insect counting on yellow sticky-trap photos."""
from __future__ import annotations

import cv2
import numpy as np


def count_insects(img: np.ndarray, min_area_px: int = 12, max_area_px: int = 400) -> int:
    """Count dark blobs on the yellow card whose area is within the limits."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    yellow = cv2.inRange(hsv, (15, 80, 120), (40, 255, 255))
    contours, _ = cv2.findContours(yellow, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return 0
    # card region = filled hull of the yellow area, so dark blobs inside it count
    card = np.zeros_like(yellow)
    big = max(contours, key=cv2.contourArea)
    cv2.drawContours(card, [cv2.convexHull(big)], -1, 255, -1)
    dark = cv2.inRange(hsv, (0, 0, 0), (180, 255, 90))
    dark = cv2.bitwise_and(dark, card)
    _, _, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
    areas = stats[1:, cv2.CC_STAT_AREA]
    return int(((areas >= min_area_px) & (areas <= max_area_px)).sum())
