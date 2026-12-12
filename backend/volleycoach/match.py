"""세트(경기) 영상 분석: 랠리를 자동으로 나누고, 서브하는 쪽으로 득점 팀을 판정해 점수를 센다(9인제 21점제).

배구는 랠리를 이긴 팀이 다음 서브를 넣는다. 그래서 각 랠리의 서브가 코트의 어느 쪽(카메라 가까운 쪽/먼 쪽)에서
나왔는지만 알면, 직전 랠리를 누가 이겼는지 알 수 있다.

1) 긴 영상을 1분씩 나눠 읽으며(메모리 절약) 공 비행 구간을 찾는다(ball.py).
2) 공이 날아다니는 구간이 이어지는 동안을 하나의 랠리로 묶는다. 공이 한동안 안 보이면 랠리가 끝난 것.
3) 각 랠리의 첫 비행(서브)의 시작 위치·공 크기로 서브한 쪽을 두 무리(가까운 쪽/먼 쪽)로 나눈다.
4) 다음 랠리의 서브 쪽 = 이번 랠리를 이긴 팀. 마지막 랠리는 21점제 규칙으로 추정한다.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np

from .ball import _dedupe, ball_flights

log = logging.getLogger(__name__)

SCAN_FPS = 30.0          # 공을 찾을 때 쓰는 프레임 수(초당). 공은 빨라서 30은 돼야 포물선이 잡힌다
SCAN_SIDE = 960          # 공을 찾을 때 줄이는 크기(긴 변). 더 줄이면 먼 코트의 공이 너무 작아진다
PERSON_EVERY = 60.0      # 선수 키를 다시 잴 장면을 이만큼(초)마다 하나씩 남긴다
PERSON_SPREAD = 40       # 그런 장면은 많아야 이만큼(40분)
PERSON_JUMP = 1.5        # 앞부분 키가 경기 전체 키의 이 배를 넘으면 경기 전체 키를 쓴다
AREA_RATIO_MIN = 1.6     # 찾은 공 크기 중간값이 공 크기 하한의 이 배도 안 되면 하한을 낮춘다
PERSON_BOX_TOL = 1.3     # 자세로 잰 키가 사람 상자로 잰 키의 이 배를 넘으면 상자 키를 쓴다
PERSON_BOX_PICKS = 12    # 사람 상자로 키를 잴 장면 수
PERSON_BOX_MIN = 30      # 상자가 이만큼은 모여야 믿는다
RALLY_GAP = 4.0          # 공이 이보다 오래 안 보이면 랠리가 끝난 것으로 본다(초)
PRE_ROLL = 2.5           # 모음 영상에서 서브 전 준비 동작을 보여 줄 시간(초)
POST_ROLL = 1.5          # 랠리가 끝난 뒤 보여 줄 시간(초)
TARGET = 21              # 9인제 한 세트 점수


# ---------------------------------------------------------------- 1) 공 비행 찾기

def _person_height(frames: list[np.ndarray], fps: float, picks: int = 6) -> float:
    """화면 속 선수 키(픽셀). 공 크기·속도 기준으로 쓴다. 못 구하면 화면 높이의 18%."""
    h = frames[0].shape[0]
    try:
        from .pose import detect_people

        pick = [frames[i] for i in np.linspace(0, len(frames) - 1, min(picks, len(frames))).astype(int)]
        dets = detect_people(pick, fps)
        heights = [float(np.ptp(p[0][:, 1])) for d in dets for p in d]
        heights = [v for v in heights if v > 0.04 * h]
        if heights:
            return float(np.median(heights))
    except Exception:
        log.exception("person height estimate failed")
    return 0.18 * h


def _box_height(frames: list[np.ndarray], picks: int = PERSON_BOX_PICKS) -> float | None:
    """사람 상자 키의 위쪽 25% 값(픽셀). 자세 인식으로 잰 키와 맞춰 보면 잘 찍힌 영상에서 6% 안으로 같다."""
    try:
        from .wide import _detector, find_boxes

        det = _detector(0.3)
        pick = [frames[i] for i in np.linspace(0, len(frames) - 1, min(picks, len(frames))).astype(int)]
        hs = [b[3] for f in pick for b in find_boxes(det, f)]
        if len(hs) >= PERSON_BOX_MIN:
            return float(np.percentile(hs, 75))
    except Exception:
        log.exception("person box height failed")
    return None


def scan_flights(video_path: str | Path, on_progress=None) -> dict:
    """영상 전체에서 공 비행 구간들. 반환: {"fps", "duration", "size", "person_h", "flights": [...]}.

    프레임은 앞뒤 세 장만 들고 있으며 공 후보만 모은다(25분 영상도 메모리를 거의 안 쓴다).
    flights의 각 항목: t0·t1(초), x0·y0·x1·y1(화면 비율), area0(서브 공 크기, 선수 키² 비율), n(점 개수)."""
    from .ball import CandidateStream, LearnedStream

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError("영상을 열 수 없습니다. mp4/mov 형식인지 확인해 주세요.")
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    if not 5 <= src_fps <= 240:
        src_fps = 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = max(1, round(src_fps / SCAN_FPS))
    fps = src_fps / step
    sample: list[np.ndarray] = []          # 선수 키를 재려고 앞부분 몇 장만 남긴다
    spread: list[np.ndarray] = []          # 경기 전체에서 고르게 남긴 장면(선수 키를 다시 잴 때)
    stream = None
    times: list[float] = []
    size = None
    person_h = None
    i = 0
    while True:
        if i % step:
            if not cap.grab():
                break
            i += 1
            continue
        ok, frame = cap.read()
        if not ok:
            break
        i += 1
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
        times.append(t if t > 0 or not times else times[-1] + 1 / fps)
        h, w = frame.shape[:2]
        size = size or (w, h)
        full = frame
        sc = SCAN_SIDE / max(h, w)
        if sc < 1:
            frame = cv2.resize(frame, (int(w * sc), int(h * sc)), interpolation=cv2.INTER_AREA)
        if len(times) % int(PERSON_EVERY * fps) == int(fps) and len(spread) < PERSON_SPREAD:
            spread.append(frame)
        if stream is None:
            if len(times) % int(fps) == 1 and len(sample) < 6:
                sample.append(frame)
            if len(sample) == 6 or len(times) > 20 * fps:
                person_h = _person_height(sample or [frame], fps)
                if _learned_ball():
                    # 판별기는 1280 너비 화면으로 배웠다: 원본을 그 크기로 맞춰 찾고 좌표만 이 화면 크기로 돌린다
                    stream = LearnedStream(max_area=int(0.05 * person_h ** 2) + 50, fps=fps,
                                           scale=min(1.0, SCAN_SIDE / max(h, w)) * w / 1280, person_h=person_h)
                else:
                    stream = CandidateStream(max_area=int(0.05 * person_h ** 2) + 50)
                sample = []
            else:
                continue
        if isinstance(stream, LearnedStream):
            stream.add(len(times) - 1, frame, full)
        else:
            stream.add(len(times) - 1, frame)
        if on_progress and total and i % int(30 * src_fps) < step:
            on_progress(min(i / total, 1.0))
    cap.release()
    if not times:
        raise ValueError("영상에서 프레임을 읽지 못했습니다. 다른 영상으로 시도해 주세요.")
    if stream is None:                     # 아주 짧은 영상
        return {"fps": fps, "duration": round(times[-1], 2), "size": size, "person_h": None, "flights": []}
    if len(spread) >= 3:
        # 영상 첫 몇 초에는 선수들이 카메라 바로 앞에 줄 서 있기도 해서(인사·몸풀기) 키가 몇 배로 재진다.
        # 경기 전체에서 고르게 잰 키보다 훨씬 크면 그쪽으로 바꾼다(비슷하면 지금까지처럼 앞부분 값)
        later = _person_height(spread, fps, picks=12)
        log.info("선수 키: 앞부분 %.0f, 경기 전체 %.0f", person_h, later)
        if person_h > PERSON_JUMP * later:
            person_h = later
        # 자세 인식은 한 장면에 사람을 한두 명만 찾기도 해서(카메라 바로 앞 사람 하나) 키를 몇 배로 잴 수 있다.
        # 사람 상자는 한 장면에 15~25명을 찾으니, 그 키의 위쪽 25% 값보다 많이 크면 그 값을 쓴다.
        # 작게 잰 쪽은 그대로 둔다: 먼 코트 선수까지 고르게 잰 값이라 공 크기 기준으로 더 잘 맞는다
        # (NOV: 자세 40, 상자 79 → 40일 때 랠리 69/74, 79일 때 54/74)
        boxed = _box_height(spread)
        if boxed:
            log.info("선수 키: 자세 %.0f, 사람 상자 %.0f", person_h, boxed)
            if person_h > PERSON_BOX_TOL * boxed:
                person_h = boxed
    return flights_from_candidates(stream.out, times, size, fps, person_h)


def flights_from_candidates(cands: dict, times: list[float], size, fps: float, person_h: float) -> dict:
    """공 후보(프레임 -> [[x, y, 색, 넓이, (판별기 점수)], ...])에서 공 비행 구간들. scan_flights의 뒷부분."""
    H = size[1] * min(1.0, SCAN_SIDE / max(size))
    W = size[0] * min(1.0, SCAN_SIDE / max(size))
    # 무작위 탐색이라 한 번에 다 못 찾을 수 있어 두 번 찾아 합친다
    found = _dedupe([f for seed in (0, 1) for f in ball_flights(cands, fps, person_h, seed, iters=1000)])
    # 공 크기 하한(선수 키² 의 비율)이 이 영상의 공에 비해 너무 크면 진짜 공 비행까지 버린다(스카이전: 하한 20,
    # 찾은 비행의 공 크기 중간값 25 → 랠리 45/70). 찾은 공 크기 중간값이 하한의 AREA_RATIO_MIN 배도 안 되면
    # 하한을 그 중간값의 절반으로 낮춰 다시 찾는다(스카이 45 → 58/70, 다른 정답 경기는 해당 없음)
    if found:
        from .ball import FLIGHT_AREA
        limit = FLIGHT_AREA * person_h ** 2
        typical = float(np.median([np.median(s[:min(3, len(s)), 4]) for s in found]))
        if typical < AREA_RATIO_MIN * limit:
            log.info("공 크기 하한 %.1f → %.1f (찾은 공 크기 중간값 %.1f)", limit, typical / 2, typical)
            found = _dedupe([f for seed in (0, 1)
                             for f in ball_flights(cands, fps, person_h, seed, iters=1000, min_area=typical / 2)])
    flights = []
    for s in found:
        k = min(3, len(s))
        # 세로 가속도(선수 키/초²): 떠서 날아가는 공은 중력으로 휘고(양수), 바닥에 굴린 공은 거의 0
        T = s[:, 0] - s[:, 0].mean()
        ay = float(np.polyfit(T, s[:, 2], 2)[0]) * 2 * fps ** 2 / person_h if len(s) >= 4 else 0.0
        flights.append({
            "t0": round(times[int(s[0, 0])], 3), "t1": round(times[int(s[-1, 0])], 3),
            "x0": round(float(s[0, 1]) / W, 4), "y0": round(float(s[0, 2]) / H, 4),
            "x1": round(float(s[-1, 1]) / W, 4), "y1": round(float(s[-1, 2]) / H, 4),
            "area0": round(float(np.median(s[:k, 4])) / person_h ** 2, 5),
            "n": len(s),
            "ay": round(ay, 2),
            **({"ball": round(float(np.mean(s[:, 5])), 3)} if s.shape[1] > 5 else {}),
        })
    flights.sort(key=lambda f: f["t0"])
    return {"fps": fps, "duration": round(times[-1], 2), "size": size, "person_h": person_h, "flights": flights}



def _learned_ball() -> bool:
    """공 후보마다 학습한 공 판별기 점수를 붙일지(VC_BALL=learned 일 때만). 공 찾기가 1.5배 느려지고,
    낮은 카메라 정답 경기에서는 점수로 비행·랠리를 거르면 오히려 나빠져(후쿠오카 세트 점수가 틀어짐, 스카이전 공은
    판별기가 알아보지 못함) 아직 기본으로 쓰지 않는다. 높은 카메라(엔드라인 뒤) 영상에서 노란 신발·바닥 공을 거르는 데 쓸 예정."""
    import os
    from . import balldet
    return os.environ.get("VC_BALL", "") == "learned" and balldet.available()

# ---------------------------------------------------------------- 2) 랠리 나누기

SERVE_EDGE = 0.1         # 서브 공으로 보는 출발점: 이 영상 공 비행 중 가장 끝(앞·뒤 엔드라인 쪽) 10%
SERVE_LOOK = 11.0        # 랠리 시작에서 이만큼 안에서 서브 공을 찾는다(초)



def _edge_score(f: dict, my: float, sy: float, ma: float, sa: float) -> float:
    """화면 아래(가까운 엔드라인)·큰 공일수록 크고, 위(먼 엔드라인)·작은 공일수록 작은 값(serve_sides와 같은 기준)."""
    return (f["y0"] - my) / sy + 0.5 * (np.log(max(f["area0"], 1e-5)) - ma) / sa


def _serve_picker(flights: list[dict]):
    """랠리의 서브 공 고르기. 첫 비행이 늘 서브는 아니다: 먼 쪽 서브 공은 작아서 놓치기 쉬워 그다음 리시브가
    첫 비행이 되고, 득점한 팀 쪽으로 굴려 주는 공·서버가 바닥에 튀기는 공도 잡힌다. 서브는 엔드라인 뒤에서
    출발하니, 이 영상의 공 비행 중 출발점이 가장 끝(앞·뒤)에 있는 무리에 드는 첫 비행을 서브로 본다.
    그런 비행이 없으면 첫 비행."""
    if len(flights) < 20:
        return lambda g: g[0]
    ys = np.array([f["y0"] for f in flights])
    la = np.log(np.maximum([f["area0"] for f in flights], 1e-5))
    stats = (float(ys.mean()), float(ys.std()) or 1.0, float(la.mean()), float(la.std()) or 1.0)
    z = np.array([_edge_score(f, *stats) for f in flights])
    lo, hi = np.quantile(z, SERVE_EDGE), np.quantile(z, 1 - SERVE_EDGE)

    def pick(g: list[dict]) -> dict:
        for f in g:
            if f["t0"] > g[0]["t0"] + SERVE_LOOK:
                break
            e = _edge_score(f, *stats)
            if e >= hi or e <= lo:
                return f
        return g[0]
    return pick


WHISTLE_SIGMA = 0.4      # 호루라기 길이(로그)의 퍼짐: 서브·끝 호루라기 길이가 이만큼 흩어진다
CYCLE_MIN = 12.0         # 서브 호루라기 → 서브 → 랠리 → 끝 호루라기 → 다음 서브 호루라기: 아무리 빨라도 이만큼(초)
MISS_END = 0.4           # 끝 호루라기를 못 듣는 일은 흔하다(함성에 묻힘·짧게 붊): 서브 둘이 이어져도 조금만 벌점
EXTRA_END = 1.5          # 서브 호루라기를 못 듣거나 끝 호루라기를 두 번 부는 일은 드물다
OTHER_WHISTLE = 2.0      # 작전 타임·교체 등 다른 호루라기로 볼 때의 벌점
LONG_SILENCE = 90.0      # 서브 허락 뒤 이만큼(초) 넘게 호루라기가 없으면 서브가 아니었을 가능성(작전 타임·교체 호루라기)


def _whistle_cost(kind: str, dur: float, mu: dict[str, float]) -> float:
    """호루라기 길이로 본 '서브(S)/끝(E)답지 않음' 벌점(0~2). 이 영상 주심의 서브·끝 호루라기 길이 가운데값 기준."""
    x = np.log(max(dur, 0.02))
    raw = {k: (x - m) ** 2 / (2 * WHISTLE_SIGMA ** 2) for k, m in mu.items()}
    r = raw[kind] - min(raw.values())
    return float(2.0 * (1 - np.exp(-r / 2)))      # 끝 호루라기도 길게 불 때가 있어 벌점은 2에서 멈춘다


def _whistle_step(prev: str, cur: str, gap: float) -> float:
    if prev == "S" and cur == "E":
        return 0.0 if gap >= 2.0 else 2.0
    if prev == "E" and cur == "S":                 # 상대가 어수선하면 끝나자마자 서브 허락도 한다(드묾)
        return 0.0 if gap >= 4.0 else 1.5
    if prev == "S" and cur == "S":
        return MISS_END + (2.5 if gap < CYCLE_MIN else 0.0)
    return EXTRA_END


def fix_serve_whistles(whistles: list[dict]) -> list[dict]:
    """주심은 한 점마다 언제나 '랠리 끝 호루라기 → (득점 판정) → 서브 허락 호루라기'를 분다. 그래서 둘은 번갈아 나온다.

    길이만으로 가르면 길게 분 끝 호루라기를 서브로, 짧게 분 서브 호루라기를 끝으로 듣는다(득점 뒤 공 주고받기가
    랠리로 세어지거나 진짜 랠리를 통째로 놓침). 길이(이 영상 주심 기준)와 순서·간격을 함께 보고 가장 그럴듯한
    차례를 고른다(비터비). 끝 호루라기는 자주 못 들으니 서브가 이어지는 것은 조금만 벌점, 한 점이 CYCLE_MIN초보다
    빨리 끝날 수는 없으니 그보다 가까운 서브 둘은 큰 벌점. 바뀐 호루라기에는 was(원래 종류)를 남긴다."""
    W = sorted(whistles or [], key=lambda w: w["t"])
    n = len(W)
    if n == 0:
        return []
    dur = [w.get("dur") or (0.6 if w["kind"] == "serve" else 0.12) for w in W]
    mu = {}
    for kind, L, dflt in (("serve", "S", 0.55), ("end", "E", 0.13)):
        d = [x for w, x in zip(W, dur) if w["kind"] == kind]
        mu[L] = float(np.log(np.median(d) if len(d) >= 3 else dflt))
    if mu["S"] - mu["E"] < 0.3:                    # 길이로 거의 안 갈리는 주심: 들은 그대로
        return W
    INF = 1e9
    best = [{L: INF for L in "SE"} for _ in range(n)]
    back: list[dict] = [{} for _ in range(n)]
    for i in range(n):
        for L in "SE":
            e = _whistle_cost(L, dur[i], mu)
            if L == "S" and i + 1 < n and W[i + 1]["t"] - W[i]["t"] > LONG_SILENCE:
                e += 1.0
            cands = [(e + OTHER_WHISTLE * i, None, None)] if i < 5 else []      # 앞 호루라기들은 다른 것
            for j in range(max(0, i - 5), i):
                for P in "SE":
                    if best[j][P] < INF:
                        cands.append((best[j][P] + _whistle_step(P, L, W[i]["t"] - W[j]["t"])
                                      + OTHER_WHISTLE * (i - j - 1) + e, j, P))
            c, j, P = min(cands, key=lambda x: x[0])
            best[i][L], back[i][L] = c, (j, P)
    _, i, L = min((best[i][L] + OTHER_WHISTLE * (n - 1 - i), i, L) for i in range(max(0, n - 5), n) for L in "SE")
    lab = ["O"] * n
    while i is not None:
        lab[i] = L
        i, L = back[i][L]
    out = []
    for w, L in zip(W, lab):
        kind = {"S": "serve", "E": "end", "O": "other"}[L]
        out.append(w if kind == w["kind"] else {**w, "kind": kind, "was": w["kind"]})
    return out


def find_rallies(flights: list[dict], gap: float = RALLY_GAP, whistles: list[dict] | None = None) -> list[dict]:
    """공 비행이 이어지는 동안을 랠리로 묶는다. 각 랠리: id, start, end, serve(첫 비행).

    whistles(우리 주심 호루라기)가 있으면:
    - 서브 호루라기를 사이에 두고는 같은 랠리로 묶지 않는다(붙은 랠리 나누기). 서브는 그 호루라기 뒤 첫 비행.
    - 랠리 안에서 울린 랠리 끝 호루라기 뒤의 비행(공 줍기·던져 주기)은 랠리에서 뺀다.
    """
    serves = sorted(w["t"] for w in whistles or [] if w["kind"] == "serve")
    ends = sorted(w["t"] for w in whistles or [] if w["kind"] == "end")
    groups: list[list[dict]] = []
    for f in flights:
        cut = bool(groups) and any(groups[-1][-1]["t0"] < w <= f["t0"] for w in serves)
        if groups and not cut and f["t0"] - max(g["t1"] for g in groups[-1]) <= gap:
            groups[-1].append(f)
        else:
            groups.append([f])
    pick_serve = _serve_picker(flights)
    rallies = []
    for g in groups:
        heard = {"serve": any(0 <= g[0]["t0"] - w <= 10 for w in serves), "end": False}
        stop = next((e for e in ends if g[0]["t0"] + 1.5 < e <= max(f["t1"] for f in g) + 1.0), None)
        if stop is not None:                   # 랠리 끝 호루라기 뒤는 공 줍기
            g = [f for f in g if f["t0"] <= stop + 0.2] or g
            heard["end"] = True
        start, end = g[0]["t0"], max(f["t1"] for f in g)
        if stop is not None:
            end = min(end, stop + 0.3)
        seen = sum(f["t1"] - f["t0"] for f in g)
        if seen < 0.6 and len(g) < 2:          # 잠깐 스친 공(공 줍기·잡음)
            continue
        if serves and not heard["serve"] and any(0 < w - end <= 6 for w in serves) and end - start < 3.0:
            continue                           # 서브 호루라기 직전의 짧은 비행: 서버에게 공 던져 주기
        rallies.append({"start": round(start, 2), "end": round(end, 2), "serve": pick_serve(g), "flights": len(g),
                        "seen": round(seen, 2), "heard": heard})
    # 서브 직전에 서버에게 공을 던져 주는 것: 짧고, 곧바로 다음 랠리가 시작된다
    keep = []
    for k, r in enumerate(rallies):
        nxt = rallies[k + 1] if k + 1 < len(rallies) else None
        if nxt and r["end"] - r["start"] < PRESERVE_SEC and r["flights"] <= 3 and nxt["start"] - r["end"] < 8.0:
            if not r["heard"]["serve"]:
                continue
            # 서브 호루라기 직후 서버에게 공 건네기·튀기기: 다음 랠리가 같은 호루라기로 시작(사이에 호루라기 없음)
            if not any(r["start"] < w <= nxt["start"] for w in serves) \
                    and not any(r["start"] < e <= nxt["start"] for e in ends):
                continue
        keep.append(r)
    for k, r in enumerate(keep):
        r["id"] = k
    return keep


WHISTLE_PAIR = (2.5, 30.0)   # 서브 호루라기 뒤 이만큼(초) 사이에 끝 호루라기: 공을 못 봤어도 랠리였을 수 있다


def whistle_rallies(rallies: list[dict], whistles: list[dict] | None) -> list[dict]:
    """서브 호루라기 → 끝 호루라기가 이어 들렸는데 그 사이에 랠리가 없는 곳(공이 작거나 가려 못 본 랠리).
    자동 점수에는 넣지 않고('랠리 아님'으로 둔다) 득점 순서를 맞출 때 쓸 수 있게 후보로만 남긴다."""
    ws = sorted(whistles or [], key=lambda w: w["t"])
    out = []
    for a, b in zip(ws, ws[1:]):
        if a["kind"] != "serve" or b["kind"] != "end" or not WHISTLE_PAIR[0] <= b["t"] - a["t"] <= WHISTLE_PAIR[1]:
            continue
        if any(r["start"] < b["t"] + 0.5 and r["end"] > a["t"] - 0.5 for r in rallies):
            continue
        out.append({"start": round(min(a["t"] + 3.0, b["t"] - 0.5), 2), "end": round(b["t"], 2),
                    "serve": {"x0": None, "y0": None}, "serve_side": "near", "sure": False, "flights": 0,
                    "seen": 0.0, "heard": {"serve": True, "end": True}, "whistle_only": True})
    return out


def add_whistle_rallies(result: dict, rallies: list[dict], whistles, video_path=None, out_dir=None) -> None:
    """자동 점수를 다 센 뒤, 공을 못 본 호루라기 쌍을 '랠리 아님'으로 결과에 끼워 둔다(자동 점수는 그대로)."""
    extra = whistle_rallies(rallies, whistles)
    if not extra:
        return
    if video_path is not None:
        try:
            people_boxes(video_path, extra)
        except Exception:
            log.exception("people boxes failed")
    nid = max([r["id"] + 1 for r in result["rallies"]] + [0])
    for r in extra:
        row = {k: r[k] for k in ("start", "end", "serve_side", "sure", "flights", "heard")} | \
              {"id": nid, "serve_x": None, "serve_y": None, "whistle_only": True} | \
              ({"people": r["people"]} if r.get("people") else {})
        result["overrides"][str(nid)] = "skip"
        result["rallies"].append(row)
        if video_path is not None and out_dir is not None:
            try:
                thumb_at(video_path, row, out_dir)
            except Exception:
                log.exception("thumb failed")
        nid += 1
    result["rallies"].sort(key=lambda r: r["start"])
    result["next_id"] = nid


def serve_sides(rallies: list[dict]) -> None:
    """랠리마다 서브한 쪽(near: 카메라 가까운 쪽, far: 먼 쪽)과 확신도를 붙인다.

    카메라 위치마다 화면 속 코트 모양이 달라 정해진 기준선을 쓰기 어렵다. 대신 이 영상의 서브들을
    '시작 높이(화면 아래일수록 가까움)'와 '공 크기(클수록 가까움)'로 두 무리로 나눈다."""
    if not rallies:
        return
    X = np.array([[r["serve"]["y0"], np.log(max(r["serve"]["area0"], 1e-5))] for r in rallies], float)
    if len(rallies) < 4 or np.ptp(X[:, 0]) < 0.05:
        for r in rallies:                      # 너무 적거나 다 비슷하면 화면 위아래로만
            r["serve_side"] = "near" if r["serve"]["y0"] > 0.5 else "far"
            r["sure"] = False
        return
    Z = (X - X.mean(0)) / np.maximum(X.std(0), 1e-6)
    Z[:, 1] *= 0.5                             # 공 크기는 보조
    c = np.array([Z[np.argmin(Z[:, 0])], Z[np.argmax(Z[:, 0])]])
    for _ in range(20):                        # 두 무리 나누기(k-means)
        lab = np.argmin(((Z[:, None] - c[None]) ** 2).sum(-1), 1)
        if lab.min() == lab.max():
            break
        c = np.array([Z[lab == j].mean(0) for j in (0, 1)])
    d = np.sqrt(((Z[:, None] - c[None]) ** 2).sum(-1))
    near = int(np.argmax(c[:, 0]))             # 화면 아래쪽 무리 = 가까운 쪽
    for r, l, dd in zip(rallies, lab, d):
        r["serve_side"] = "near" if l == near else "far"
        r["sure"] = bool(abs(dd[0] - dd[1]) > 0.6)


EMPTY_COURT = 2          # 서브 무렵 가까운 코트에 이만큼 이하만 있으면 작전 타임·세트 사이(랠리 아님)
RECEIVE_DEPTH = 0.28     # 리시브 대형을 세는 곳: 가까운 엔드라인부터 코트 길이의 이만큼 안
FORMATION_AT = (-2.5, -1.5, -0.5)   # 서브 호루라기를 못 들었으면: 랠리 시작(첫 공 비행) 이만큼 전 장면들(초)
FORMATION_AFTER_WHISTLE = (1.5, 2.5, 3.5)   # 서브 호루라기 뒤 이만큼(초): 리시브 대형이 다 갖춰져 있다


def court_map(court) -> np.ndarray | None:
    """사용자가 누른 코트 네 모서리(화면 비율 0~1, 순서 상관없음) → 화면 좌표를 코트 좌표로 바꾸는 행렬.
    코트 좌표: X 0~1(폭), Y 0(가까운 엔드라인)~1(먼 엔드라인). 화면 아래쪽 두 점이 가까운 엔드라인."""
    try:
        pts = np.array(court, float).reshape(4, 2)
    except (TypeError, ValueError):
        return None
    pts = pts[np.argsort(-pts[:, 1])]                 # 아래(가까운 쪽) 두 점 먼저
    near, far = pts[:2][np.argsort(pts[:2, 0])], pts[2:][np.argsort(pts[2:, 0])]
    src = np.float32([near[0], near[1], far[1], far[0]])
    if abs(cv2.contourArea(src)) < 0.01:
        return None
    return cv2.getPerspectiveTransform(src, np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]))


def receive_count(boxes: list[list[float]], H: np.ndarray) -> tuple[int, int]:
    """(가까운 코트 뒤쪽에 선 사람 수, 가까운 코트 안 전체 사람 수). boxes: [발 x, 발 y](화면 비율).
    뒤쪽 수: 리시브 대형이면 많고, 우리가 서브하면 적다. 전체 수가 거의 0이면 작전 타임·세트 사이(랠리 아님)."""
    back = half = 0
    for x, y in boxes:
        p = H @ [x, min(y, 1.0), 1.0]
        X, Y = p[0] / p[2], p[1] / p[2]
        if not -0.05 <= X <= 1.05:
            continue
        if 0.015 <= Y <= RECEIVE_DEPTH:
            back += 1
        if 0.015 <= Y <= 0.5:
            half += 1
    return back, half


def split_formations(counts: list[float]) -> tuple[float, float] | None:
    """랠리마다 센 수를 두 무리(서브하는 쪽: 적음, 리시브하는 쪽: 많음)로 나눈 가운데 값들. 갈리지 않으면 None."""
    v = np.array([c for c in counts if c is not None], float)
    if len(v) < 6:
        return None
    lo, hi = float(np.quantile(v, 0.1)), float(np.quantile(v, 0.9))
    for _ in range(20):
        if hi - lo < 1e-6:
            return None
        cut = (lo + hi) / 2
        a, b = v[v <= cut], v[v > cut]
        if not len(a) or not len(b):
            return None
        lo, hi = float(a.mean()), float(b.mean())
    if hi - lo < 2.0 or min(len(a), len(b)) < 0.15 * len(v):
        return None
    return lo, hi


def formation_counts(video_path: str | Path, rallies: list[dict], court, whistles: list[dict] | None = None,
                     shift: float = 0.0, on_progress=None) -> tuple[list, list] | None:
    """랠리마다 서브 직전 (가까운 코트 뒤쪽 사람 수, 가까운 코트 전체 사람 수). 못 세면 None.
    shift: 이 영상 시각 = 경기 영상 시각 - shift(두 번째 영상)."""
    H = court_map(court)
    if H is None or not rallies:
        return None
    from .wide import _detector, find_boxes

    det = _detector(0.3)
    cap = cv2.VideoCapture(str(video_path))
    serves = sorted(w["t"] for w in whistles or [] if w["kind"] == "serve")
    counts: list[float | None] = []
    halves_all: list[float | None] = []
    try:
        for k, r in enumerate(rallies):
            heard = [w for w in serves if 0 <= r["start"] - w <= 10]
            times = [heard[-1] + dt for dt in FORMATION_AFTER_WHISTLE] if heard else [r["start"] + dt for dt in FORMATION_AT]
            vals, halves = [], []
            for t in times:
                t -= shift
                if t < 0:
                    continue
                cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
                ok, img = cap.read()
                if not ok:
                    continue
                h, w = img.shape[:2]
                back, half = receive_count([[(x + bw / 2) / w, (y + bh) / h] for x, y, bw, bh, _ in find_boxes(det, img)], H)
                vals.append(back)
                halves.append(half)
            counts.append(float(np.median(vals)) if vals else None)
            halves_all.append(float(np.median(halves)) if halves else None)
            if on_progress:
                on_progress((k + 1) / len(rallies))
    finally:
        cap.release()
    return counts, halves_all


def _one_view_sides(counts: list) -> list | None:
    """한 카메라의 가까운 코트 뒤쪽 수만으로: 랠리마다 (그 코트 팀이 서브했나, 확신). 갈리지 않으면 None."""
    split = split_formations(counts)
    if split is None:
        return None
    lo, hi = split
    # 서브하는 쪽 뒤는 늘 거의 비어 있지만(서버는 밖, 나머지는 앞), 리시브 대형은 팀마다 3~7명으로 들쭉날쭉:
    # 가운데보다 적은 쪽에 가깝게 자른다
    cut = lo + 0.3 * (hi - lo)
    return [None if c is None else (c <= cut, bool(abs(c - cut) >= 0.2 * (hi - lo))) for c in counts]


TWO_VIEW_DIFF = 2.0      # 두 영상 판단이 다를 때 양쪽 코트 뒤쪽 사람 수가 이만큼 차이 나면 수 비교를 따른다
VIEW_GAP = 0.15          # 두 영상 중 공 궤적 판단과 이만큼 덜 맞고
VIEW_OK = 0.8            # 이보다 덜 맞는 영상은 믿지 않는다(멀거나 가려 사람을 잘못 센 영상)


def decide_sides(rallies: list[dict], near: list | None, far: list | None) -> dict:
    """서브 쪽 정하기. near: 경기 영상이 센 가까운 코트 뒤쪽 수들, far: 반대편 영상이 센 (경기 영상 기준) 먼 코트 뒤쪽 수들.
    영상마다 자기 쪽 코트만 센다(가까운 코트가 잘 보인다). 각 영상은 그 수가 '적은 무리'(서브하는 팀)인지로 판단하고,
    두 영상이 있으면 공 궤적 판단(rallies의 serve_side)과 덜 맞는 영상은 빼고 합친다.
    반환: {"near": 맞은 정도, "far": …, "used": [쓴 영상]}."""
    flip = {"near": "far", "far": "near"}
    views = {}
    for mine, counts in (("near", near), ("far", far)):
        one = _one_view_sides(counts) if counts else None
        if one is None:
            continue
        votes = [None if v is None else ((mine if v[0] else flip[mine]), v[1]) for v in one]
        pairs = [v[0] == r["serve_side"] for v, r in zip(votes, rallies) if v and r.get("sure")]
        views[mine] = {"votes": votes, "agree": sum(pairs) / len(pairs) if len(pairs) >= 6 else None}
    for k, r in enumerate(rallies):
        if near and near[k] is not None:
            r["receive"] = near[k]
        if far and far[k] is not None:
            r["receive_far"] = far[k]
    agree = {m: (None if v["agree"] is None else round(v["agree"], 3)) for m, v in views.items()}
    if len(views) == 2:
        ag = {m: v["agree"] for m, v in views.items() if v["agree"] is not None}
        if ag:
            best = max(ag.values())
            for m in list(views):
                if m in ag and ag[m] < best - VIEW_GAP and ag[m] < VIEW_OK:
                    views.pop(m)
    for k, r in enumerate(rallies):
        votes = {m: v["votes"][k] for m, v in views.items() if v["votes"][k]}
        if not votes:
            continue
        sides = {v[0] for v in votes.values()}
        if len(sides) == 1:
            side = sides.pop()
            sure = all(v[1] for v in votes.values()) or len(votes) == 2
        else:                                  # 두 영상이 다르다: 수 차이가 크면 비교로, 아니면 더 믿을 만한 영상
            cn, cf = near[k], far[k]
            if abs(cf - cn) >= TWO_VIEW_DIFF:
                side = "near" if cn < cf else "far"
            else:
                m = max(votes, key=lambda m: views[m]["agree"] or 0)
                side = votes[m][0]
            sure = False
        r["serve_side"], r["sure"], r["formation"] = side, bool(sure), True
    return {"near": agree.get("near"), "far": agree.get("far"), "used": sorted(views)}


def formation_sides(video_path: str | Path, rallies: list[dict], court, whistles: list[dict] | None = None,
                    on_progress=None, second: tuple | None = None) -> bool:
    """코트 모서리를 알면: 서브 직전 코트 뒤쪽의 사람 수로 서브 쪽을 정한다.
    상대가 서브하면 우리 쪽은 리시브 대형(뒤쪽에 여럿), 우리가 서브하면 서버는 엔드라인 밖이고 나머지는 앞쪽.
    공 위치보다 훨씬 믿을 만하다(공은 작고, 선심 깃발·관중석 물건을 공으로 볼 때가 있다).
    second: (반대편 영상, 그 영상의 코트 모서리, 시각 차이) — 그 영상의 가까운 코트 = 경기 영상의 먼 코트. 바꿨으면 True."""
    prog = (lambda a, b: (lambda r: on_progress(a + (b - a) * r))) if on_progress else (lambda a, b: None)
    near = formation_counts(video_path, rallies, court, whistles, 0.0, prog(0, 0.5 if second else 1)) if court else None
    far = None
    if second:
        far = formation_counts(second[0], rallies, second[1], whistles, second[2], prog(0.5 if court else 0, 1))
    if near:
        for r, h in zip(rallies, near[1]):
            r["on_court"] = h
    if far:
        for r, h in zip(rallies, far[1]):
            r["on_court_far"] = h
    got = decide_sides(rallies, near[0] if near else None, far[0] if far else None)
    return got if got["used"] else None


CROWD_TIMES = (-3.0, -2.0, -1.0)   # 코트 모서리가 없을 때: 서브(첫 공) 이만큼(초) 전 장면으로 대형을 본다
CROWD_BIG = 1.3          # 이 영상 사람들 보통 키의 이 배를 넘으면 '카메라 가까이 있는 사람'
CROWD_MIN = 8            # 대형을 본 랠리가 이만큼은 돼야 쓴다


def crowd_counts(video_path: str | Path, rallies: list[dict], whistles: list[dict] | None = None) -> list | None:
    """코트 모서리 없이, 서브 직전 화면 속 사람들로 대형을 잰다: 랠리마다 (전체 사람 수, 사람 키들) 또는 None."""
    from .wide import _detector, find_boxes

    det = _detector(0.3)
    cap = cv2.VideoCapture(str(video_path))
    serves = sorted(w["t"] for w in whistles or [] if w["kind"] == "serve")
    out: list = []
    try:
        for r in rallies:
            times = [r["start"] + dt for dt in CROWD_TIMES]
            frames = []
            for t in times:
                if t < 0:
                    continue
                cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
                ok, img = cap.read()
                if not ok:
                    continue
                h = img.shape[0]
                frames.append([bh / h for _x, _y, _bw, bh, _ in find_boxes(det, img)])
            out.append(frames or None)
    finally:
        cap.release()
    return out


PEOPLE_TIMES = (-2.0, -1.2, -0.5)   # 서브(첫 공) 이만큼(초) 전 장면들의 사람 위치를 랠리마다 남긴다(득점 순서 맞추기에 씀)


KIT_NEAR = 5        # 유니폼 색: 화면에서 가장 큰(카메라 가까운) 사람 이만큼
KIT_MIN = 3         # 이만큼은 모여야 그 랠리의 색으로 쓴다
KIT_WIN = 4         # 코트 교대 앞뒤 랠리 이만큼의 색을 비교한다
KIT_GAP = 30.0      # 랠리 사이가 이만큼(초) 넘는 곳만 코트 교대 후보
KIT_DIFF = 60.0     # 앞뒤 색 차이(Lab)가 이만큼 넘고
KIT_RATIO = 4.0     # 다른 곳 보통 차이의 이 배를 넘으면 코트 교대(카메라 쪽 팀이 바뀜)


def kit_colors(img: np.ndarray, boxes: list) -> list[list[float]]:
    """카메라 가까운 사람들 몸통(상자 가운데 위쪽) 색 Lab."""
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    out = []
    for x, y, bw, bh, *_ in sorted(boxes, key=lambda b: -b[3])[:KIT_NEAR]:
        x0, x1 = int(x + 0.3 * bw), int(x + 0.7 * bw)
        y0, y1 = int(y + 0.25 * bh), int(y + 0.5 * bh)
        if x1 - x0 >= 2 and y1 - y0 >= 2:
            out.append(np.median(lab[y0:y1, x0:x1].reshape(-1, 3), axis=0).tolist())
    return out


def kit_swaps(rallies: list[dict], skip: dict | None = None) -> list[list]:
    """카메라 쪽 팀 유니폼 색이 확 바뀐 곳 = 코트 교대(세트 사이, 마지막 세트 8점). [앞 랠리 끝, 뒤 랠리 시작, "kit"]들.
    두 팀 유니폼이 비슷하면(둘 다 검정 등) 차이가 작아 아무것도 찾지 않는다."""
    skip = {str(k) for k, v in (skip or {}).items() if v == "skip"}
    act = [r for r in rallies if str(r["id"]) not in skip and r.get("kit") and "start" in r]
    if len(act) < 2 * KIT_WIN:
        return []
    K = np.array([r["kit"] for r in act], float)
    diffs = []
    for i in range(KIT_WIN - 1, len(act) - KIT_WIN):
        a = np.median(K[i - KIT_WIN + 1:i + 1], axis=0)
        b = np.median(K[i + 1:i + 1 + KIT_WIN], axis=0)
        diffs.append((float(np.linalg.norm(a - b)), i))
    if not diffs:
        return []
    usual = float(np.median([d for d, _ in diffs])) or 1.0
    out, used = [], []
    for d, i in sorted(diffs, reverse=True):
        if d < KIT_DIFF or d < KIT_RATIO * usual:
            break
        if act[i + 1]["start"] - act[i]["end"] < KIT_GAP or any(abs(i - j) < KIT_WIN for j in used):
            continue
        used.append(i)
        out.append([round(act[i]["end"], 1), round(act[i + 1]["start"], 1), "kit"])
    return sorted(out)


def people_boxes(video_path: str | Path, rallies: list[dict]) -> None:
    """랠리마다 서브 직전 화면 속 사람 상자들(화면 비율 x, y, 폭, 높이)을 r["people"]에 남긴다.
    서브하는 팀에 따라 선수 배치(리시브 대형 / 네트 앞 블로킹 준비, 서버 위치)가 달라서,
    사용자가 득점 순서를 알려 주면 이 영상에서 어느 배치가 어느 쪽 서브인지 배워 서브 쪽을 다시 본다."""
    from .wide import _detector, find_boxes

    det = _detector(0.3)
    cap = cv2.VideoCapture(str(video_path))
    try:
        for r in rallies:
            frames, kits = [], []
            for dt in PEOPLE_TIMES:
                t = r["start"] + dt
                if t < 0:
                    continue
                cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
                ok, img = cap.read()
                if not ok:
                    continue
                h, w = img.shape[:2]
                boxes = find_boxes(det, img)
                frames.append([[round(x / w, 3), round(y / h, 3), round(bw / w, 3), round(bh / h, 3)]
                               for x, y, bw, bh, _ in boxes])
                kits += kit_colors(img, boxes)
            r["people"] = frames
            r["kit"] = [int(v) for v in np.median(kits, axis=0)] if len(kits) >= KIT_MIN else None
    finally:
        cap.release()


def crowd_sides(rallies: list[dict], crowd: list) -> bool:
    """코트 모서리 없이 대형으로 서브 쪽을 정한다(카메라가 낮아 코트 선이 안 보이는 영상).
    상대가 서브하면 카메라 쪽 우리 선수들은 뒤로 내려와 리시브 대형(카메라 가까이 큰 사람 여럿),
    우리가 서브하면 서버는 밖이고 나머지는 네트 앞에 붙어 블로킹 준비(카메라에서 멀어 작게 보인다).
    '카메라 가까이 있는 사람 수'를 서브 호루라기를 들은 랠리들로 두 무리로 나눠, 많은 쪽이면 먼 쪽 서브.
    갈리지 않으면(대형 차이가 안 보이는 카메라) 그대로 두고 False."""
    ref = [k for k, r in enumerate(rallies) if crowd[k] and r["heard"]["serve"]]
    allh = [v for k in ref for f in crowd[k] for v in f]
    if len(ref) < CROWD_MIN or not allh:
        return False
    big = CROWD_BIG * float(np.median(allh))
    near = {k: float(np.mean([sum(v > big for v in f) for f in fr])) for k, fr in enumerate(crowd) if fr}
    split = split_formations([near[k] for k in ref])
    if split is None:
        return False
    lo, hi = split
    cut = (lo + hi) / 2
    for k, v in near.items():
        r = rallies[k]
        r["serve_side"] = "far" if v > cut else "near"
        r["sure"] = bool(abs(v - cut) >= 0.25 * (hi - lo))
        r["crowd"] = round(v, 2)
    return True


LAYOUT_GRID = 6          # 선수 배치로 서브 쪽 나누기: 화면을 이만큼 칸으로 나눠 칸마다 사람 키를 더한다
LAYOUT_BIG = 0.22        # 사람 상자 키가 화면 높이의 이만큼 넘으면 '카메라 가까운 사람'(따로 센다)
LAYOUT_MIN = 8           # 한 세트에서 서브 호루라기를 들은 랠리 중 배치를 본 것이 이만큼은 돼야 나눈다
LAYOUT_SHARE = 0.2       # 두 무리 중 작은 쪽이 이 비율은 돼야 서브 쪽 갈림으로 본다(별난 장면 몇 개가 아니라)
LAYOUT_SEP = 1.8         # 두 무리가 이만큼 또렷이 갈려야 사용자에게 묻는다(평균 차 / 퍼짐 합. 고르게 퍼진 값을 반으로 갈라도 1.3~1.7)
LAYOUT_SURE = 0.3        # 두 무리 가운데 사이에서 이 비율보다 경계에 가까운 랠리는 배치로 정하지 않고 원래 판단을 둔다


def _layout_feature(frames) -> np.ndarray | None:
    """서브 직전 사람 상자들 → 칸별 사람 키 합(작은 사람 / 카메라 가까운 큰 사람 따로), 장면들 평균."""
    G = LAYOUT_GRID
    vs = []
    for fr in frames or []:
        v = np.zeros((2, G, G))
        for x, y, w, h in fr:
            cx = min(G - 1, max(0, int((x + w / 2) * G)))
            fy = min(G - 1, max(0, int((y + h) * G)))
            v[int(h >= LAYOUT_BIG), fy, cx] += h
        vs.append(v.ravel())
    return np.mean(vs, 0) if vs else None


def _two_groups(v: np.ndarray) -> np.ndarray | None:
    """1차원 값들을 두 무리로(k-means). 무리 번호(0/1) 또는 갈리지 않으면 None."""
    c = np.array([v.min(), v.max()], float)
    if c[1] - c[0] < 1e-9:
        return None
    for _ in range(50):
        lab = (np.abs(v - c[1]) < np.abs(v - c[0])).astype(int)
        if lab.min() == lab.max():
            return None
        c = np.array([v[lab == 0].mean(), v[lab == 1].mean()])
    return lab


def _separation(v: np.ndarray, lab: np.ndarray) -> float:
    """두 무리가 얼마나 또렷이 갈렸나: 두 무리 평균 차 / 두 무리 퍼짐 합."""
    a, b = v[lab == 1], v[lab == 0]
    if len(a) < 2 or len(b) < 2:
        return 0.0
    return float(abs(a.mean() - b.mean()) / (a.std() + b.std() + 1e-9))


def set_segments(rallies: list[dict], sets_total: int | None) -> list[list[int]]:
    """영상에 든 세트 수를 알면, 랠리 사이 가장 긴 쉼들(세트 사이 코트 교대)로 랠리들을 세트별로 나눈다.
    모르면 통째로 한 묶음."""
    n = len(rallies)
    if not sets_total or sets_total < 2 or n < 2 * sets_total:
        return [list(range(n))]
    gaps = sorted(range(n - 1), key=lambda k: rallies[k + 1]["start"] - rallies[k]["end"], reverse=True)
    out, a = [], 0
    for c in sorted(gaps[:sets_total - 1]):
        out.append(list(range(a, c + 1)))
        a = c + 1
    out.append(list(range(a, n)))
    return out


def layout_groups(res: dict) -> list[dict]:
    """코트 모서리 없이 찍은 영상: 세트마다 서브 직전 선수 배치로 랠리들을 두 무리로 나눈다.
    한 무리는 우리 서브(우리 선수들이 블로킹 준비), 다른 무리는 상대 서브(리시브 대형)다. 어느 무리가
    어느 쪽인지는 화면만으로 자주 틀려서(스카이전 2세트), 무리마다 한 장면(ask)을 사용자에게 물어 정한다.
    돌려주는 것: 세트마다 {ask, a(ask와 같은 무리), b(다른 무리), weak(경계에 가까워 원래 판단을 두는 랠리), sep}."""
    if (res.get("settings") or {}).get("court"):
        return []
    ov = {str(k): v for k, v in (res.get("overrides") or {}).items()}
    live = sorted((r for r in res.get("rallies") or [] if ov.get(str(r["id"])) != "skip"), key=lambda r: r["start"])
    out = []
    for seg in set_segments(live, (res.get("settings") or {}).get("sets_total")):
        rs = [live[k] for k in seg]
        feats = [(r, _layout_feature(r.get("people"))) for r in rs]
        feats = [(r, f) for r, f in feats if f is not None]
        ref = [j for j, (r, _f) in enumerate(feats) if (r.get("heard") or {}).get("serve")]
        if len(ref) < LAYOUT_MIN:
            continue
        X = np.array([f for _r, f in feats])
        mu = X[ref].mean(0)                    # 서브 호루라기를 들은 랠리로만 나눈다(몸풀기·작전 타임 장면 빼고)
        _u, _s, vt = np.linalg.svd(X[ref] - mu, full_matrices=False)
        p = (X - mu) @ vt[0]
        lab_ref = _two_groups(p[ref])
        if lab_ref is None or min(lab_ref.mean(), 1 - lab_ref.mean()) < LAYOUT_SHARE:
            continue
        sep = _separation(p[ref], lab_ref)
        if sep < LAYOUT_SEP:
            continue
        c0, c1 = p[ref][lab_ref == 0].mean(), p[ref][lab_ref == 1].mean()
        lab = (np.abs(p - c1) < np.abs(p - c0)).astype(int)
        conf = np.abs(np.abs(p - c0) - np.abs(p - c1)) / abs(c1 - c0)
        ask = min((abs(p[j] - c1), feats[j][0]["id"]) for j in ref if lab[j] == 1)[1]
        g = {"ask": ask, "a": [], "b": [], "weak": [], "sep": round(sep, 2)}
        for (r, _f), l, c in zip(feats, lab, conf):
            g["weak" if c < LAYOUT_SURE and r["id"] != ask else ("a" if l == 1 else "b")].append(r["id"])
        out.append(g)
    return out


def with_layout(res: dict) -> dict:
    """사용자가 세트마다 한 장면에 답한 서브 쪽(settings.layout_answers: {ask 랠리 id: near/far})으로 랠리들의
    서브 쪽을 정한 결과(원래 res는 그대로). ask와 같은 무리는 답한 쪽, 다른 무리는 반대쪽. 경계에 가까운 랠리는
    원래 판단을 두되, 그 세트에서 원래 판단이 무리와 거꾸로 맞물려 있으면(대부분 반대) 같이 뒤집는다."""
    answers = (res.get("settings") or {}).get("layout_answers") or {}
    groups = res.get("layout") or []
    if not answers or not groups:
        return res
    flip = {"near": "far", "far": "near"}
    by_id = {r["id"]: r for r in res.get("rallies") or []}
    new = {}
    for g in groups:
        ans = answers.get(str(g["ask"]))
        if ans not in flip:
            continue
        lay = {i: ans for i in g["a"]} | {i: flip[ans] for i in g["b"]}
        seen = [i for i in lay if i in by_id]
        if not seen:
            continue
        inverted = sum(by_id[i]["serve_side"] == lay[i] for i in seen) * 2 < len(seen)
        for i in seen:
            new[i] = lay[i]
        for i in g["weak"]:
            if i in by_id:
                new[i] = flip[by_id[i]["serve_side"]] if inverted else by_id[i]["serve_side"]
    if not new:
        return res
    rallies = [r | {"serve_side": new[r["id"]], "sure": True, "by_layout": True} if r["id"] in new else r
               for r in res["rallies"]]
    return {**res, "rallies": rallies}


def court_empty(r: dict) -> bool:
    """서브 무렵 코트가 비었나(작전 타임·세트 사이). 두 코트를 다 봤으면 둘 다 비어야."""
    vals = [r.get(k) for k in ("on_court", "on_court_far") if r.get(k) is not None]
    return bool(vals) and all(v <= EMPTY_COURT for v in vals)


BREAK_LOOK = 45.0        # 랠리 사이가 이만큼(초) 넘으면 코트가 비었는지 본다
BREAK_STEP = 3.0         # 이만큼(초)마다 한 장면
BREAK_PEOPLE = 3         # 코트 안에 이만큼 이하만 있으면 빈 코트(대걸레 미는 사람·심판)
SET_EMPTY = 60.0         # 코트가 이만큼(초) 넘게 비면 세트 사이 코트 교대(작전 타임은 30초쯤이라 덜 빈다)


def court_breaks(video_path: str | Path, rallies: list[dict], court, skip: dict | None = None,
                 on_progress=None) -> list[list[float]]:
    """랠리 사이 긴 틈마다 코트가 비어 있던 가장 긴 구간 [시작, 끝]들(BREAK_PEOPLE 이하가 이어진 동안).
    세트가 끝나면 두 팀이 네트에서 인사하고 코트를 다 비운 채 2분쯤 쉬다(바닥 닦기) 서로 코트를 바꿔 들어온다.
    작전 타임도 코트가 비지만 30초 안팎이라, 빈 시간 길이로 세트 사이를 가른다."""
    H = court_map(court)
    skip = {str(k) for k, v in (skip or {}).items() if v == "skip"}
    act = [r for r in rallies if str(r["id"]) not in skip]
    gaps = [(a["end"] + 2.0, b["start"] - 2.0) for a, b in zip(act, act[1:]) if b["start"] - a["end"] >= BREAK_LOOK]
    if H is None or not gaps:
        return []
    from .wide import _detector, find_boxes

    det = _detector(0.3)
    cap = cv2.VideoCapture(str(video_path))
    out = []
    try:
        for k, (t0, t1) in enumerate(gaps):
            best, run0, last = None, None, None
            for t in np.arange(t0, t1, BREAK_STEP):
                cap.set(cv2.CAP_PROP_POS_MSEC, float(t) * 1000)
                ok, img = cap.read()
                if not ok:
                    break
                h, w = img.shape[:2]
                n = 0
                for x, y, bw, bh, _ in find_boxes(det, img):
                    p = H @ [(x + bw / 2) / w, (y + bh) / h, 1.0]
                    if -0.05 <= p[0] / p[2] <= 1.05 and -0.02 <= p[1] / p[2] <= 1.02:
                        n += 1
                if n <= BREAK_PEOPLE:
                    run0 = t if run0 is None else run0
                    last = float(t)
                    if best is None or last - run0 > best[1] - best[0]:
                        best = (float(run0), last)
                else:
                    run0 = None
            if best and best[1] - best[0] >= 2 * BREAK_STEP:
                out.append([round(best[0], 1), round(best[1] + BREAK_STEP, 1)])
            if on_progress:
                on_progress((k + 1) / len(gaps))
    finally:
        cap.release()
    return out


def empty_between(empty, a: float, b: float, need: float = SET_EMPTY) -> bool:
    """a~b 사이에 코트가 need초 넘게 빈 구간이 있었나(세트 사이 코트 교대)."""
    return any((len(e) > 2 or e[1] - e[0] >= need) and a - 1 <= e[0] and e[1] <= b + 1 for e in empty or [])


BOARD_USE = 0.5          # 점수판 판단 확신이 이만큼 넘으면, 애매한 서브 쪽 대신 점수판을 따른다
BOARD_MIN_AGREE = 0.6    # 세트 안에서 점수판과 다른 판단이 이만큼은 맞아야 점수판을 쓴다(못 읽는 점수판 거르기)


def serve_time(r: dict, serves: list[float]) -> float:
    """서브 순간: 랠리 앞 10초 안 서브 호루라기, 없으면 첫 공 비행 1초 전."""
    heard = [w for w in serves if 0 <= r["start"] - w <= 10]
    return heard[-1] if heard else r["start"] - 1.0


def board_sides(rallies: list[dict], cells: list[tuple], set_of: dict[int, int], fixed: str | None = None) -> dict:
    """점수판 변화(cells: 랠리 k → (바뀐 칸 또는 -1·None, 확신))로 랠리 k를 이긴 코트 쪽을 정하고,
    다음 랠리 서브 쪽 판단과 합친다. 어느 칸이 어느 쪽인지는 세트마다 서브 쪽 판단과 가장 잘 맞는 쪽으로.
    fixed: 사용자가 알려 준 0번 칸(칸 하나면 '바뀜')의 코트 쪽(near/far). 점수판 칸은 코트 쪽을 따라간다고 본다
    (세트마다 코트를 바꾸면 기록원도 점수판을 바꾼다). 알려 줬으면 서브 쪽 판단이 엉망이어도 점수판을 쓴다.
    돌려주는 것: {세트: {"map": ..., "agree": 비율}}"""
    flip = {"near": "far", "far": "near"}
    info = {}
    for n in sorted(set(set_of.values())):
        idx = [k for k in range(len(rallies) - 1) if set_of.get(rallies[k]["id"]) == n
               and set_of.get(rallies[k + 1]["id"]) == n and cells[k][0] is not None and cells[k][1] > 0]
        if len(idx) < 6:
            continue
        tried = {}
        for first in ("near", "far"):          # 0번 칸(또는 '바뀜')이 이 쪽 팀
            side_of = lambda c, first=first: first if c == 0 else flip[first]
            w = sum(cells[k][1] for k in idx)
            agree = sum(cells[k][1] for k in idx if side_of(cells[k][0]) == rallies[k + 1]["serve_side"]) / max(w, 1e-6)
            tried[first] = (first, agree, side_of)
        if fixed in tried and tried[flip[fixed]][1] < BOARD_MIN_AGREE + 0.15:
            first, agree, side_of = tried[fixed]  # 사용자가 알려 준 대로(반대가 아주 잘 맞는 게 아니면)
            trusted = True
        else:
            first, agree, side_of = max(tried.values(), key=lambda x: x[1])
            trusted = False
        info[n] = {"map": first, "agree": round(float(agree), 3), "given": trusted}
        if agree < BOARD_MIN_AGREE and not trusted:
            continue
        for k in idx:
            side, conf = side_of(cells[k][0]), cells[k][1]
            nxt = rallies[k + 1]
            nxt["board"] = {"side": side, "conf": round(conf, 2)}
            weak = trusted and agree < BOARD_MIN_AGREE   # 서브 쪽 판단이 점수판과 거의 안 맞음: 점수판이 더 낫다
            if conf < (0.1 if weak else BOARD_USE):
                continue
            if side == nxt["serve_side"]:
                nxt["sure"] = True
            elif not nxt.get("sure") or weak:
                nxt["serve_side"], nxt["by_board"] = side, True
            else:
                nxt["board_disagree"] = True       # 둘 다 자신 있는데 다름: 사용자 확인
    return info


def apply_board(video_path, rallies: list[dict], boxes, whistles, settings: dict, overrides: dict,
                sides=None) -> dict | None:
    """점수판 칸(boxes)을 읽어 서브 쪽 판단에 보탠다. 쓰지 못하면 None."""
    from .board import board_changes, changed_cells

    act = [r for r in rallies if overrides.get(str(r["id"])) != "skip"]
    if len(act) < 8:
        return None
    serves = sorted(w["t"] for w in whistles or [] if w["kind"] == "serve")
    ch = board_changes(video_path, boxes, [serve_time(r, serves) for r in act])
    if ch is None:
        return None
    cells = changed_cells(ch)
    sc = score_rallies(act, settings.get("our_side") or "near", None, set_target(settings), settings.get("set_no"),
                       settings.get("set_starts"), settings.get("sets_total"), swap=settings.get("swap_sets") is not False)
    set_of = {x["id"]: x.get("set", 1) for x in sc if not x.get("warmup")}
    sides = list(sides or [])
    fixed = sides[0] if sides and sides[0] in ("near", "far") else \
        ({"near": "far", "far": "near"}.get(sides[1]) if len(sides) > 1 and len(ch) == 2 else None)
    return board_sides(act, cells, set_of, fixed)


SYNC_MIN = 0.3           # 두 영상 소리 맞추기 확신이 이만큼은 돼야 점수판 영상을 쓴다
BOARD_EVENT_MIN = 0.3    # 점수판 칸 변화 세기가 이보다 약하면 버린다
BOARD_DELAY = 30.0       # 랠리가 끝나고 이 안에 점수판을 넘긴다(초)
BOARD_SOON = 15.0        # 보통은 랠리가 끝나고 이 안에 넘긴다
SET_REST = 40.0          # 두 칸이 함께 바뀐 뒤 이만큼 넘게 랠리가 없으면 세트가 바뀐 것(0:0)


def board_points(events: list[list[tuple[float, float]]], lag: float, starts: list[float] | None = None
                 ) -> tuple[list[tuple[float, int, float]], list[float]]:
    """칸별 변화 → 득점 [(경기 영상 시각, 칸, 세기)]과 세트가 바뀐 시각(두 칸이 같이 바뀜: 0:0으로).
    starts: 랠리 시작 시각들. 두 칸이 함께 바뀌어도 곧바로 랠리가 이어지면 세트가 바뀐 게 아니다(세트 사이는 오래 쉰다)."""
    ev = sorted((t + lag, c, s) for c, lst in enumerate(events) for t, s in lst if s >= BOARD_EVENT_MIN)
    out: list[tuple[float, int, float]] = []
    resets: list[float] = []
    for e in ev:
        if out and e[1] != out[-1][1] and e[0] - out[-1][0] <= 3.0:
            prev = out[-1]
            rest = min((x - e[0] for x in starts or [] if x > e[0]), default=1e9)
            if len(events) == 2 and min(e[2], prev[2]) >= 0.6 and rest >= SET_REST:   # 함께 크게 바뀌고 오래 쉼: 새 세트
                out.pop()
                resets.append(prev[0])
            elif len(events) == 2 and min(e[2], prev[2]) >= 0.6:
                out.append(e)                  # 두 팀이 잇달아 득점한 것으로(드묾)
            elif e[2] > prev[2]:
                out[-1] = e
            continue
        out.append(e)
    return out, resets


def assign_points(R: list[dict], points: list[tuple[float, int, float]]) -> tuple[dict, list[float]]:
    """점수판이 바뀐 순간마다 그 득점을 낸 랠리(R: 시작 순)를 고른다. ({R 번호: (칸, 세기, 시각)}, 못 짝지은 시각들)"""
    assigned: dict[int, tuple[int, float, float]] = {}
    missed, last, prev_t = [], -1, -1e9
    for t, c, conf in points:
        # 이 득점을 낸 랠리는 앞 득점(점수판이 넘어간 때) 뒤에 시작해 이번에 넘기기 전에 시작했다
        cands = [i for i in range(last + 1, len(R)) if prev_t - 1.0 < R[i]["start"] < t - 2.0]
        if not cands:
            cands = [i for i in range(last + 1, len(R)) if R[i]["start"] < t - 2.0 and R[i]["end"] >= t - BOARD_DELAY]
        if not cands:
            missed.append(round(t, 1))
            continue
        # 그중 점수판을 넘기기 전까지 가장 오래 이어진 랠리(득점 뒤 공 주고받기 조각은 짧고, 뒤늦게 시작한다)
        i = max(cands, key=lambda i: (not R[i].get("between"), R[i]["end"] >= t - BOARD_SOON,
                                      min(R[i]["end"], t) - R[i]["start"]))
        assigned[i] = (c, conf, t)
        last, prev_t = i, t
    return assigned, missed


def apply_board_video(video_path, board_path, rallies: list[dict], boxes, sides, whistles, settings: dict,
                      overrides: dict, on_progress=None, sync: tuple | None = None) -> dict:
    """점수판만 찍은 영상으로 득점 순간을 찾아 랠리마다 득점 팀(won)을 정한다. overrides(랠리 아님)도 고친다.

    1) 두 영상 소리로 시간 맞추기 2) 점수판 칸이 바뀐 순간들 3) 순간마다 그 직전에 끝난 랠리에 짝짓기:
    점수가 안 바뀐 '랠리'는 랠리 아님, 랠리 아님으로 뺐어도 점수가 바뀌었으면 되살린다.
    4) 칸이 어느 코트 쪽 팀인지는 세트마다 '다음 서브 쪽'과 가장 잘 맞는 쪽(사용자가 알려 줬으면 그걸 먼저)."""
    from .audio import audio_offset, read_audio
    from .board import board_events

    info: dict = {"used": False}
    if sync is None:
        sync = audio_offset(read_audio(video_path), read_audio(board_path))
    info["sync"] = {"lag": sync[0], "conf": sync[1]} if sync else None
    if not sync or sync[1] < SYNC_MIN:
        info["error"] = "두 영상의 소리로 시간을 맞추지 못했어요. 두 폰 다 소리를 켜고 같은 경기를 찍어 주세요."
        return info
    if on_progress:
        on_progress(0.3)
    ev = board_events(board_path, boxes)
    if ev is None:
        info["error"] = "점수판 영상을 읽지 못했어요."
        return info
    points, resets = board_points(ev["cells"], sync[0], [r["start"] for r in rallies])
    info.update(points=len(points), resets=[round(t, 1) for t in resets])
    two = len(ev["cells"]) == 2
    R = sorted(rallies, key=lambda r: r["start"])
    assigned, missed = assign_points(R, points)
    if len(assigned) < 6:
        info["error"] = "점수판이 바뀌는 걸 거의 찾지 못했어요. 점수 숫자 칸을 다시 감싸 주세요."
        return info
    lo, hi = min(assigned), max(assigned)
    for i, r in enumerate(R):
        key = str(r["id"])
        if i in assigned:
            c, conf, t = assigned[i]
            r["won_cell"], r["board_t"] = c, round(t, 1)
            if overrides.get(key) == "skip":   # 랠리 아님으로 뺐지만 점수가 바뀌었다: 진짜 랠리
                overrides.pop(key, None)
                r.pop("quiet", None)
                r.pop("between", None)
                r["board_revived"] = True
        elif two and lo <= i <= hi and overrides.get(key) != "skip":
            overrides[key] = "skip"            # 점수판이 그대로: 랠리가 아니었다
            r["quiet"] = r["board_none"] = True
    for t in resets:                           # 0:0으로 돌아간 뒤 첫 랠리부터 새 세트
        nxt = next((r for r in R if r["start"] > t and overrides.get(str(r["id"])) != "skip"), None)
        if nxt is not None:
            nxt["board_set"] = True
    # 칸 → 코트 쪽: 세트마다 다음 서브 쪽과 맞춰 보기
    act = [r for r in R if overrides.get(str(r["id"])) != "skip"]
    sc = score_rallies(act, settings.get("our_side") or "near", None, set_target(settings), settings.get("set_no"),
                       settings.get("set_starts"), settings.get("sets_total"), swap=settings.get("swap_sets") is not False)
    set_of = {x["id"]: x.get("set", 1) for x in sc}
    flip = {"near": "far", "far": "near"}
    hint = (sides or [None])[0] if (sides or [None])[0] in ("near", "far") else None
    maps = {}
    for n in sorted(set(set_of.values())):
        pairs = [(a["won_cell"], b["serve_side"]) for a, b in zip(act, act[1:])
                 if set_of.get(a["id"]) == n and set_of.get(b["id"]) == n and "won_cell" in a]
        if not pairs:
            continue
        agree = {first: sum(1 for c, s in pairs if (first if c == 0 else flip[first]) == s) / len(pairs)
                 for first in ("near", "far")}
        first = max(agree, key=agree.get)
        if hint and agree[hint] >= agree[flip[hint]] - 0.15:
            first = hint                        # 비슷하면 사용자가 알려 준 쪽
        maps[n] = {"first": first, "agree": round(agree[first], 3)}
        for a in act:
            if set_of.get(a["id"]) == n and "won_cell" in a:
                if two:
                    a["won"] = first if a["won_cell"] == 0 else flip[first]
                elif a["won_cell"] == 0:       # 칸이 하나: 그 팀이 득점한 랠리만 확실
                    a["won"] = first
    info.update(used=True, maps=maps, missed=missed, assigned=len(assigned),
                skipped=sum(1 for r in R if r.get("board_none")), revived=sum(1 for r in R if r.get("board_revived")))
    return info


# ---------------------------------------------------------------- 3) 점수

def set_target(settings: dict | None) -> int:
    """세트 끝 점수. 생활체육 9인제: 1·2세트 21점, 3세트(마지막) 15점."""
    return 15 if (settings or {}).get("set_no") == 3 else TARGET


def set_over(a: int, b: int, target: int = TARGET) -> bool:
    return max(a, b) >= target and abs(a - b) >= 2


SET_BREAK = 75.0         # 세트 사이 쉬는 시간: 세트가 끝나는 점수 뒤로 이만큼 랠리가 없으면 다음 세트(초)
SET_BREAK_LOOSE = 100.0  # 점수가 세트 끝에 5점 안으로 가까우면 이만큼 쉬어도 다음 세트(점수가 조금 틀렸을 때)
SWITCH_AT = 8            # 마지막 세트(15점)는 한 팀이 8점이 되면 코트를 바꾼다
MIN_SET_RALLIES = 15     # 한 세트에 랠리가 적어도 이만큼(15점 세트도 15번은 득점)
SWITCH_PAUSE = 40.0      # 코트를 바꾸느라 랠리 사이가 이만큼 길어진다(초)


def target_of(set_no) -> int:
    return 15 if set_no == 3 else TARGET


WARMUP_PEOPLE = 0.6       # 몸풀기: 서브 무렵 코트의 사람 수가 경기 전체 보통의 이 비율 아래
WARMUP_GAME_WHISTLES = 5  # 사람 수를 모를 때: 서브 호루라기가 들린 랠리가 이만큼 넘고
WARMUP_GAME_SHARE = 0.6   # 이 비율 넘으면 몸풀기가 아니라 경기(초반 작전 타임으로 쉰 것)
WARMUP_BREAK = 60.0       # 사람 수로 몸풀기를 가릴 수 있으면 이만큼(초)만 쉬어도 몸풀기 끝(모르면 SET_BREAK_LOOSE)


def looks_warmup(seg: list[dict], everything: list[dict]) -> bool:
    """긴 휴식 앞 랠리들이 몸풀기였나. 사람 수(on_court)를 알면: 몸풀기는 코트에 몇 명만 흩어져 있고,
    경기 중에는 두 팀이 다 대형을 갖춘다. 경기 초반 긴 휴식(작전 타임·부상)을 몸풀기로 보고
    앞 점수를 지우던 것을 막는다. 사람 수를 모르면 서브 호루라기로 본다(몸풀기 때는 주심이 불지 않는다)."""
    def people(rs):
        v = sorted(r["on_court"] for r in rs if r.get("on_court") is not None)
        return v[len(v) // 2] if len(v) >= 3 else None
    a, b = people(seg), people(everything)
    if a is None or not b:                     # 사람 수를 모르면: 몸풀기 때는 주심이 서브 호루라기를 불지 않는다
        heard = sum(1 for r in seg if (r.get("heard") or {}).get("serve"))
        return not (heard >= WARMUP_GAME_WHISTLES and heard >= WARMUP_GAME_SHARE * len(seg))
    return a < WARMUP_PEOPLE * b


def people_known(seg: list[dict]) -> bool:
    return sum(1 for r in seg if r.get("on_court") is not None) >= 3


def plan_sets(act: list[dict], n_sets: int, empty=None) -> set[int]:
    """경기에 세트가 몇 개였는지 알면: 몸풀기 뒤, 랠리 사이가 가장 긴 곳(n_sets-1군데)을 세트 사이로 본다.
    작전 타임도 두 팀이 다 코트 밖으로 나가 쉬는 시간만으로는 세트 끝과 구분이 어려워서, 가장 긴 휴식을 고른다.
    돌려주는 것: 새 세트(또는 몸풀기 뒤 첫 세트)가 시작하는 랠리 id들."""
    if len(act) < 2 or "start" not in act[0]:
        return set()
    gaps = [(act[i + 1]["start"] - act[i]["end"], i) for i in range(len(act) - 1)]
    w0 = 0                                     # 몸풀기: 앞쪽 랠리 몇 개 뒤 긴 휴식(한 세트는 랠리가 15개는 넘는다)
    for g, i in gaps:
        if i + 1 > MIN_SET_RALLIES:
            break
        if g >= 60:
            if not looks_warmup(act[w0:i + 1], act):
                break                          # 앞이 이미 경기였다: 이 휴식은 작전 타임 등
            w0 = i + 1
    chosen: list[int] = []
    # 코트가 1분 넘게 빈 쉼(코트 교대)을 먼저, 그다음 긴 쉼
    cand = [(empty_between(empty, act[i]["end"], act[i + 1]["start"]), g, i) for g, i in gaps if i >= w0 and g >= 40]
    for _, g, i in sorted(cand, reverse=True):
        if len(chosen) >= n_sets - 1:
            break
        bounds = [w0 - 1] + sorted(chosen + [i]) + [len(act) - 1]
        if all(b - a >= MIN_SET_RALLIES for a, b in zip(bounds, bounds[1:])):
            chosen.append(i)
    return {act[i + 1]["id"] for i in chosen} | ({act[w0]["id"]} if w0 else set())


def score_rallies(rallies: list[dict], our_side: str, overrides: dict | None = None, target: int = TARGET,
                  first_set: int | None = None, starts=None, n_sets: int | None = None, swap: bool = True,
                  empty=None, fixed_starts: bool = False, missed=None) -> list[dict]:
    """랠리별 서브 팀·득점 팀·점수·세트. overrides: {랠리 id(문자열): "us" | "them" | "skip"}.

    서브 팀: 세트 첫 랠리는 영상에서 본 쪽, 그 뒤로는 직전 랠리를 이긴 팀(규칙).
    득점 팀: 다음 랠리의 서브 쪽. 세트 마지막 랠리는 세트가 끝나는 쪽.
    여러 세트를 한 영상에 찍었으면 쉬는 시간으로 세트를 나눈다:
    - 세트가 끝나는 점수 뒤 SET_BREAK 넘게 쉼 / 세트 끝 가까운 점수(5점 안)에서 SET_BREAK_LOOSE 넘게 쉼
    - starts: 사용자가 '여기부터 새 세트'로 고른 랠리 id들
    - 첫 세트가 낮은 점수일 때 길게 쉬면 그 앞은 경기 전 몸풀기(warmup)로 뺀다
    세트마다 코트를 바꾼다(우리 코트가 반대쪽, swap=False면 그대로). 마지막 세트(15점)는 8점에서 한 번 더 바꾼다.
    our_side·target은 영상 첫 세트 기준. first_set: 영상 첫 세트 번호(모르면 None → 1세트부터 센다).
    empty: 코트가 빈 구간들(court_breaks). 1분 넘게 비었으면 점수와 상관없이 세트 사이(코트 교대)로 본다.
    fixed_starts: 세트 시작을 starts로만 정한다(득점 순서에 맞춘 결과: 쉬는 시간으로 따로 나누지 않는다).
    missed: 앱이 영상에서 못 찾은 득점(득점 순서에 맞춘 결과). {"before": {랠리 id: [득점 팀...]}, "after": {...}}
    이 랠리 바로 앞/뒤에 그 득점들이 있었던 것으로 점수에 넣는다(뒤 점수가 1점씩 밀리지 않게)."""
    overrides = {str(k): v for k, v in (overrides or {}).items()}
    starts = {int(x) for x in (starts or [])}
    act = [r for r in rallies if overrides.get(str(r["id"])) != "skip"]
    starts |= {r["id"] for r in act if r.get("board_set")}   # 점수판이 0:0으로 돌아간 뒤 첫 랠리
    auto_split = not n_sets                   # 세트 수를 알면 쉬는 시간 규칙 대신 가장 긴 휴식으로 나눈다
    if n_sets and not fixed_starts:
        starts = starts | plan_sets(act, n_sets, empty)
    flip = {"near": "far", "far": "near"}
    n = n0 = first_set if isinstance(first_set, int) else 1
    tgt = target if not isinstance(first_set, int) else target_of(n)
    side, swapped = our_side, False
    out, us, them, over, fresh, seg0, ended_any = [], 0, 0, False, True, 0, False
    miss_b = {str(k): v for k, v in ((missed or {}).get("before") or {}).items()}
    miss_a = {str(k): v for k, v in ((missed or {}).get("after") or {}).items()}

    def add_missed(pts):                       # 못 찾은 득점을 점수에 넣는다(마지막 세트 8점 코트 교대 포함)
        nonlocal us, them, side, swapped
        for w in pts:
            if w == "us":
                us += 1
            elif w == "them":
                them += 1
            if tgt == 15 and not swapped and max(us, them) >= SWITCH_AT:
                side, swapped = flip[side], True
        return [w for w in pts if w in ("us", "them")]

    for k, r in enumerate(act):
        pre = add_missed(miss_b.get(str(r["id"])) or []) if not over else []
        team = lambda s, side=side: "us" if s == side else "them"
        server = pre[-1] if pre else \
            team(r["serve_side"]) if fresh or not out else (out[-1]["winner"] or team(r["serve_side"]))
        fresh = False
        nxt = act[k + 1] if k + 1 < len(act) else None
        gap = (nxt["start"] - r["end"] if "start" in nxt and "end" in r else 0.0) if nxt else None
        finishing = "us" if set_over(us + 1, them, tgt) else "them" if set_over(us, them + 1, tgt) else None
        deciding = tgt == 15
        lead = max(us, them)
        changed = nxt is not None and "start" in nxt and empty_between(empty, r["end"], nxt["start"])
        if changed and deciding and not swapped and lead + 1 >= SWITCH_AT \
                and not empty_between([e for e in empty or [] if len(e) == 2], r["end"], nxt["start"]):
            changed = False                    # 마지막 세트 8점 코트 교대: 유니폼이 바뀌어도 세트는 그대로
        brk = None                             # 이 랠리 뒤에 세트가 바뀌는지(점수 매기기 전에 아는 것)
        if nxt is not None and not over and n < 5:
            if nxt["id"] in starts:
                brk = "warmup" if not ended_any and lead < tgt - 5 and n == n0 and not fixed_starts else "manual"
            elif not auto_split or fixed_starts:
                pass
            elif changed and not ended_any and n == n0 and lead < 10 and looks_warmup(act[seg0:k + 1], act):
                brk = "warmup"
            elif changed:                      # 코트 교대: 점수가 세트 끝이 아니어도 세트가 바뀐다(점수 확인 필요)
                brk = "end" if finishing else "loose"
            elif gap >= SET_BREAK and finishing:
                brk = "end"
            elif gap >= SET_BREAK_LOOSE and lead >= tgt - 5:
                brk = "loose"
            elif gap >= (WARMUP_BREAK if people_known(act[seg0:k + 1]) else SET_BREAK_LOOSE) \
                    and not ended_any and n == n0 and lead < 10 and looks_warmup(act[seg0:k + 1], act):
                brk = "warmup"

        def next_side(w):                      # w가 이기면 다음 랠리 때 우리 코트(마지막 세트 8점 코트 교대)
            a, b = (us + 1, them) if w == "us" else (us, them + 1)
            return flip[side] if deciding and not swapped and max(a, b) >= SWITCH_AT else side

        if nxt is None or brk in ("end", "manual", "loose"):
            # 세트 마지막 랠리: 세트를 끝낼 수 있는 팀, 아니면 앞선 팀(같으면 모름)
            auto = finishing or (None if nxt is None or us == them else "us" if us > them else "them")
        elif brk == "warmup":
            auto = None
        elif over:
            auto = team(nxt["serve_side"])
        else:
            ok = [w for w in ("us", "them") if ("us" if nxt["serve_side"] == next_side(w) else "them") == w]
            if len(ok) == 2:                   # 8점 코트 교대 여부로 둘 다 말이 됨: 코트를 바꾸느라 오래 쉬었으면 교대
                sw = [w for w in ok if next_side(w) != side]
                ok = sw if gap >= SWITCH_PAUSE else [w for w in ok if w not in sw]
            auto = ok[0] if len(ok) == 1 else team(nxt["serve_side"])
        if r.get("won") in ("near", "far") and brk != "warmup":
            auto = team(r["won"])              # 점수판 영상에서 바뀐 칸: 다음 서브 쪽보다 확실하다
        fixed = overrides.get(str(r["id"]))
        winner = fixed if fixed in ("us", "them") else auto
        before, court = (us, them), side
        if not over and winner == "us":
            us += 1
        elif not over and winner == "them":
            them += 1
        if not over and winner and deciding and not swapped and max(us, them) >= SWITCH_AT:
            side, swapped = flip[side], True
        row = {"id": r["id"], "server": server, "winner": winner, "auto": auto, "fixed": fixed in ("us", "them"),
               "before": list(before), "after": [us, them], "after_end": over, "set": n, "target": tgt,
               "court": court}                 # 이 랠리 때 우리 코트(near/far)
        if pre:
            row["missed_before"] = pre
        post = add_missed(miss_a.get(str(r["id"])) or []) if not over else []
        if post:
            row["missed_after"] = post
            row["after"] = [us, them]
        out.append(row)
        ended = set_over(us, them, tgt)
        over = over or ended
        if brk is None and nxt is not None and n < 5 and (nxt["id"] in starts
                                                           or (auto_split and over and (gap >= SET_BREAK or changed))):
            brk = "end"                        # 세트 끝난 뒤 공 주고받기가 있었어도 길게 쉬면 다음 세트
        if brk == "warmup":                    # 몸풀기: 지금까지를 점수에서 빼고 같은 세트를 0:0부터
            for x in out[seg0:]:
                x.update(warmup=True, after_end=True, winner=None, after=[0, 0], before=[0, 0])
            us = them = 0
            over, fresh, seg0 = False, True, len(out)
            side, swapped = our_side, False
        elif brk:
            if brk in ("loose", "manual") and not ended:
                row["set_forced"] = True       # 세트 끝 점수가 안 됐는데 세트가 바뀜: 점수 확인 필요
            if brk == "manual":
                row["set_manual"] = True
            row["set_end"] = True
            ended_any = True
            n += 1                             # 다음 세트: 점수 0:0, 코트 교대
            tgt = target_of(n)
            us = them = 0
            over, fresh, seg0 = False, True, len(out)
            side, swapped = (our_side if (n - n0) % 2 == 0 or not swap else flip[our_side]), False
    return out


def sets_of(score: list[dict]) -> list[dict]:
    """세트별 마지막 점수: [{no, final, target, forced}]."""
    sets: dict[int, dict] = {}
    for s in score:
        d = sets.setdefault(s.get("set", 1), {"no": s.get("set", 1), "final": [0, 0], "target": s.get("target", TARGET),
                                              "forced": False})
        if s.get("warmup"):
            continue
        if not s["after_end"]:
            d["final"] = s["after"]
        d["forced"] = d["forced"] or bool(s.get("set_forced"))
    return list(sets.values())


FIT_MAX_CHANGES = 12      # 실제 점수에 맞출 때 많아야 이만큼만 고친다(그보다 많이 틀리면 세트 나누기부터 틀린 것)

FAKE_SOON = (3.0, 10.0)   # 앞 랠리가 끝나고 이 사이에 시작: 끝 호루라기·판정·서브 호루라기·서브까지 하기엔 이르다
#                           (3초 안은 앞 랠리 끝을 늦게 잡은 것이라 따지지 않는다)
TRIM_MAX_COST = 0.75      # 의심 점수가 이보다 낮은(가짜 같은) 랠리만 세트 끝 맞추기로 뺀다
TRIM_MAX = 6              # 한 세트에서 많아야 이만큼만 뺀다


def fake_cost(r: dict, prev_end: float | None) -> float:
    """랠리를 '랠리 아님'으로 빼는 비용(낮을수록 가짜 같다, 보통 랠리는 0.8~1.4).
    진짜 랠리는 서브 호루라기로 시작해 끝 호루라기로 끝나고(주심은 늘 분다), 앞 랠리 끝에서 서브까지
    호루라기 두 번과 판정이 있어 몇 초는 걸린다. 짧기만 한 랠리는 서브 범실·에이스일 수 있어
    끝 호루라기가 없을 때만 의심한다."""
    heard = r.get("heard") or {}
    c = 1.1
    if not heard.get("serve") or r.get("no_whistle"):
        c -= 0.5
    if heard.get("end"):
        c += 0.3
    else:
        c -= 0.3
        if (r.get("end", 0) - r.get("start", 0)) < 5 or r.get("flights", 99) <= 5:
            c -= 0.2
    gap = r.get("start", 0) - prev_end if prev_end is not None else None
    if gap is not None and FAKE_SOON[0] <= gap < FAKE_SOON[1]:
        c -= 0.2 + 0.02 * (FAKE_SOON[1] - gap)    # 앞 랠리 끝에 가까울수록 더 의심
    return round(c, 3)


def _court_change_sets(score: list[dict], rallies: list[dict], empty) -> dict[int, tuple[int, bool]]:
    """코트 교대(코트가 1분 넘게 빔)로 끝난 세트마다 (세트 끝 점수 뒤에 남은 랠리 수, 교대 직전 랠리 때 세트 끝 점수인지)."""
    by = {r["id"]: r for r in rallies}
    rows = [x for x in score if not x.get("warmup")]
    out = {}
    for k, row in enumerate(rows):
        nxt = rows[k + 1] if k + 1 < len(rows) else None
        if nxt is None or nxt.get("set") == row.get("set"):
            continue
        a, b = by.get(row["id"]), by.get(nxt["id"])
        if not a or not b or "end" not in a or "start" not in b or not empty_between(empty, a["end"], b["start"]):
            continue
        extra = sum(1 for x in rows if x.get("set") == row.get("set") and x.get("after_end"))
        out[row["set"]] = (extra, set_over(*row["after"], row["target"]))
    return out


UNHEARD_MIN = 10     # 끝 호루라기를 들은 랠리가 이만큼 넘고
UNHEARD_RATE = 0.85  # 그중 이만큼 넘게 서브 호루라기도 들었으면 이 영상은 호루라기가 잘 들린다


def drop_unheard(res: dict) -> list[int]:
    """호루라기가 잘 들리는 영상에서 서브 호루라기 없이 시작한 장면은 랠리가 아니다.

    주심은 랠리마다 꼭 끝 호루라기 → 득점 판정 → 서브 호루라기를 분다. 함성에 묻혀 못 듣는 영상을 위해
    '길고 공이 여러 번 오간' 장면은 서브 호루라기 없이도 랠리로 남겨 두는데(no_whistle), 서브 호루라기를
    거의 다 듣는 영상이라면 그런 장면은 코트 옆 공 이동·부상 중단·작전 타임 중 공 놀이다."""
    R = res.get("rallies") or []
    ov = res.setdefault("overrides", {})
    heard_end = [r for r in R if (r.get("heard") or {}).get("end")]
    if len(heard_end) < UNHEARD_MIN or sum(1 for r in heard_end if r["heard"].get("serve")) < UNHEARD_RATE * len(heard_end):
        return []
    out = []
    for r in R:
        if r.get("no_whistle") and str(r["id"]) not in ov:
            ov[str(r["id"])] = "skip"
            r["unheard_skip"] = True
            out.append(r["id"])
    return out


PRE_RHYTHM_GAP = 45.0   # 경기가 시작되면 서브가 이만큼(초) 안 간격으로 이어진다
PRE_RHYTHM_N = 3        # 이만큼의 간격이 연달아 짧으면(랠리 N+1개) 경기 중으로 본다
PRE_PAUSE = 30.0        # 경기 시작 앞에는 이만큼 넘게 쉰다(정렬·인사·모여서 파이팅)
PRE_MAX = 8             # 경기 시작 전 장면으로 뺄 수 있는 최대 개수(그보다 많으면 이미 경기 중이었다)


def drop_pre_match(res: dict) -> list[int]:
    """경기 시작 전 몸풀기·정렬 때 공이 오간 장면을 뺀다.

    경기가 시작되면 랠리가 20~30초 간격으로 이어진다. 그런 흐름이 처음 시작되는 랠리 앞에 30초 넘게 쉬었고,
    그 앞 장면이 몇 개 안 되며 어느 것도 서브·끝 호루라기를 다 듣지 못했으면 경기 전 장면이다
    (몸풀기 때는 주심이 랠리마다 호루라기를 불지 않는다). 뺀 랠리 id들을 돌려준다(pre_match 표시)."""
    ov = res.setdefault("overrides", {})
    act = sorted((r for r in res.get("rallies") or [] if ov.get(str(r["id"])) != "skip"), key=lambda r: r["start"])
    for i in range(len(act) - PRE_RHYTHM_N):
        if all(act[j + 1]["start"] - act[j]["start"] <= PRE_RHYTHM_GAP for j in range(i, i + PRE_RHYTHM_N)):
            break
    else:
        return []
    pre = act[:i]
    if not pre or len(pre) > PRE_MAX or act[i]["start"] - pre[-1]["end"] < PRE_PAUSE:
        return []
    if any((r.get("heard") or {}).get("serve") and (r.get("heard") or {}).get("end") for r in pre):
        return []                              # 호루라기가 다 들린 장면이 있으면 경기의 첫 점일 수 있다
    out = []
    for r in pre:
        if str(r["id"]) not in ov:
            ov[str(r["id"])] = "skip"
            r["pre_match"] = True
            out.append(r["id"])
    return out


TIMEOUT_CALL_AFTER = 9.0    # 랠리 끝 호루라기 뒤 이만큼(초) 안에 또 분 호루라기는 서브 신호가 아니라 작전 타임·교체 신호일 수 있다
TIMEOUT_END_GRACE = 3.0
TIMEOUT_PAUSE = (25.0, 75.0)  # 그 뒤 이만큼(초) 쉬면 작전 타임(30초 안팎)이다. 더 길면 세트 사이라 따지지 않는다


def drop_timeout_calls(res: dict) -> list[int]:
    """랠리 끝 호루라기 바로 뒤의 작전 타임·교체 신호를 서브 신호로 잘못 들어 생긴 장면을 뺀다.

    주심은 랠리 끝 호루라기를 불고 득점 팀을 알린 뒤 서브 호루라기를 분다(보통 9초 넘게 걸린다).
    끝 호루라기 뒤 9초 안에 또 호루라기가 울렸는데 그 장면에 끝 호루라기가 없고, 그 뒤 25~75초 쉬었으면
    작전 타임(부심 신호) 장면이다. 뺀 랠리 id들을 돌려준다(timeout_call 표시)."""
    ov = res.setdefault("overrides", {})
    W = sorted(res.get("whistles") or [], key=lambda w: w["t"])
    act = sorted((r for r in res.get("rallies") or [] if ov.get(str(r["id"])) != "skip"), key=lambda r: r["start"])
    lo, hi = TIMEOUT_PAUSE
    out = []
    for i, r in enumerate(act[:-1]):
        h = r.get("heard") or {}
        if not h.get("serve") or h.get("end") or str(r["id"]) in ov:
            continue
        if not lo < act[i + 1]["start"] - r["end"] < hi:
            continue
        sw = [w for w in W if w["kind"] == "serve" and r["start"] - 12 <= w["t"] <= r["start"] + 3]
        if not sw:
            continue
        if any(w["kind"] == "end" and r["start"] <= w["t"] <= r["end"] + TIMEOUT_END_GRACE for w in W):
            continue                           # 랠리 끝나자마자 끝 호루라기가 울렸으면 진짜 랠리다
        before = [w for w in W if w["t"] < sw[-1]["t"] - 0.5]
        if before and before[-1]["kind"] == "end" and sw[-1]["t"] - before[-1]["t"] < TIMEOUT_CALL_AFTER:
            out.append(r)
    for r in out:
        ov[str(r["id"])] = "skip"
        r["timeout_call"] = True
    return [r["id"] for r in out]


def trim_set_ends(res: dict) -> list[int]:
    """코트 교대 직전 랠리가 세트의 마지막 득점이어야 한다. 그보다 앞서 세트 끝 점수가 됐으면 가짜 랠리
    (득점 뒤 코트 옆 공 이동·서브 준비 동작 등)가 섞인 것: 그 세트에서 가장 가짜 같은 랠리부터 하나씩 빼서
    세트가 교대 직전에 딱 끝나면 멈춘다. 빼서 세트 끝 점수가 모자라게 되는 랠리는 다시 넣고 다음 것을 본다.
    뺀 랠리 id들을 돌려준다(res["overrides"]에 'skip', 랠리에 set_trim 표시)."""
    ov = res.setdefault("overrides", {})
    by = {r["id"]: r for r in res["rallies"]}

    def check():
        sc = score_match(res)["score"]
        return sc, _court_change_sets(sc, res["rallies"], res.get("empty"))

    trimmed: list[int] = []
    sc, sets = check()
    for n in sorted(sets):
        tried: set[int] = set()
        done = 0
        while sets.get(n, (0, True))[0] > 0 and done < TRIM_MAX:
            rows = [x for x in sc if not x.get("warmup") and x.get("set") == n]
            cand = sorted((fake_cost(by[x["id"]], by[rows[k - 1]["id"]].get("end") if k else None), x["id"])
                          for k, x in enumerate(rows))
            cand = [i for c, i in cand if c < TRIM_MAX_COST and i not in tried and str(i) not in ov]
            if not cand:
                break
            rid = cand[0]
            tried.add(rid)
            ov[str(rid)] = "skip"
            sc2, sets2 = check()
            if n not in sets2 or not sets2[n][1]:      # 빼니 세트 끝 점수가 안 된다: 진짜 랠리였을 것
                del ov[str(rid)]
                continue
            sc, sets = sc2, sets2
            by[rid]["set_trim"] = True
            trimmed.append(rid)
            done += 1
    score_match(res)
    return trimmed


def _serve_doubt(rallies: list[dict]) -> dict[int, float]:
    """랠리 id → 서브 쪽 판정이 틀렸을 법한 정도(0 확실 ~ 1 모름). 득점 팀을 바꾸는 비용으로 쓴다."""
    split = split_formations([r.get("receive") for r in rallies])
    out = {}
    for r in rallies:
        if r.get("receive") is not None and r.get("receive_far") is not None:
            d = 1.0 - min(1.0, abs(r["receive_far"] - r["receive"]) / (TWO_VIEW_DIFF + 1))    # 양쪽 코트를 다 셌으면 차이로
        elif split and r.get("receive") is not None:
            lo, hi = split
            cut = lo + 0.3 * (hi - lo)
            d = 1.0 - min(1.0, abs(r["receive"] - cut) / max(0.5 * (hi - lo), 1e-6))
        else:
            d = 0.35 if r.get("sure") else 0.7
        if (r.get("ref") or {}).get("agree") is False:
            d = min(1.0, d + 0.3)              # 주심 팔 신호와 다르면 더 의심
        b = r.get("board")
        if b and b.get("conf", 0) >= BOARD_USE:
            d = d * 0.4 if b["side"] == r["serve_side"] else min(1.0, d + 0.4)   # 점수판과 같으면 덜, 다르면 더 의심
        out[r["id"]] = round(d, 3)
    return out


def fit_finals(res: dict, finals: list, overrides: dict | None = None) -> dict:
    """사용자가 알려 준 세트별 실제 점수([[우리, 상대], ...], 모르는 세트는 None)에 맞게 고칠 것을 찾는다.
    가장 의심스러운 랠리부터: 득점 팀 바꾸기(다음 랠리 서브 쪽이 틀렸을 때) 또는 랠리 빼기(호루라기만 있고 랠리가
    아니었을 때). 사용자가 직접 고친 것은 건드리지 않는다. 돌려주는 것: {overrides, changed, matched, sets}."""
    st = res["settings"]
    base = {str(k): v for k, v in (overrides if overrides is not None else res.get("overrides") or {}).items()}
    want = [list(f) if f else None for f in finals]
    n_sets = st.get("sets_total") or (len(want) if len(want) > 1 else None)
    rallies = res["rallies"]
    doubt = _serve_doubt(rallies)
    order = {r["id"]: k for k, r in enumerate(rallies)}

    swap = st.get("swap_sets") is not False

    def run(ov):
        sc = score_rallies(rallies, st["our_side"], ov, set_target(st), st.get("set_no"), st.get("set_starts"), n_sets,
                           swap=swap, empty=res.get("empty"), fixed_starts=bool(st.get("points")),
                                 missed=st.get("missed"))
        sets = sets_of(sc)
        err = 0
        for k, w in enumerate(want):
            if w is None:
                continue
            got = sets[k]["final"] if k < len(sets) else [0, 0]
            err += abs(got[0] - w[0]) + abs(got[1] - w[1])
        return err, sc, sets

    ov = dict(base)
    err, sc, sets = run(ov)
    if st.get("swap_sets") is None and sum(1 for w in want if w) >= 2:
        # 세트 사이에 코트를 바꿨는지 사용자가 안 정했으면: 실제 점수와 더 가까운 쪽으로(대회마다 다르다)
        swap = False
        e2, sc2, sets2 = run(ov)
        if e2 < err:
            err, sc, sets = e2, sc2, sets2
        else:
            swap = True
    changed: dict[str, str] = {}
    cost_total = 0.0
    while err and len(changed) < FIT_MAX_CHANGES:
        best = None
        rows = [x for x in sc if not x.get("warmup")]
        for k, row in enumerate(rows):
            rid = str(row["id"])
            if rid in base or rid in changed or row.get("after_end"):
                continue
            nxt = rows[k + 1]["id"] if k + 1 < len(rows) else None
            r = rallies[order[row["id"]]]
            flip_cost = 1.2 - (doubt.get(nxt, 0.7) if nxt is not None else 0.7)
            short = (r.get("end", 0) - r.get("start", 0)) < 5 or r.get("flights", 99) <= 5
            skip_cost = (0.4 if short or r.get("no_whistle") else 1.1) + (0.4 if (r.get("heard") or {}).get("serve") else 0.0)
            for v, cost in ((("them" if row["winner"] == "us" else "us"), flip_cost), ("skip", skip_cost)):
                if row["winner"] is None and v != "skip":
                    continue
                e, s2, se2 = run({**ov, rid: v})
                if e >= err:
                    continue
                key = (cost / (err - e), cost)
                if best is None or key < best[0]:
                    best = (key, rid, v, e, s2, se2, cost)
        if best is None:
            break
        _, rid, v, err, sc, sets, cost = best
        ov[rid] = v
        changed[rid] = v
        cost_total += cost
    return {"overrides": ov, "changed": changed, "matched": err == 0, "error": err,
            "sets": [s["final"] for s in sets], "swap_sets": swap}


ALIGN_MISS = 3.0         # 득점 순서 맞추기: 앱이 못 찾은 랠리로 두는 벌점(랠리 하나를 빼는 것보다 드물다)
ALIGN_SET = 0.75          # 세트 첫 점을 길게 쉬지 않은 랠리에 붙이는 값
ALIGN_SET_GAP = 40.0      # 앞 진짜 랠리와 이만큼(초) 넘게 쉬었으면 세트 첫 점으로 자연스럽다
ALIGN_SET_GLUE = 2.0       # 다음 장면과 이만큼(초) 안으로 붙은 장면을 세트 첫 점으로 잡는 값
ALIGN_SET_GLUE_GAP = 2.0
ALIGN_SET_NOEND = 0.5     # 끝 호루라기를 못 들은 장면을 세트 첫 점으로 잡는 값
ALIGN_SET_UNHEARD = 0.5  # 서브 호루라기를 못 들은 장면을 세트 첫 점으로 잡는 값
ALIGN_SIDE = 1.0         # 순서로 본 서브 쪽과 앱이 본 서브 쪽이 다를 때 벌점(앱이 확신할수록 크다)
RESERVE_LEN = 8.0        # '서브 실패하면 한 번 더' 규칙: 이보다 짧은 랠리 뒤
RESERVE_GAP = 25.0       # 이만큼(초) 안에 같은 쪽이 다시 서브하면 실패한 첫 서브일 수 있다
LEARN_GRID = 6           # 선수 배치: 화면을 이만큼 칸으로 나눠 사람 수를 센다(키 작음/보통/큼 따로)
LEARN_LAM = 10.0         # 배치로 서브 쪽 배우기: 너무 맞추지 않게 누르는 정도
LEARN_BALL = 3.0         # 배울 때 공으로 본 서브 쪽의 무게
LEARN_MIN = 20           # 서브 쪽을 아는 짝지은 랠리가 이만큼은 돼야 배운다


def people_feature(frames) -> np.ndarray:
    """서브 직전 사람 상자들 → 칸별 사람 수(키 작음/보통/큼 × 세로 × 가로), 장면들 평균."""
    G = LEARN_GRID
    vs = []
    for fr in frames or []:
        v = np.zeros((3, G, G))
        for x, y, w, h in fr:
            cx = min(G - 1, max(0, int((x + w / 2) * G)))
            fy = min(G - 1, max(0, int((y + h) * G)))
            v[0 if h < 0.15 else 1 if h < 0.25 else 2, fy, cx] += 1
        vs.append(v.ravel())
    return np.mean(vs, 0) if vs else np.zeros(3 * G * G)


def _logistic(X: np.ndarray, y: np.ndarray, lam: float) -> np.ndarray:
    Z = np.c_[X, np.ones(len(X))]
    w = np.zeros(Z.shape[1])
    for _ in range(50):
        p = 1 / (1 + np.exp(-np.clip(Z @ w, -30, 30)))
        g = Z.T @ (p - y) + lam * w
        H = (Z.T * (p * (1 - p))) @ Z + lam * np.eye(len(w))
        w -= np.linalg.solve(H, g)
    return w


def learn_sides(A: list[dict], labels: dict[int, str], doubt: dict) -> list[float] | None:
    """짝지은 랠리들의 서브 쪽(득점 순서로 안 것)으로 이 영상의 '선수 배치 → 서브 쪽'을 배워
    모든 랠리의 '가까운 쪽 서브일 확률'을 낸다. 배치를 남기지 않은 옛 결과거나 짝이 적으면 None."""
    if len(labels) < LEARN_MIN or sum(1 for a in A if a.get("people")) < 0.7 * len(A):
        return None
    X = np.array([people_feature(a.get("people")) for a in A])
    X = (X - X.mean(0)) / (X.std(0) + 1e-6)
    ball = np.array([(1 if a.get("serve_side") == "near" else -1) * (1 - doubt.get(a["id"], 0.5)) for a in A])
    F = np.c_[X, ball * LEARN_BALL]
    idx = [k for k in range(len(A)) if k in labels]
    y = np.array([labels[k] == "near" for k in idx], float)
    if y.min() == y.max():
        return None
    w = _logistic(F[idx], y, LEARN_LAM)
    z = np.c_[F, np.ones(len(A))] @ w
    return list(1 / (1 + np.exp(-np.clip(z, -30, 30))))


def align_points(res: dict, points: list) -> dict:
    """사용자가 적은 세트별 득점 순서(["us", "them", ...] 세트마다)를 앱이 찾은 랠리에 맞춘다.

    득점 순서를 알면 랠리마다 서브 팀도 안다(앞 랠리를 이긴 팀이 서브). 앱이 본 서브 쪽과 가장 잘 맞게
    랠리를 짝짓고(동적 계획법), 짝이 없는 앱 랠리는 '랠리 아님'(작전 타임·공 이동·몸풀기)으로 뺀다.
    돌려주는 것: {overrides(모든 랠리의 득점 팀/skip), set_starts, skipped, missing(앱이 못 찾은 득점 수)}."""
    st = res["settings"]
    flip = {"near": "far", "far": "near"}
    swap = st.get("swap_sets") is not False
    side = st.get("our_side") or "near"
    T = []                                     # (세트 번호(0부터), 서브 쪽(세트 첫 랠리는 모름), 득점 팀)
    for si, seq in enumerate(points):
        if si and swap:
            side = flip[side]
        swapped, us, them = False, 0, 0
        deciding = target_of((st.get("set_no") or 1) + si) == 15     # 3세트는 8점에서 코트를 바꾼다
        for j, p in enumerate(seq):
            srv = None if j == 0 else seq[j - 1]
            T.append((si, None if srv is None else (side if srv == "us" else flip[side]), p))
            us, them = us + (p == "us"), them + (p == "them")
            if deciding and not swapped and max(us, them) >= SWITCH_AT:
                side, swapped = flip[side], True
    A = res["rallies"]
    old = {str(k): v for k, v in (res.get("overrides") or {}).items()}
    doubt = _serve_doubt(A)
    n, m = len(A), len(T)

    pnear: list[float] | None = None          # 선수 배치로 배운 '가까운 쪽 서브일 확률'(두 번째 맞추기부터)

    def match_cost(k, t):
        if t[1] is None:
            return 0.0
        if pnear is not None:
            return 2 * ALIGN_SIDE * (1 - pnear[k] if t[1] == "near" else pnear[k])
        a = A[k]
        return 0.0 if a.get("serve_side") == t[1] else (1 - doubt.get(a["id"], 0.5)) * ALIGN_SIDE

    def skip_cost(a):
        heard = a.get("heard") or {}
        c = 1.0
        if old.get(str(a["id"])) == "skip" and not a.get("timeout_call"):
            c = 0.3                            # 앱도 랠리 아니라고 본 것(작전 타임 신호 판단은 득점 순서가 더 믿을 만하다)
        if not heard.get("serve"):
            c = min(c, 0.5)
        if heard.get("serve") and heard.get("end"):
            c += 0.4
        if a.get("end", 0) - a.get("start", 0) < 4:
            c -= 0.2
        if a.get("flights", 0) >= 12:
            c += 0.3
        return max(c, 0.1)

    sc_skip = [skip_cost(a) for a in A]
    # 세트 첫 점: 앞 세트의 마지막 진짜 랠리(서브 호루라기를 들은 랠리)와 길게 쉰(코트 교대·세트 사이) 뒤,
    # 주심이 서브 호루라기를 분 랠리여야 자연스럽다. 앞 세트 끝 바로 뒤 공 줍기나 세트 사이 몸풀기를
    # 다음 세트 첫 점으로 잡지 않게 한다.
    empty = res.get("empty")
    new_set, last_end = [], None
    for k, a in enumerate(A):
        c = 0.0
        if k and last_end is not None and a.get("start", 0) - last_end < ALIGN_SET_GAP \
                and not empty_between(empty, last_end, a.get("start", 0)):
            c += ALIGN_SET
        if k and not (a.get("heard") or {}).get("serve"):
            c += ALIGN_SET_UNHEARD
        if k and not (a.get("heard") or {}).get("end"):
            c += ALIGN_SET_NOEND
        if k and k + 1 < n and A[k + 1].get("start", 0) - a.get("end", 0) < ALIGN_SET_GLUE_GAP:
            c += ALIGN_SET_GLUE     # 바로 다음 장면과 붙어 있으면 서브 전 공 튀기기 조각일 때가 많다
        new_set.append(c)
        if (a.get("heard") or {}).get("serve"):
            last_end = a.get("end", a.get("start", 0))
    if st.get("second_serve"):                    # 대회 규칙 '서브 실패하면 한 번 더': 같은 쪽이 곧 다시 서브한 짧은 랠리는
        for k in range(n - 1):                 # 실패한 첫 서브(점수 없음)일 수 있다
            a, b = A[k], A[k + 1]
            if b.get("serve_side") == a.get("serve_side") and a.get("end", 0) - a.get("start", 0) < RESERVE_LEN \
                    and b.get("start", 0) - a.get("end", 0) < RESERVE_GAP:
                sc_skip[k] = max(0.1, sc_skip[k] * 0.5)
    INF = float("inf")

    def solve():
        D = np.full((n + 1, m + 1), INF)
        B = np.zeros((n + 1, m + 1), np.int8)
        D[0, 0] = 0.0
        for i in range(n + 1):
            for j in range(m + 1):
                d = D[i, j]
                if d == INF:
                    continue
                if i < n and j < m:
                    c = d + match_cost(i, T[j]) + (new_set[i] if j and T[j][0] != T[j - 1][0] else 0.0)
                    if c < D[i + 1, j + 1]:
                        D[i + 1, j + 1], B[i + 1, j + 1] = c, 0
                if i < n and d + sc_skip[i] < D[i + 1, j]:
                    D[i + 1, j], B[i + 1, j] = d + sc_skip[i], 1
                if j < m and d + ALIGN_MISS < D[i, j + 1]:
                    D[i, j + 1], B[i, j + 1] = d + ALIGN_MISS, 2
        return B

    B = solve()
    # 짝지은 랠리의 서브 쪽(득점 순서로 안 것)으로 이 영상의 선수 배치를 배워 한 번 더 맞춘다
    labels, i, j = {}, n, m
    while i > 0 or j > 0:
        b = B[i, j]
        if b == 0 and T[j - 1][1] is not None:
            labels[i - 1] = T[j - 1][1]
        i, j = (i - 1, j - 1) if b == 0 else (i - 1, j) if b == 1 else (i, j - 1)
    pnear = learn_sides(A, labels, doubt)
    if pnear is not None:
        B = solve()
    i, j = n, m
    ov: dict[str, str] = {}
    path = []                                  # 앞에서부터: ("m", 랠리 id, 세트) 짝 / ("x", 득점 팀, 세트) 못 찾은 득점
    while i > 0 or j > 0:
        b = B[i, j]
        if b == 0:
            ov[str(A[i - 1]["id"])] = T[j - 1][2]
            path.append(("m", str(A[i - 1]["id"]), T[j - 1][0]))
            i, j = i - 1, j - 1
        elif b == 1:
            ov[str(A[i - 1]["id"])] = "skip"
            i -= 1
        else:
            path.append(("x", T[j - 1][2], T[j - 1][0]))
            j -= 1
    path.reverse()
    starts, before, after = [], {}, {}
    prev, pend = None, []                      # 앞서 짝지은 랠리(id, 세트), 아직 붙일 랠리가 없는 못 찾은 득점
    for kind, v, si in path:
        if kind == "x":
            pend.append((si, v))
            continue
        if prev is not None and prev[1] != si:
            starts.append(int(v))
            left = [p for s_, p in pend if s_ == prev[1]]   # 앞 세트 끝의 못 찾은 득점: 앞 세트 마지막 랠리 뒤
            if left:
                after.setdefault(prev[0], []).extend(left)
        here = [p for s_, p in pend if s_ == si]
        if here:
            before[v] = here
        pend, prev = [], (v, si)
    if prev is not None:
        left = [p for s_, p in pend if s_ == prev[1]]
        if left:
            after.setdefault(prev[0], []).extend(left)
    missing = sum(1 for x in path if x[0] == "x")
    return {"overrides": ov, "set_starts": sorted(starts), "missing": missing,
            "skipped": sum(1 for v in ov.values() if v == "skip"),
            "missed": {"before": before, "after": after}}


GUESS_UNFINISHED = 6      # 세트 수 짐작: 끝나는 점수가 안 된 채 끝난 세트(마지막 세트 빼고) 하나를 이만큼 '세트 끝난 뒤 랠리'로 친다
GUESS_MARGIN = 3          # 짐작한 세트 수가 '모름'보다 이만큼은 더 잘 맞아야 쓴다


def guess_sets(res: dict) -> int | None:
    """영상에 든 세트 수를 사용자가 안 알려 줬을 때: 2·3세트로 나눠 보고(가장 긴 쉼으로) 점수가 더 말이 되면 그 수.
    말이 되는 정도: 세트가 끝난 뒤에 남는 랠리 수 + 끝나는 점수가 안 됐는데 끝난 세트(마지막 세트 빼고).
    쉬는 시간 규칙만으로 나누면 코트 교대에도 코트 안에 사람이 남은 영상(남해 결승)에서 세트를 엉뚱하게 나눈다."""
    st = res.get("settings") or {}
    if st.get("sets_total") or st.get("points") or st.get("set_starts"):
        return None

    def cost(n):
        r = {**res, "settings": {**st, "sets_total": n}}
        score_match(r)
        if n and len(r["sets"]) != n:
            return None
        after = sum(1 for x in r["score"] if x.get("after_end") and not x.get("warmup"))
        unfinished = sum(not set_over(*x["final"], x["target"]) for x in r["sets"][:-1])
        return after + GUESS_UNFINISHED * unfinished

    base = cost(None)
    best = min(((c, n) for n in (2, 3) if (c := cost(n)) is not None), default=None)
    if base is None or best is None or best[0] + GUESS_MARGIN > base:
        return None
    return best[1]


def score_match(res: dict) -> dict:
    """결과(res)의 점수·세트·최종 점수를 다시 센다."""
    st = res["settings"]
    res["target"] = set_target(st)
    res["score"] = score_rallies(with_layout(res)["rallies"], st["our_side"], res.get("overrides"), res["target"], st.get("set_no"),
                                 st.get("set_starts"), st.get("sets_total"), swap=st.get("swap_sets") is not False,
                                 empty=res.get("empty"), fixed_starts=bool(st.get("points")),
                                 missed=st.get("missed"))
    res["sets"] = sets_of(res["score"])
    res["final"] = res["sets"][-1]["final"] if res["sets"] else [0, 0]
    return res


# ---------------------------------------------------------------- 4) 장면·모음 영상

def split_rally(result: dict, rally: dict, at: float, new_id: int) -> dict:
    """랠리를 at초에서 둘로 나눈다. rally는 앞부분(끝을 줄임), 돌려주는 것은 뒷부분(새 랠리).

    뒷부분의 서브는 at 근처에서 시작한 첫 공 비행으로 찾고, 서브 위치가 비슷한 다른 랠리들로 쪽(near/far)을 정한다.
    공 비행 기록이 없으면 앞 랠리 쪽을 그대로 쓰고 '확인 필요'로 둔다."""
    end = rally["end"]
    fl = [f for f in result.get("flights_all") or [] if at - 1.0 <= f[0] < end]
    before = [f for f in result.get("flights_all") or [] if rally["start"] <= f[0] and f[1] <= at]
    second = {"id": new_id, "start": round(at, 2), "end": end, "serve_side": rally["serve_side"], "sure": False,
              "flights": len(fl), "serve_x": None, "serve_y": None, "split": True}
    if fl:
        t0, _, x0, y0, _ = fl[0]
        second.update(start=round(min(at, t0), 2), serve_x=x0, serve_y=y0)
        known = sorted((abs(r["serve_y"] - y0), r["serve_side"]) for r in result["rallies"]
                       if r.get("sure") and r.get("serve_y") is not None and r["id"] != rally["id"])[:5]
        if known:
            near = sum(1 for _, side in known if side == "near")
            second["serve_side"] = "near" if near * 2 > len(known) else "far"
    rally["end"] = round(max(rally["start"] + 0.5, max((f[1] for f in before), default=at - 0.5)), 2)
    rally["flights"] = max(1, len(before)) if before else rally.get("flights", 1)
    rally["sure"] = False
    return second


def thumb_at(video_path: str | Path, rally: dict, out_dir: Path) -> None:
    """새로 생긴 랠리의 사진(rally_N.jpg)."""
    cap = cv2.VideoCapture(str(video_path))
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, rally["start"] + 0.3) * 1000)
    ok, frame = cap.read()
    cap.release()
    if not ok:
        return
    h, w = frame.shape[:2]
    sc = 320 / max(h, w)
    frame = cv2.resize(frame, (int(w * sc), int(h * sc)), interpolation=cv2.INTER_AREA)
    if rally.get("serve_x") is not None:
        cv2.circle(frame, (int(rally["serve_x"] * frame.shape[1]), int(rally["serve_y"] * frame.shape[0])), 9, (0, 0, 255), 2)
    out_dir.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_dir / f"rally_{rally['id']}.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 80])


def frame_at(video_path: str | Path, t: float, out: Path, side: int = 720) -> bool:
    """원본의 t초 장면을 긴 변 side 픽셀 사진으로(리시브 확인 화면). 읽으면 True."""
    cap = cv2.VideoCapture(str(video_path))
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000)
    ok, frame = cap.read()
    cap.release()
    if not ok:
        return False
    h, w = frame.shape[:2]
    sc = min(1.0, side / max(h, w))
    if sc < 1:
        frame = cv2.resize(frame, (int(w * sc), int(h * sc)), interpolation=cv2.INTER_AREA)
    out.parent.mkdir(parents=True, exist_ok=True)
    return bool(cv2.imwrite(str(out), frame, [cv2.IMWRITE_JPEG_QUALITY, 82]))


def clip_between(video_path: str | Path, a: float, b: float, out: Path, height: int = 720) -> bool:
    """영상의 a~b초를 작은 mp4로(리시브 장면 반복 보기). 폰이 긴 영상을 앞뒤로 옮기며 받다가 멈추지 않게,
    한 장면을 통째로 한 번에 받게 한다. 소리는 뺀다. 만들면 True."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".tmp.mp4")
    cmd = ["ffmpeg", "-y", "-v", "error", "-nostdin", "-ss", f"{max(0.0, a):.2f}", "-i", str(Path(video_path).resolve()),
           "-t", f"{max(0.1, b - a):.2f}", "-an", "-vf", f"scale=-2:'min({height},ih)'",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-g", "15", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", "-f", "mp4", str(tmp)]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=120)
    except (subprocess.SubprocessError, OSError):
        log.exception("clip failed: %s %.2f-%.2f", video_path, a, b)
        tmp.unlink(missing_ok=True)
        return False
    if not tmp.exists() or tmp.stat().st_size == 0:
        tmp.unlink(missing_ok=True)
        return False
    tmp.replace(out)
    return True


def save_thumbs(video_path: str | Path, rallies: list[dict], out_dir: Path) -> None:
    """랠리마다 서브 순간 작은 사진(rally_N.jpg). 랠리 목록에서 고칠 때 보는 용도."""
    cap = cv2.VideoCapture(str(video_path))
    for r in rallies:
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, r["serve"]["t0"] + 0.3) * 1000)
        ok, frame = cap.read()
        if not ok:
            continue
        h, w = frame.shape[:2]
        sc = 320 / max(h, w)
        frame = cv2.resize(frame, (int(w * sc), int(h * sc)), interpolation=cv2.INTER_AREA)
        x, y = int(r["serve"]["x0"] * frame.shape[1]), int(r["serve"]["y0"] * frame.shape[0])
        cv2.circle(frame, (x, y), 9, (0, 0, 255), 2)
        cv2.imwrite(str(out_dir / f"rally_{r['id']}.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    cap.release()


def segments(rallies: list[dict], scored: list[dict], duration: float) -> list[dict]:
    """모음 영상에 넣을 구간(서브 준비 ~ 랠리 끝 조금 뒤). 겹치면 합친다. 각 구간에 들어 있는 랠리 id 목록."""
    keep = {s["id"] for s in scored if not s["after_end"]}
    segs: list[dict] = []
    for r in rallies:
        if r["id"] not in keep:
            continue
        a, b = max(0.0, r["start"] - PRE_ROLL), min(duration or 1e9, r["end"] + POST_ROLL)
        if segs and a <= segs[-1]["b"]:
            segs[-1]["b"] = max(segs[-1]["b"], b)
            segs[-1]["ids"].append(r["id"])
        else:
            segs.append({"a": round(a, 2), "b": round(b, 2), "ids": [r["id"]]})
    return segs


def _ass_time(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _ass_text(s: str) -> str:
    return s.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def make_ass(rallies: list[dict], scored: list[dict], segs: list[dict], names: dict, size: tuple[int, int],
             set_no: int | None = None) -> str:
    """점수판 자막(ASS). 랠리 중에는 랠리 전 점수, 끝나면 1.5초 동안 바뀐 점수(득점 팀 노란색)."""
    w, h = size
    fs = max(18, int(h * 0.045))
    by_id = {r["id"]: r for r in rallies}
    info = {s["id"]: s for s in scored}
    us, them = _ass_text(names.get("us") or "우리팀"), _ass_text(names.get("them") or "상대팀")

    def to_out(t):                     # 원본 시각 → 모음 영상 시각
        acc = 0.0
        for s in segs:
            if t <= s["b"]:
                return acc + max(0.0, t - s["a"])
            acc += s["b"] - s["a"]
        return acc

    def board(a, b, serve, hi=None):
        dot = "{\\c&H00D7FF&}●{\\c&HFFFFFF&} "
        y = "{\\c&H00E5FF&}"
        w_ = "{\\c&HFFFFFF&}"
        left = (dot if serve == "us" else "") + us + " " + (y if hi == "us" else "") + str(a) + w_
        right = (y if hi == "them" else "") + str(b) + w_ + " " + them + (" " + dot.strip() if serve == "them" else "")
        return f"{left}  :  {right}"

    multi = len({s.get("set", 1) for s in scored}) > 1     # 여러 세트 영상: 랠리마다 그 세트 번호
    lines = []
    for s in segs:
        for k, rid in enumerate(s["ids"]):
            r, sc = by_id[rid], info[rid]
            t_start = s["a"] if k == 0 else by_id[s["ids"][k - 1]]["end"] + 0.01
            t_end = r["end"]
            t_post = min(r["end"] + POST_ROLL, by_id[s["ids"][k + 1]]["start"] - 0.5) if k + 1 < len(s["ids"]) else s["b"]
            no = sc.get("set") if multi else set_no
            label = f"{no}세트 · " if no else ""
            lines.append((to_out(t_start), to_out(t_end), board(*sc["before"], sc["server"]),
                          f"{label}랠리 {rid + 1}"))
            if t_post > t_end:
                lines.append((to_out(t_end), to_out(t_post), board(*sc["after"], sc["server"], sc["winner"]),
                              f"{label}랠리 {rid + 1}"))
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Board,NanumGothic,{fs},&H00FFFFFF,&H00FFFFFF,&H80301A12,&H80301A12,1,0,0,0,100,100,0,0,3,{max(4, fs // 4)},0,7,{int(w * 0.02)},10,{int(h * 0.03)},1
Style: Tag,NanumGothic,{int(fs * 0.7)},&H00FFFFFF,&H00FFFFFF,&H80301A12,&H80301A12,1,0,0,0,100,100,0,0,3,{max(3, fs // 5)},0,9,10,{int(w * 0.02)},{int(h * 0.03)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    body = "".join(f"Dialogue: 0,{_ass_time(a)},{_ass_time(b)},Board,,0,0,0,,{text}\n"
                   f"Dialogue: 0,{_ass_time(a)},{_ass_time(b)},Tag,,0,0,0,,{tag}\n"
                   for a, b, text, tag in lines if b > a)
    return head + body


def _has_audio(path: Path) -> bool:
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                            "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=60)
        return bool(r.stdout.strip())
    except Exception:
        return False


def _probe_duration(src: str, headers: str | None = None) -> float:
    cmd = ["ffprobe", "-v", "error"] + (["-headers", headers] if headers else []) + [
        "-show_entries", "format=duration", "-of", "csv=p=0", src]
    try:
        return float(subprocess.run(cmd, capture_output=True, text=True, timeout=120).stdout.strip() or 0)
    except (ValueError, subprocess.SubprocessError, OSError):
        return 0.0


def shrink_source(src: str, out_path: str | Path, headers: str | None = None, on_progress=None,
                  start: float | None = None, end: float | None = None) -> None:
    """큰 원본(4K·60fps, 휴대폰에서 줄이지 못한 영상)을 1280px·최대 30fps로 줄인다.

    src는 파일 경로나 주소(Cloud Storage), headers는 주소를 읽을 때 쓰는 인증 헤더.
    start·end(초)를 주면 그 구간만 남긴다(경기 전 몸풀기 등을 뺄 때)."""
    out_path = Path(out_path)
    total = _probe_duration(src, headers)
    cut = []
    if start is not None and end is not None and end > start:
        cut = ["-ss", f"{start:.2f}", "-t", f"{end - start:.2f}"]
        total = min(total, end - start) if total > 0 else end - start
    net = (["-headers", headers, "-rw_timeout", "60000000", "-reconnect", "1", "-reconnect_streamed", "1",
            "-reconnect_delay_max", "30"] if headers else [])
    tmp = out_path.with_suffix(".part.mp4")
    cmd = (["ffmpeg", "-y", "-v", "error", "-nostdin", "-progress", "pipe:1"] + net +
           cut + ["-i", src, "-map", "0:v:0", "-map", "0:a:0?",
            "-vf", "scale=1280:1280:force_original_aspect_ratio=decrease:force_divisible_by=2", "-fpsmax", "30",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "25", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", "-f", "mp4", str(tmp)])
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for line in proc.stdout:
        if line.startswith("out_time_us=") and on_progress and total > 0:
            try:
                on_progress(min(int(line.split("=")[1]) / 1e6 / total, 1.0))
            except ValueError:
                pass
    err = proc.stderr.read()
    if proc.wait() != 0 or not tmp.exists() or tmp.stat().st_size < 1000:
        log.error("ffmpeg shrink failed: %s", err[-2000:])
        tmp.unlink(missing_ok=True)
        raise ValueError("올린 영상을 읽지 못했습니다. mp4/mov 영상인지 확인해 주세요.")
    tmp.replace(out_path)


def render_highlight(video_path: str | Path, rallies: list[dict], scored: list[dict], names: dict,
                     out_path: str | Path, duration: float, set_no: int | None = None, on_progress=None) -> dict | None:
    """랠리만 이어 붙이고 점수판을 그린 모음 영상(mp4). ffmpeg가 없으면 None."""
    if not shutil.which("ffmpeg"):
        log.warning("ffmpeg not installed: no highlight video")
        return None
    video_path, out_path = Path(video_path), Path(out_path)
    segs = segments(rallies, scored, duration)
    if not segs:
        return None
    cap = cv2.VideoCapture(str(video_path))
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    scale = min(1.0, 1280 / max(w, h, 1))
    ow, oh = int(w * scale) // 2 * 2, int(h * scale) // 2 * 2
    ass = out_path.with_suffix(".ass")
    ass.write_text(make_ass(rallies, scored, segs, names, (ow, oh), set_no), encoding="utf-8")
    sel = "+".join(f"between(t,{s['a']:.2f},{s['b']:.2f})" for s in segs)
    total = sum(s["b"] - s["a"] for s in segs)
    fonts = next((d for d in ("/usr/share/fonts/truetype/nanum", "/usr/share/fonts") if Path(d).exists()), None)
    vf = (f"select='{sel}',setpts=N/FRAME_RATE/TB,scale={ow}:{oh},"
          f"subtitles={ass.name}" + (f":fontsdir={fonts}" if fonts else ""))
    tmp = out_path.with_suffix(".part.mp4")
    cmd = ["ffmpeg", "-y", "-v", "error", "-nostdin", "-progress", "pipe:1", "-i", str(video_path.resolve()),
           "-vf", vf]
    if _has_audio(video_path):
        cmd += ["-af", f"aselect='{sel}',asetpts=N/SR/TB", "-c:a", "aac", "-b:a", "128k"]
    else:
        cmd += ["-an"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", "-f", "mp4", str(tmp.resolve())]
    proc = subprocess.Popen(cmd, cwd=out_path.parent, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for line in proc.stdout:
        if line.startswith("out_time_us=") and on_progress and total > 0:
            try:
                on_progress(min(int(line.split("=")[1]) / 1e6 / total, 1.0))
            except ValueError:
                pass
    err = proc.stderr.read()
    if proc.wait() != 0:
        log.error("ffmpeg failed: %s", err[-2000:])
        tmp.unlink(missing_ok=True)
        raise RuntimeError("모음 영상을 만들지 못했습니다.")
    tmp.replace(out_path)
    ass.unlink(missing_ok=True)
    at, parts = 0.0, []                  # 모음 영상 속 위치: 랠리를 눌러 그 장면만 볼 때 쓴다
    for sg in segs:
        parts.append({**sg, "at": round(at, 2)})
        at += sg["b"] - sg["a"]
    # v: 만들 때마다 바뀌는 값. 영상 주소에 붙여 브라우저가 옛 영상 조각을 섞어 쓰지 않게 한다
    return {"file": out_path.name, "duration": round(total, 1), "segments": len(segs), "parts": parts,
            "v": int(time.time())}


# ---------------------------------------------------------------- 전체

BETWEEN_TOUCH = 1.0      # 앞 랠리 끝과 이만큼(초) 안에 붙어 시작하면 '득점 뒤 공 주고받기'일 수 있다
BETWEEN_MAX_SEC = 10.0
PRESERVE_SEC = 3.0       # 서브 호루라기 직후 이보다 짧은 비행(3번 이하)은 서버에게 공 건네기
QUIET_KEEP_FLIGHTS = 10   # 서브 호루라기를 못 들었어도 공이 이만큼 넘게 오가고
QUIET_KEEP_SEC = 8.0      # 이만큼 넘게 이어지고
QUIET_KEEP_GAP = 25.0     # 앞 랠리가 끝나고 이만큼 안에 시작했으면 랠리로 남긴다(작전 타임·교체 중 공 놀이는 더 오래 쉰 뒤)
QUIET_KEEP_MAX_SEC = 32.0  # 호루라기 없이 이보다 오래 공이 오가면 랠리가 아니라 쉬는 동안 공 놀이(공기압 다시 재기 등)


HUDDLE_SPREAD = 1.6      # 가까운 코트 선수들이 이만큼(m, 무게중심까지 거리 중앙값) 안으로 모이면 세레모니·하이파이브
HUDDLE_MIN = 2           # 1초 간격 표본으로 이만큼 이어져야 모인 것으로 본다
HUDDLE_FPS = 1.0
HUDDLE_TAIL = 8.0         # 세레모니 뒤로 랠리가 이만큼(초) 안에서 끝나면 세레모니 시작을 랠리 끝으로 본다
HUDDLE_GLUE = 2.0         # 앞 랠리 끝과 이만큼(초) 안에 붙어 시작하고
HUDDLE_SOON = 5.0         # 시작 뒤 이만큼(초) 안에 세레모니가 오면 득점 뒤 장면


def huddle_spread(pts) -> float | None:
    """한 장면의 가까운 코트 선수 발 위치(코트 비율 x, y) → 흩어진 정도(m). 셋보다 적으면 None."""
    P = np.array([[x * 9, y * 18] for x, y in pts if -0.1 <= x <= 1.1 and -0.1 <= y <= 0.42], dtype=float).reshape(-1, 2)
    if len(P) < 3:
        return None
    return float(np.median(np.linalg.norm(P - np.median(P, axis=0), axis=1)))


def huddle_dips(samples: list) -> list[tuple[float, float]]:
    """[(시각, 발 위치들)] → 선수들이 한데 모였던 구간 [(시작, 끝)]."""
    out, run = [], []
    for t, pts in samples:
        s = huddle_spread(pts)
        if s is not None and s < HUDDLE_SPREAD:
            run.append(float(t))
            continue
        if len(run) >= HUDDLE_MIN:
            out.append((run[0], run[-1]))
        run = []
    if len(run) >= HUDDLE_MIN:
        out.append((run[0], run[-1]))
    return out


def huddle_scan(video_path: str | Path, court, on_progress=None) -> list:
    """1초에 한 장씩 가까운 코트만 잘라 사람을 찾아 발 위치(코트 비율)를 모은다: [(시각, [[x, y], ...])]."""
    import subprocess

    from .wide import _detect, _detector, _nms, _tiles

    H = court_map(court)
    if H is None:
        return []
    cap = cv2.VideoCapture(str(video_path))
    w0, h0 = cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    total = cap.get(cv2.CAP_PROP_FRAME_COUNT) / max(cap.get(cv2.CAP_PROP_FPS) or 30, 1)
    cap.release()
    if not w0 or not h0:
        return []
    sc = min(1.0, 1280 / max(w0, h0))
    W, Hh = int(w0 * sc) // 2 * 2, int(h0 * sc) // 2 * 2
    q = cv2.perspectiveTransform(np.float32([[[-0.15, -0.12]], [[1.15, -0.12]], [[1.15, 0.5]], [[-0.15, 0.5]]]),
                                 np.linalg.inv(H))[:, 0]
    x0, x1 = max(0, int(q[:, 0].min() * W)), min(W, int(q[:, 0].max() * W))
    y0 = max(0, int(q[:, 1].min() * Hh) - int(0.11 * Hh))
    cw, ch = x1 - x0, Hh - y0
    if cw < 32 or ch < 32:
        return []
    side = min(cw, ch, int(Hh * 0.5))
    tiles = _tiles(cw, ch, side)
    det = _detector(0.3)
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(video_path), "-an", "-vf",
                          f"fps={HUDDLE_FPS},scale={W}:{Hh}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    out, i, n = [], 0, W * Hh * 3
    try:
        while True:
            buf = p.stdout.read(n)
            if len(buf) < n:
                break
            img = np.frombuffer(buf, np.uint8).reshape(Hh, W, 3)[y0:, x0:x1]
            bx = []
            for tx, ty in tiles:
                bx += _detect(det, img[ty:ty + side, tx:tx + side], x0 + tx, y0 + ty)
            bx = _nms([b for b in bx if b[3] > 0.04 * Hh and b[3] > b[2] * 0.8])
            pts = np.float32([[[(x + bw / 2) / W, (y + bh) / Hh]] for x, y, bw, bh, _ in bx]).reshape(-1, 1, 2)
            cp = cv2.perspectiveTransform(pts, H)[:, 0] if len(pts) else []
            out.append((round(i / HUDDLE_FPS, 2), [[round(float(a), 3), round(float(b), 3)] for a, b in cp]))
            i += 1
            if on_progress and total and i % 30 == 0:
                on_progress(min(i / HUDDLE_FPS / total, 1.0))
    finally:
        p.stdout.close()
        p.wait()
    return out


def apply_huddles(rallies: list[dict], dips: list[tuple[float, float]], overrides: dict) -> None:
    """세레모니(선수들이 모임)는 랠리가 끝났다는 뜻: 랠리 안에 있으면 끝을 당기고,
    세레모니 중에 시작한 '랠리'는 축하하며 공을 주고받은 장면이라 랠리 아님.
    앞 랠리에 바로 붙어 시작하고 곧바로 세레모니가 오는 '랠리'도 득점 뒤 장면(길게 분 끝 호루라기를 서브 허락으로
    들어 랠리가 나뉜 것): 모음 영상에 득점 장면이 한 번 더 나오던 것."""
    prev_end = None
    for r in rallies:
        before, prev_end = prev_end, r["end"]
        if r.get("quiet"):
            continue
        for a, b in dips:
            glued = before is not None and r["start"] - before <= HUDDLE_GLUE
            if a - 0.5 <= r["start"] <= b + 0.5 or (glued and r["start"] <= a <= r["start"] + HUDDLE_SOON):
                r["quiet"] = r["between"] = r["huddle_skip"] = True
                overrides[str(r["id"])] = "skip"
                break
            # 끝 바로 앞의 세레모니만(뒤에 오래 이어지면 다음 랠리가 붙은 것일 수 있어 건드리지 않는다)
            if r["start"] + 3 < a < r["end"] and r["end"] - b <= HUDDLE_TAIL:
                r["end"] = round(a, 2)
                r["huddle"] = True
                break


def mark_quiet(rallies: list[dict], whistles: list[dict]) -> dict:
    """서브 호루라기 없이 시작한 랠리를 '랠리 아님'으로 둔다(우리 주심 호루라기를 믿을 만큼 들었을 때만).

    랠리는 늘 주심의 서브 허락 호루라기로 시작한다. 그것 없이 공이 오가는 건 랠리 사이 공 주고받기,
    또는 심판 합의판정 동안(심판들이 주심에게 모였다 돌아가고, 신호는 호루라기 없이 하거나 짧게 분다)이다.
    지우지는 않아서, 진짜 랠리면 사용자가 '랠리 아님'을 한 번 더 눌러 되살릴 수 있다."""
    if sum(1 for w in whistles if w["kind"] == "serve") < 3:
        return {}
    serves = [w["t"] for w in whistles if w["kind"] == "serve"]
    out = {}
    prev_end = None
    for k, r in enumerate(rallies):
        prev = rallies[k - 1] if k else None
        nxt = rallies[k + 1] if k + 1 < len(rallies) else None
        if prev and nxt and r["start"] - prev["end"] <= BETWEEN_TOUCH and not prev["heard"]["end"] \
                and not r["heard"]["end"] \
                and r["end"] - r["start"] <= BETWEEN_MAX_SEC and nxt["start"] - r["end"] > 1.5 \
                and any(r["end"] - 0.5 <= w <= nxt["start"] for w in serves):
            # 앞 랠리에 바로 붙어 시작했고, 끝나자마자 서브 호루라기가 또 울렸다: 길게 분 '랠리 끝' 호루라기를
            # 서브 허락으로 잘못 들어 생긴 조각(득점 뒤 공 주고받기). 진짜 서브는 그다음 호루라기 뒤.
            # 그 조각 안에서 랠리 끝 호루라기가 또 울렸으면 짧게 끝난 진짜 랠리(서브 득점·범실)라 두지 않는다
            r["quiet"] = r["between"] = True
            out[str(r["id"])] = "skip"
        elif not r["heard"]["serve"]:
            gap = r["start"] - prev_end if prev_end is not None else 1e9
            if r["flights"] >= QUIET_KEEP_FLIGHTS and QUIET_KEEP_SEC <= r["end"] - r["start"] <= QUIET_KEEP_MAX_SEC \
                    and gap <= QUIET_KEEP_GAP:
                # 길고 공이 여러 번 오간 랠리가 앞 랠리 바로 뒤에 이어졌다: 호루라기를 못 들었을 뿐인 진짜 랠리로 본다
                r["no_whistle"] = True
            else:
                r["quiet"] = True
                out[str(r["id"])] = "skip"
        if not r.get("quiet") and r["heard"]["serve"]:   # '앞 랠리 바로 뒤'는 서브 호루라기를 들은 랠리 기준
            prev_end = r["end"]                # (경기 전·쉬는 동안 공 놀이끼리 이어 붙지 않게)
    return out


SECOND_WHISTLE_GAP = 1.0   # 두 번째 영상 호루라기가 경기 영상 호루라기와 이만큼 안이면 같은 것


def merge_spans(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """겹치거나 1초 안으로 붙은 구간을 합친다."""
    out: list[list[float]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + 1.0:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(round(a, 2), round(b, 2)) for a, b in out]


def merge_whistles(main: list[dict], extra: list[dict], shift: float) -> int:
    """두 번째 영상에서 들린 호루라기(경기 영상 시각 = 그 시각 + shift) 중 경기 영상이 놓친 것을 넣는다.
    두 폰이 코트 양쪽 끝에 있으면 주심 호루라기는 한쪽에서 묻혀도 다른 쪽에서 들린다. 넣은 수."""
    added = 0
    for w in extra:
        t = w["t"] + shift
        if t < 0 or any(abs(m["t"] - t) <= SECOND_WHISTLE_GAP for m in main):
            continue
        main.append({**w, "t": round(t, 2), "second": True})
        added += 1
    main.sort(key=lambda w: w["t"])
    return added


def sync_second(video_path, second_path, whistles: list[dict]) -> tuple[dict, dict | None]:
    """두 번째 영상과 소리로 시간 맞추기 + 그 영상 호루라기 합치기(whistles를 고친다).
    반환: (결과 화면용 정보, {"lag", "conf"} 또는 맞추지 못했으면 None). 두 번째 시각 = 경기 시각 - lag."""
    from .audio import audio_offset, find_whistles, read_audio

    info: dict = {"used": False}
    try:
        b = read_audio(second_path)
        sync = audio_offset(read_audio(video_path), b)
    except Exception:
        log.exception("second video sync failed")
        info["error"] = "두 번째 영상을 읽지 못했어요."
        return info, None
    if not sync or sync[1] < SYNC_MIN:
        info["error"] = "두 영상의 소리로 시간을 맞추지 못했어요. 두 폰 다 소리를 켜고 같은 경기를 찍어 주세요."
        return info, None
    lag, conf = sync
    try:
        extra = find_whistles(b)
    except Exception:
        log.exception("second video whistles failed")
        extra = []
    info.update(used=True, lag=round(lag, 2), conf=round(conf, 3), whistles_added=merge_whistles(whistles, extra, lag))
    return info, {"lag": lag, "conf": conf}


def analyze_match(video_path: str | Path, out_dir: str | Path, settings: dict, on_progress=None,
                  board_video: str | Path | None = None, scan_cache: str | Path | None = None) -> dict:
    """세트 영상 분석 전체. settings: us·them(팀 이름), our_side(near/far), set_no.
    board_video: 두 번째 영상(반대편에서 찍은 경기 영상 또는 점수판만 찍은 영상). 소리로 시간을 맞춘 뒤
    settings["court2"](그 영상의 코트 모서리)가 있으면 그 영상 쪽 코트는 그 영상으로 보고(서브 쪽·세레모니),
    호루라기도 두 영상 것을 합친다. settings["board_second"]면 settings["board"] 칸은 그 영상 기준."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    def progress(stage, frac):
        if on_progress:
            on_progress(stage, frac)

    cached = None
    if scan_cache is not None and Path(scan_cache).exists():   # 샘플 점검: 오래 걸리는 공·호루라기 찾기는 한 번만
        cached = json.loads(Path(scan_cache).read_text("utf-8"))
    if cached:
        scan, whistles = cached["scan"], cached["whistles"]
    else:
        progress("공 따라가며 랠리 찾는 중", 0.02)
        scan = scan_flights(video_path, lambda r: progress("공 따라가며 랠리 찾는 중", 0.02 + 0.68 * r))
        progress("주심 호루라기 찾는 중", 0.7)
        from .audio import whistles_in

        whistles = whistles_in(video_path)
        if scan_cache is not None:
            Path(scan_cache).parent.mkdir(parents=True, exist_ok=True)
            Path(scan_cache).write_text(json.dumps({"scan": scan, "whistles": whistles}), "utf-8")
    second = second_info = None
    if board_video:
        progress("두 번째 영상과 시간 맞추는 중", 0.705)
        second_info, second = sync_second(video_path, board_video, whistles)
    court2 = settings.get("court2") if second else None
    whistles = fix_serve_whistles(whistles)
    rallies = find_rallies(scan["flights"], whistles=whistles)
    if not rallies:
        raise ValueError("랠리를 찾지 못했습니다. 코트 전체가 보이게 고정해서 찍은 영상인지 확인해 주세요.")
    serve_sides(rallies)
    court = settings.get("court")
    if court or court2:
        progress("코트 위치로 서브 쪽 확인 중", 0.71)
        views = formation_sides(video_path, rallies, court, whistles,
                                lambda r: progress("코트 위치로 서브 쪽 확인 중", 0.71 + 0.01 * r),
                                second=(board_video, court2, second["lag"]) if court2 else None)
        if court2:
            second_info["formation"] = sum(1 for r in rallies if r.get("receive_far") is not None)
            second_info["views"] = views
    if not any(r.get("formation") for r in rallies):
        # 코트 모서리가 없으면(카메라가 낮아 코트 선이 안 보이는 등) 서브 직전 화면 속 선수 크기로 대형을 본다
        progress("선수 대형으로 서브 쪽 확인 중", 0.71)
        try:
            crowd_sides(rallies, crowd_counts(video_path, rallies, whistles))
        except Exception:
            log.exception("crowd sides failed")
    progress("서브 직전 선수 배치 저장 중", 0.715)
    try:
        people_boxes(video_path, rallies)
    except Exception:
        log.exception("people boxes failed")
    referee = None
    if whistles:
        progress("주심 팔 신호로 서브 팀 확인 중", 0.72)
        from .referee import check_serves

        # 노게임 신호(표시만)는 오래 걸려서 점수를 먼저 보여 준 뒤 따로 찾는다(find_no_games)
        referee = check_serves(video_path, rallies, whistles,
                               lambda r: progress("주심 팔 신호로 서브 팀 확인 중", 0.72 + 0.04 * r), no_games=False)
    progress("카메라 고정 여부 확인 중", 0.755)
    from .camera import camera_check

    try:
        camera = camera_check(video_path)
    except Exception:
        log.exception("camera check failed")
        camera = None
    if camera and camera["moving"]:
        for r in rallies:                      # 카메라가 움직이면 서브 공 위치로 정한 서브 쪽은 믿기 어렵다
            if not r.get("formation") and not r.get("ref"):
                r["sure"] = False
    huddles = []
    views = ([(video_path, court, 0.0)] if court else []) + ([(board_video, court2, second["lag"])] if court2 else [])
    for k, (path, corners, shift) in enumerate(views):
        progress("선수들 세레모니로 랠리 끝 확인 중", 0.756 + 0.004 * k / len(views))
        try:                                   # 두 번째 영상은 반대편 코트(그 영상의 가까운 코트) 세레모니
            found = huddle_dips(huddle_scan(path, corners, lambda r: progress(
                "선수들 세레모니로 랠리 끝 확인 중", 0.756 + 0.004 * (k + r) / len(views))))
            huddles += [(a + shift, b + shift) for a, b in found]
            if k and second_info is not None:
                second_info["huddles"] = len(found)
        except Exception:
            log.exception("huddle scan failed")
    huddles = merge_spans(huddles)
    progress("랠리 장면 저장 중", 0.76)
    save_thumbs(video_path, rallies, out_dir)
    quiet = mark_quiet(rallies, whistles)
    apply_huddles(rallies, huddles, quiet)
    for r in rallies:                          # 코트가 비어 있던 '랠리': 작전 타임·세트 사이 공 놀이
        # 서브·끝 호루라기를 다 듣고 공이 여러 번 오갔으면 진짜 랠리(교체 직후라 서브 무렵 코트가 비어 보였을 뿐)
        real = r["heard"]["serve"] and r["heard"]["end"] and r["flights"] >= 8
        if court_empty(r) and not real:
            r["quiet"] = True
            quiet[str(r["id"])] = "skip"
    empty = []
    if court:
        progress("코트 교대(세트 사이) 찾는 중", 0.765)
        try:
            empty = court_breaks(video_path, rallies, court, quiet,
                                 lambda r: progress("코트 교대(세트 사이) 찾는 중", 0.765 + 0.004 * r))
        except Exception:
            log.exception("court break scan failed")
    empty = empty + kit_swaps(rallies, quiet)    # 카메라 쪽 팀 유니폼이 바뀐 곳(코트 교대)
    board = board_info = None
    if settings.get("board") and board_video and settings.get("board_second", True):
        progress("점수판 영상 읽는 중", 0.77)
        try:
            board_info = apply_board_video(video_path, board_video, rallies, settings["board"], settings.get("board_sides"),
                                           whistles, settings, quiet, lambda r: progress("점수판 영상 읽는 중", 0.77 + 0.01 * r),
                                           sync=(second["lag"], second["conf"]) if second else None)
        except Exception:
            log.exception("board video failed")
            board_info = {"used": False, "error": "점수판 영상을 읽다가 문제가 생겼어요."}
    elif settings.get("board"):
        progress("점수판 읽는 중", 0.77)
        try:
            board = apply_board(video_path, rallies, settings["board"], whistles, settings, quiet, settings.get("board_sides"))
        except Exception:
            log.exception("board failed")
    result = {
        "kind": "match",
        "settings": {"us": settings.get("us") or "우리팀", "them": settings.get("them") or "상대팀",
                     "our_side": settings.get("our_side") or "near", "set_no": settings.get("set_no"),
                     "sets_total": settings.get("sets_total")} | ({"court": court} if court else {})
                    | ({"second_serve": True} if settings.get("second_serve") else {})
                    | ({"board": settings["board"], "board_sides": settings.get("board_sides")} if settings.get("board") else {})
                    | ({"court2": court2} if court2 else {}),
        "board": board,
        "board_video": board_info,
        "second": second_info,
        "camera": camera,
        "duration": scan["duration"],
        "size": scan["size"],
        "whistles": whistles,
        "huddles": [[a, b] for a, b in huddles],
        "empty": empty,
        "referee": referee,
        "rallies": [{k: r[k] for k in ("id", "start", "end", "serve_side", "sure", "flights", "heard")} |
                    {"serve_x": r["serve"]["x0"], "serve_y": r["serve"]["y0"]} | ({"ref": r["ref"]} if "ref" in r else {})
                    | ({"quiet": True} if r.get("quiet") else {})
                    | ({"no_whistle": True} if r.get("no_whistle") else {})
                    | ({"between": True} if r.get("between") else {})
                    | {k: True for k in ("huddle", "huddle_skip") if r.get(k)}
                    | {k: r[k] for k in ("won", "won_cell", "board_t", "board_none", "board_revived", "board_set") if k in r}
                    | ({"receive": r["receive"], "on_court": r.get("on_court")} if r.get("receive") is not None else {})
                    | {k: r[k] for k in ("receive_far", "on_court_far") if r.get(k) is not None}
                    | {k: r[k] for k in ("board", "by_board", "board_disagree") if k in r}
                    | ({"no_game": r["no_game"]} if r.get("no_game") is not None else {})
                    | ({"people": r["people"]} if r.get("people") else {})
                    for r in rallies],
        "overrides": quiet,
        "target": set_target(settings),
        # 공 비행 전체(시작, 끝, x, y, 크기): 붙은 랠리를 나눌 때 뒤 랠리의 서브를 다시 찾는 데 쓴다
        "flights_all": [[round(f["t0"], 2), round(f["t1"], 2), round(f["x0"], 4), round(f["y0"], 4),
                         round(f["area0"], 6)] for f in scan["flights"]],
    }
    drop_unheard(result)                       # 호루라기가 잘 들리는 영상이면 서브 호루라기 없는 장면은 뺀다
    drop_pre_match(result)                     # 경기 시작 전 몸풀기·정렬 때 공이 오간 장면은 뺀다
    drop_timeout_calls(result)                 # 랠리 끝 바로 뒤 작전 타임 신호를 서브로 잘못 든 장면은 뺀다
    try:
        trim_set_ends(result)                  # 코트 교대 전에 세트가 끝나 버리면 가장 가짜 같은 랠리부터 뺀다
    except Exception:
        log.exception("set end trim failed")
    add_whistle_rallies(result, rallies, whistles, video_path, out_dir)
    drop_pre_match(result)                     # 호루라기로 되살린 랠리 중에도 경기 시작 전 것이 있으면 뺀다
    drop_timeout_calls(result)
    try:
        n_sets = guess_sets(result)            # 세트 수를 모르면 점수가 가장 말이 되는 세트 수를 짐작한다
        if n_sets:
            result["settings"]["sets_total"] = result["sets_guessed"] = n_sets
    except Exception:
        log.exception("set count guess failed")
    try:
        result["layout"] = layout_groups(result)   # 세트마다 한 장면 물어 서브 쪽 정하기(코트 모서리 없을 때)
    except Exception:
        log.exception("layout groups failed")
    (out_dir / "match.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def rerender(video_path: str | Path, out_dir: str | Path, result: dict, on_progress=None) -> dict:
    """설정·수정(overrides)대로 점수를 다시 세고 모음 영상을 만든다. result에 score·highlight를 채워 돌려준다."""
    out_dir = Path(out_dir)
    st = result["settings"]
    scored = score_match(result)["score"]
    result["highlight"] = None
    try:
        result["highlight"] = render_highlight(video_path, result["rallies"], scored, st, out_dir / "highlight.mp4",
                                               result.get("duration") or 0, st.get("set_no"), on_progress)
    except Exception:
        log.exception("highlight render failed")
        result["highlight_error"] = "모음 영상을 만들지 못했어요. 점수 기록은 그대로 볼 수 있어요."
    (out_dir / "match.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result
