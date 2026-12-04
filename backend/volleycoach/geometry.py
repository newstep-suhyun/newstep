"""각도·거리 계산 도우미. 좌표는 이미지 픽셀 좌표(y는 아래로 증가)."""

from __future__ import annotations

import numpy as np


def angle(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """점 b에서 b→a, b→c 사이 각도(도). 입력은 (..., 2)."""
    v1 = a - b
    v2 = c - b
    cross = v1[..., 0] * v2[..., 1] - v1[..., 1] * v2[..., 0]
    dot = (v1 * v2).sum(-1)
    return np.degrees(np.arctan2(np.abs(cross), dot))


def angle_from_vertical_up(origin: np.ndarray, tip: np.ndarray) -> np.ndarray:
    """origin→tip 벡터가 '위쪽 수직'과 이루는 각도(도). 0이면 똑바로 위."""
    v = tip - origin
    return np.degrees(np.arctan2(np.abs(v[..., 0]), -v[..., 1]))


def dist(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.linalg.norm(a - b, axis=-1)


def midpoint(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return (a + b) / 2.0
