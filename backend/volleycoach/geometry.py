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


def rolling_median(x: np.ndarray, k: int) -> np.ndarray:
    """가운데 기준 창(길이 2k+1) 중앙값."""
    n = len(x)
    return np.array([np.median(x[max(0, i - k):i + k + 1]) for i in range(n)])


def local_lift(y: np.ndarray, k: int) -> np.ndarray:
    """각 시점에서 '앞뒤 k프레임 안의 지면 높이'보다 얼마나 위에 있는지(픽셀, 0 이상).

    지면 기준 = min(이전 k프레임 최댓값, 이후 k프레임 최댓값). 이미지 y는 아래로 증가하므로
    최댓값이 가장 낮은 위치(지면)다. 점프는 앞뒤 모두 지면이 있어 값이 커지고,
    화면 안쪽으로 걸어가며 발 위치가 서서히 올라가는 움직임은 0에 가깝게 나온다.
    """
    n = len(y)
    before = np.array([y[max(0, i - k):i + 1].max() for i in range(n)])
    after = np.array([y[i:i + k + 1].max() for i in range(n)])
    return np.clip(np.minimum(before, after) - y, 0, None)
