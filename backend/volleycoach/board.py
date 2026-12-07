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
    """[[x0, y0, x1, y1], ...](화면 비율, 1~2개)만 받는다. 점수판만 잘라 찍은 영상은 칸이 화면 대부분일 수 있다."""
    try:
        out = []
        for b in boxes or []:
            x0, y0, x1, y1 = (float(v) for v in b)
            x0, x1 = sorted((x0, x1))
            y0, y1 = sorted((y0, y1))
            if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1) or x1 - x0 > 0.9 or y1 - y0 > 0.9:
                return None
            out.append([x0, y0, x1, y1])
    except (TypeError, ValueError):
        return None
    return out if 1 <= len(out) <= 2 else None


def read_board(video_path: str | Path, boxes: list[list[float]], grid: tuple[int, int] | None = None
               ) -> tuple[np.ndarray, list[np.ndarray]] | None:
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
        if grid:                                   # 칸을 작은 격자로 줄여 본다: 폰이 조금 흔들려도 숫자 모양은 그대로
            a = np.stack([cv2.resize(f, grid, interpolation=cv2.INTER_AREA) for f in a])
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


# ---------------------------------------------------------------- 점수판만 찍은 영상: 점수가 바뀐 순간들
STABLE_SEC = 2.0         # 이만큼 넘게 그대로인 모습만 '점수판 상태'로 본다(넘기는 손·지나가는 사람은 짧다)
OCCLUDE_SEC = 20.0
MIN_STATE_SEC = 5.0      # 점수 한 상태는 적어도 이만큼(랠리 한 번 + 쉬는 시간)       # 앞뒤 상태가 같고 가운데가 이보다 짧으면 가린 것(사람이 서 있었음): 바뀐 게 아님
NOISE_K = 5.0
BOARD_GRID = (12, 16)    # 칸을 가로 12 × 세로 16 격자로 줄여 비교            # 바뀌지 않을 때 흔들림의 이만큼 배 넘게 달라야 다른 모습


def _dist(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.abs(a - b).mean())


def stable_states(times: np.ndarray, cell: np.ndarray) -> list[dict]:
    """칸 모습이 한동안 그대로였던 구간들: [{t0, t1, v(가운데 모습)}]. 가린 구간은 빼고 같은 상태는 합친다."""
    n = len(times)
    if n < 6:
        return []
    steps = np.array([_dist(cell[i], cell[i + 1]) for i in range(n - 1)])
    noise = float(np.median(steps)) + 1e-6
    thr = NOISE_K * noise
    segs: list[list[int]] = []
    for i in range(n):                         # 바로 앞 모습들(가운데 값)과 비슷하면 같은 구간
        if segs:
            cur = segs[-1]
            ref = np.median(cell[cur[:6]], 0)          # 구간 처음 모습 기준(조금씩 바뀌며 끌려가지 않게)
            if _dist(cell[i], ref) <= thr:
                cur.append(i)
                continue
        segs.append([i])
    min_len = max(2, int(STABLE_SEC * FPS))
    st = [{"t0": float(times[g[0]]), "t1": float(times[g[-1]]), "v": np.median(cell[g], 0)} for g in segs if len(g) >= min_len]
    dur = lambda x: x["t1"] - x["t0"]           # noqa: E731

    def merge_equal():
        k = 0
        while k < len(st) - 1:
            if _dist(st[k]["v"], st[k + 1]["v"]) <= thr:
                st[k] = {"t0": st[k]["t0"], "t1": st[k + 1]["t1"], "v": st[k]["v"]}
                del st[k + 1]
            else:
                k += 1

    merge_equal()
    while True:                                # 앞뒤가 같은 모습인 짧은 가운데(가림)를 짧은 것부터 뺀다
        cand = [k for k in range(1, len(st) - 1) if dur(st[k]) < OCCLUDE_SEC
                and dur(st[k]) <= min(dur(st[k - 1]), dur(st[k + 1])) and _dist(st[k - 1]["v"], st[k + 1]["v"]) <= thr]
        if not cand:
            break
        del st[min(cand, key=lambda k: dur(st[k]))]
        merge_equal()
    # 점수는 몇 초 만에 또 바뀌지 않는다: 아주 짧은 가운데 상태는 넘기는 중인 모습
    st[:] = [x for k, x in enumerate(st) if k in (0, len(st) - 1) or dur(x) >= MIN_STATE_SEC]
    merge_equal()
    for x in st:
        x["thr"] = thr
    return st


def cell_changes(times: np.ndarray, cell: np.ndarray) -> list[tuple[float, float]]:
    """칸의 점수가 바뀐 순간들 [(시각, 세기 0~1)]: 앞 상태가 끝나고 새 상태가 자리 잡은 사이 가운데."""
    st = stable_states(times, cell)
    out = []
    for a, b in zip(st, st[1:]):
        d = _dist(a["v"], b["v"])
        out.append((round((a["t1"] + b["t0"]) / 2, 2), round(float(min(1.0, d / (3 * a["thr"]))), 3)))
    return out


def board_events(video_path: str | Path, boxes) -> dict | None:
    """점수판 영상에서 칸별로 점수가 바뀐 순간들: {"cells": [[(시각, 세기), ...], ...], "duration": 초}."""
    boxes = clean_boxes(boxes)
    if not boxes:
        return None
    got = read_board(video_path, boxes, BOARD_GRID)
    if got is None:
        return None
    times, cells = got
    return {"cells": [cell_changes(times, c) for c in cells], "duration": float(times[-1]) if len(times) else 0.0}
