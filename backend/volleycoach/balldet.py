"""학습한 공 판별기: 색+움직임 후보 하나하나가 진짜 배구공인지 0~1 점수를 매긴다.

색과 움직임만 보는 규칙은 노란 운동화·바닥에 굴러다니는 공·움직이는 팔다리도 공으로 잡는다.
우리 경기 영상 9개(낮은 카메라)와 높은 카메라 영상 1개에서 포물선으로 매끈하게 날아간 후보를 '공',
나머지를 '공 아님'으로 자동 표시해 학습한 판별기(경사 부스팅 나무 300개)다.
나무는 volleycoach/assets/ball_hgb.npz 에 숫자 배열로 저장돼 있어 scikit-learn 없이 numpy로 계산한다.
남겨 둔 시험 영상에서 진짜 공의 82~89%를 남기고 가짜 후보를 약 100분의 1로 줄였다.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

MODEL = Path(__file__).resolve().parent / "assets" / "ball_hgb.npz"
PATCH = 20            # 후보 주변을 이 크기(픽셀)로 줄여 판별기에 넣는다
WIDTH = 1280          # 학습한 화면 너비: 다른 크기면 이 너비로 맞춰 후보를 찾는다
MOTION = 12           # 앞뒤 화면과 밝기가 이만큼 넘게 달라야 '움직임'
AREA = (4, 800)       # 후보 넓이(픽셀, 1280 너비 기준)

_trees = None


def _load():
    global _trees
    if _trees is None:
        if not MODEL.exists():
            return None
        z = np.load(MODEL)
        _trees = {k: z[k] for k in z.files}
    return _trees


def available() -> bool:
    return _load() is not None


def score(X: np.ndarray) -> np.ndarray:
    """특징 행렬 (n, 1602) -> 공일 확률 (n,)."""
    m = _load()
    n = len(X)
    if n == 0:
        return np.zeros(0)
    T = len(m["feat"])
    node = np.zeros((T, n), np.int64)
    ti = np.arange(T)[:, None]
    for _ in range(int(m["depth"]) + 1):
        lf = m["leaf"][ti, node]
        if lf.all():
            break
        f = m["feat"][ti, node].astype(np.int64)
        go_left = X[np.arange(n)[None, :], f] <= m["thr"][ti, node]
        nxt = np.where(go_left, m["left"][ti, node], m["right"][ti, node]).astype(np.int64)
        node = np.where(lf, node, nxt)
    raw = float(m["base"]) + m["val"][ti, node].sum(0)
    return 1.0 / (1.0 + np.exp(-raw))


def _patch(img: np.ndarray, d: np.ndarray, x: float, y: float, r: float) -> np.ndarray:
    s = int(max(8, r * 2.5))
    x0, y0 = int(x - s / 2), int(y - s / 2)
    H, W = img.shape[:2]
    if x0 < 0 or y0 < 0 or x0 + s > W or y0 + s > H:
        img = cv2.copyMakeBorder(img, s, s, s, s, cv2.BORDER_CONSTANT)
        d = cv2.copyMakeBorder(d, s, s, s, s, cv2.BORDER_CONSTANT)
        x0 += s
        y0 += s
    a = cv2.resize(img[y0:y0 + s, x0:x0 + s], (PATCH, PATCH), interpolation=cv2.INTER_AREA)
    b = cv2.resize(d[y0:y0 + s, x0:x0 + s], (PATCH, PATCH), interpolation=cv2.INTER_AREA)
    return np.dstack([a, b])


def features(patches, area, bw, bh) -> np.ndarray:
    P = np.asarray(patches, np.float32) / 255.0
    rgb = P[..., :3] - P[..., :3].mean(axis=(1, 2), keepdims=True)     # 밝기·조명 차이를 지운다
    extra = np.stack([np.log(np.asarray(area, np.float32)),
                      np.asarray(bw, np.float32) / np.maximum(np.asarray(bh, np.float32), 1)], 1)
    return np.concatenate([rgb.reshape(len(P), -1), P[..., 3:].reshape(len(P), -1), extra], 1)


def candidates(img: np.ndarray, dd: np.ndarray):
    """1280 너비 화면 하나의 색+움직임 후보와 판별기 입력. ([(x, y, 넓이)], 특징 행렬)"""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    col = ((hsv[..., 0] >= 15) & (hsv[..., 0] <= 45) & (hsv[..., 1] > 70) & (hsv[..., 2] > 90)).astype(np.uint8)
    k = np.ones((3, 3), np.uint8)
    mask = cv2.dilate((dd > MOTION).astype(np.uint8), k) & cv2.dilate(col, k)
    n, _, st, cen = cv2.connectedComponentsWithStats(mask)
    C = []
    for j in range(1, n):
        a, bw, bh = int(st[j, 4]), int(st[j, 2]), int(st[j, 3])
        if AREA[0] <= a <= AREA[1] and 0.3 < bw / max(bh, 1) < 3.3:
            C.append((float(cen[j][0]), float(cen[j][1]), a, bw, bh))
    if not C:
        return [], None
    X = features([_patch(img, dd, x, y, max(bw, bh) / 2) for x, y, a, bw, bh in C],
                 [c[2] for c in C], [c[3] for c in C], [c[4] for c in C])
    return [(c[0], c[1], c[2]) for c in C], X
