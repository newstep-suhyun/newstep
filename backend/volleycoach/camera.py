"""카메라가 고정돼 있었는지 보기: 몇 초 간격 장면끼리 배경이 움직였는지(손떨림·방향 바꾸기·줌).

서브 쪽 판정은 '서브 공이 화면 어디서 출발했는지'로 하므로, 카메라가 움직이면 믿기 어렵다.
그때는 결과 화면에서 알려 주고, 서브 쪽 판정을 '애매함'으로 둔다.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

STEP = 3.0               # 이 간격(초)으로 장면을 비교
WIDTH = 480              # 비교할 때 줄이는 폭
SHIFT = 0.02             # 배경이 화면 폭의 이만큼 넘게 움직이면 '카메라 움직임'
ZOOM = 0.03              # 크기가 이만큼 넘게 바뀌면 '줌'
MOVING_SHARE = 0.15      # 비교한 장면 중 이만큼 넘게 움직였으면 '카메라가 움직인 영상'


def _frames(video_path: str | Path):
    cap = cv2.VideoCapture(str(video_path))
    w, h = cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    cap.release()
    if not w or not h:
        return None, 0, 0
    H = int(round(WIDTH * h / w / 2)) * 2
    cmd = ["ffmpeg", "-v", "error", "-i", str(video_path), "-vf", f"fps={1 / STEP},scale={WIDTH}:{H}",
           "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    try:
        raw = subprocess.run(cmd, capture_output=True, timeout=3600).stdout
    except (OSError, subprocess.TimeoutExpired):
        log.exception("camera check failed")
        return None, 0, 0
    n = len(raw) // (WIDTH * H)
    return np.frombuffer(raw[:n * WIDTH * H], np.uint8).reshape(n, H, WIDTH), WIDTH, H


def _motion(orb, bf, a: np.ndarray, b: np.ndarray) -> tuple[float, float] | None:
    """두 장면 사이 배경 이동(폭 대비)과 크기 변화. 특징점이 모자라면 None."""
    ka, da = orb.detectAndCompute(a, None)
    kb, db = orb.detectAndCompute(b, None)
    if da is None or db is None or len(ka) < 30 or len(kb) < 30:
        return None
    m = bf.match(da, db)
    if len(m) < 20:
        return None
    pa = np.float32([ka[x.queryIdx].pt for x in m])
    pb = np.float32([kb[x.trainIdx].pt for x in m])
    M, inl = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=3.0)
    if M is None or inl is None or inl.sum() < 15:
        return None
    s = float(np.hypot(M[0, 0], M[1, 0]))
    w = a.shape[1]
    # 화면 가운데 점이 얼마나 옮겨졌는지(크기 변화·회전 포함)
    c = np.array([w / 2, a.shape[0] / 2, 1.0])
    d = float(np.linalg.norm(M @ c - c[:2])) / w
    return d, abs(s - 1)


def camera_check(video_path: str | Path) -> dict | None:
    """{'moving': 카메라가 움직인 영상인지, 'share': 움직인 비교 비율, 'pairs': 비교 수}."""
    frames, w, h = _frames(video_path)
    if frames is None or len(frames) < 4:
        return None
    orb = cv2.ORB_create(800)
    bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
    moved = total = 0
    for a, b in zip(frames, frames[1:]):
        r = _motion(orb, bf, a, b)
        if r is None:
            continue
        total += 1
        if r[0] > SHIFT or r[1] > ZOOM:
            moved += 1
    if total < 3:
        return None
    share = moved / total
    return {"moving": share > MOVING_SHARE, "share": round(share, 3), "pairs": total}
