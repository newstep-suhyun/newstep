"""점수판 읽기: 사용자가 네모로 감싼 점수 칸이 랠리 사이에 바뀌었는지 본다.

숫자를 읽지 않는다. 서브 직전 몇 초 동안의 점수 칸 모습(가운데 값: 사람이 잠깐 가려도 괜찮음)을
다음 서브 직전 모습과 비교해, 어느 칸이 바뀌었는지(= 어느 팀이 득점했는지)만 본다.
칸이 하나뿐이어도 된다: 그 칸이 바뀌면 그 팀 득점, 안 바뀌면 상대 득점.
어느 칸이 어느 팀(코트 쪽)인지는 세트마다 다른 판단(서브 쪽)과 가장 잘 맞는 쪽으로 정한다.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

FPS = 2.0                # 점수판은 1초에 두 장이면 충분
BEFORE = (4.0, 0.3)      # 서브 이만큼 전 ~ 이만큼 전 사이 모습(초)
MIN_SIDE = 6             # 칸을 이 픽셀보다 작게 보면 키워서 비교


def clean_boxes(boxes) -> list[list[float]] | None:
    """[[x0, y0, x1, y1], ...](화면 비율, 1~2개)만 받는다."""
    try:
        out = []
        for b in boxes or []:
            x0, y0, x1, y1 = (float(v) for v in b)
            x0, x1 = sorted((x0, x1))
            y0, y1 = sorted((y0, y1))
            if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1) or x1 - x0 > 0.5 or y1 - y0 > 0.5:
                return None
            out.append([x0, y0, x1, y1])
    except (TypeError, ValueError):
        return None
    return out if 1 <= len(out) <= 2 else None


def read_board(video_path: str | Path, boxes: list[list[float]]) -> tuple[np.ndarray, list[np.ndarray]] | None:
    """영상 전체에서 점수판 둘레만 잘라 1초 두 장씩 읽는다. (시각들, 칸별 [장, 픽셀] 정규화 밝기)."""
    cap = cv2.VideoCapture(str(video_path))
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    if not w or not h:
        return None
    px = [[b[0] * w, b[1] * h, b[2] * w, b[3] * h] for b in boxes]
    x0 = max(0, int(min(b[0] for b in px)) - 2)
    y0 = max(0, int(min(b[1] for b in px)) - 2)
    x1 = min(w, int(np.ceil(max(b[2] for b in px))) + 2)
    y1 = min(h, int(np.ceil(max(b[3] for b in px))) + 2)
    cw, ch = (x1 - x0) // 2 * 2, (y1 - y0) // 2 * 2
    if cw < 2 or ch < 2:
        return None
    cmd = ["ffmpeg", "-v", "error", "-i", str(video_path), "-vf", f"fps={FPS},crop={cw}:{ch}:{x0}:{y0}",
           "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    try:
        raw = subprocess.run(cmd, capture_output=True, timeout=3600).stdout
    except (OSError, subprocess.TimeoutExpired):
        log.exception("board read failed")
        return None
    n = len(raw) // (cw * ch)
    if n < 4:
        return None
    frames = np.frombuffer(raw[:n * cw * ch], np.uint8).reshape(n, ch, cw).astype(np.float32)
    cells = []
    for b in px:
        a = frames[:, max(0, int(b[1]) - y0):max(1, int(np.ceil(b[3])) - y0), max(0, int(b[0]) - x0):max(1, int(np.ceil(b[2])) - x0)]
        if min(a.shape[1:]) < MIN_SIDE:            # 아주 작은 칸: 키워서(보간) 비교
            k = MIN_SIDE / max(1, min(a.shape[1:]))
            a = np.stack([cv2.resize(f, None, fx=k, fy=k, interpolation=cv2.INTER_LINEAR) for f in a])
        a = a.reshape(n, -1)
        a = (a - a.mean(1, keepdims=True)) / (a.std(1, keepdims=True) + 1e-3)   # 밝기(노출) 변화는 빼고 모양만
        cells.append(a)
    return np.arange(n) / FPS, cells


def states_at(times: np.ndarray, cell: np.ndarray, at: list[float]) -> list[np.ndarray | None]:
    """각 시각 바로 전 몇 초 동안의 칸 모습(가운데 값)."""
    out = []
    for t in at:
        sel = (times >= t - BEFORE[0]) & (times <= t - BEFORE[1])
        out.append(np.median(cell[sel], 0) if sel.sum() >= 2 else None)
    return out


def board_changes(video_path: str | Path, boxes, serve_times: list[float]) -> list[list[float | None]] | None:
    """서브 시각들 사이마다 칸별로 얼마나 바뀌었는지: [칸][i] = i번째 서브 전 → i+1번째 서브 전 변화량."""
    boxes = clean_boxes(boxes)
    if not boxes or len(serve_times) < 2:
        return None
    got = read_board(video_path, boxes)
    if got is None:
        return None
    times, cells = got
    out = []
    for cell in cells:
        st = states_at(times, cell, serve_times)
        out.append([float(np.abs(b - a).mean()) if a is not None and b is not None else None
                    for a, b in zip(st, st[1:])])
    return out


def changed_cells(changes: list[list[float | None]]) -> list[tuple[int | None, float]]:
    """랠리마다 (바뀐 칸 번호 또는 None, 확신 0~1). 칸 둘: 더 많이 바뀐 칸. 칸 하나: 바뀜(0)/안 바뀜(None)."""
    m = len(changes[0])
    if len(changes) == 2:
        out = []
        for a, b in zip(*changes):
            if a is None or b is None or a + b < 1e-6:
                out.append((None, 0.0))
                continue
            r = (a - b) / (a + b)                  # -1(오른쪽 칸만) ~ 1(왼쪽 칸만)
            out.append((0 if r > 0 else 1, min(1.0, abs(r) / 0.5)))
        return out
    v = np.array([x if x is not None else np.nan for x in changes[0]])
    ok = v[~np.isnan(v)]
    if len(ok) < 6:
        return [(None, 0.0)] * m
    lo, hi = float(np.quantile(ok, 0.15)), float(np.quantile(ok, 0.85))
    for _ in range(20):                            # 바뀜·안 바뀜 두 무리로
        cut = (lo + hi) / 2
        a, b = ok[ok <= cut], ok[ok > cut]
        if not len(a) or not len(b):
            return [(None, 0.0)] * m
        lo, hi = float(a.mean()), float(b.mean())
    cut, spread = (lo + hi) / 2, max(hi - lo, 1e-6)
    out = []
    for x in v:
        if np.isnan(x):
            out.append((None, 0.0))
        else:
            # 칸 하나: 바뀌었으면 0번 칸 팀 득점, 아니면 상대 득점(-1로 표시)
            out.append((0 if x > cut else -1, float(min(1.0, abs(x - cut) / (0.5 * spread)))))
    return out
