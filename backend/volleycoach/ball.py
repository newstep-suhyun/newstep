"""경기 영상에서 공을 따라가 '누가 언제 공을 쳤는지' 찾는다.

공은 작고 빨라 사람 인식 모델로는 잘 안 잡힌다. 대신
1) 앞뒤 프레임과 달라진(움직이는) 작은 덩어리 중 배구공 색(노랑·파랑)이 섞인 것을 후보로 모으고,
2) 공은 포물선으로 날아가므로, 짧은 구간마다 포물선에 맞는 후보들을 RANSAC으로 골라 '비행 구간'을 만든다.
3) 비행 구간이 시작되거나 끝나는 곳 = 누군가 공을 친 순간(터치). 그 순간 공 가까이 있는 선수가 친 사람이다.
"""

from __future__ import annotations

import cv2
import numpy as np

YELLOW = ((19, 38), 130, 90)        # 색상 범위, 최소 채도, 최소 밝기
BLUE = ((100, 130), 100)


def _color(hsv_pixels: np.ndarray) -> float:
    h, s, v = hsv_pixels[:, 0], hsv_pixels[:, 1], hsv_pixels[:, 2]
    yel = np.mean((h >= YELLOW[0][0]) & (h <= YELLOW[0][1]) & (s > YELLOW[1]) & (v > YELLOW[2]))
    blu = np.mean((h >= BLUE[0][0]) & (h <= BLUE[0][1]) & (s > BLUE[1]))
    return float(yel + 0.5 * blu)


def ball_candidates(frames: list[np.ndarray], max_area: int) -> dict[int, np.ndarray]:
    """프레임별 공 후보 [[x, y, 색점수, 넓이], ...]. 화면 녹화처럼 같은 프레임이 반복되면 그 프레임은 건너뛴다."""
    def gray(i):
        return cv2.GaussianBlur(cv2.cvtColor(frames[i], cv2.COLOR_BGR2GRAY), (3, 3), 0)

    uniq, last = [], None
    for i, f in enumerate(frames):
        if f is None:
            continue
        g = gray(i)
        if last is None or float(np.mean(cv2.absdiff(g, last))) >= 0.3:
            uniq.append(i)
        last = g
    cache: dict[int, np.ndarray] = {}           # 흑백 프레임은 최근 것만 들고 있는다(메모리 절약)

    def g_(i):
        if i not in cache:
            cache[i] = gray(i)
            for k in [k for k in cache if k < i - 60]:
                del cache[k]
        return cache[i]

    out = {}
    for j in range(1, len(uniq) - 1):
        a, i, b = uniq[j - 1], uniq[j], uniq[j + 1]
        d = np.minimum(cv2.absdiff(g_(i), g_(a)), cv2.absdiff(g_(i), g_(b)))
        n, lab, st, cen = cv2.connectedComponentsWithStats((d > 18).astype(np.uint8))
        hsv = None
        cs = []
        for k in range(1, n):
            x, y, w, h, area = st[k]
            if not (6 <= area <= max_area) or max(w, h) > 4 * min(w, h):
                continue
            if hsv is None:
                hsv = cv2.cvtColor(frames[i], cv2.COLOR_BGR2HSV)
            col = _color(hsv[y:y + h, x:x + w][lab[y:y + h, x:x + w] == k])
            if col >= 0.06:
                cs.append((cen[k][0], cen[k][1], col, area))
        if cs:
            out[i] = np.array(cs, float)
    return out


def _fit(P, idx):
    T = P[idx, 0]
    t0 = T.mean()
    A = np.stack([np.ones_like(T), T - t0, (T - t0) ** 2], 1)
    cx = np.linalg.lstsq(A[:, :2], P[idx, 1], rcond=None)[0]
    cy = np.linalg.lstsq(A, P[idx, 2], rcond=None)[0]
    return t0, cx, cy


def _pred(m, t):
    t0, cx, cy = m
    d = t - t0
    return cx[0] + cx[1] * d, cy[0] + cy[1] * d + cy[2] * d * d


def torso_boxes(people_by_frame) -> dict[int, list]:
    """프레임별 사람들의 몸통(어깨~엉덩이) 상자. people_by_frame: 프레임 → [관절 좌표 (33, 2), ...]."""
    out = {}
    for f, people in people_by_frame.items():
        boxes = []
        for pts in people:
            q = np.asarray(pts)[[11, 12, 23, 24]]
            boxes.append((*q.min(0), *q.max(0)))
        out[f] = boxes
    return out


def _on_body(seg: np.ndarray, torsos: dict[int, list]) -> float:
    """비행 구간 점들 중 누군가의 몸통 위에 있는 비율. 유니폼 무늬·번호가 사람과 함께 움직이면 공처럼 보인다."""
    hit = 0
    for f, x, y in seg[:, :3]:
        hit += any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in torsos.get(int(f), ()))
    return hit / len(seg)


def ball_flights(cands: dict[int, np.ndarray], fps: float, person_h: float, seed: int = 0,
                 iters: int = 300, torsos: dict[int, list] | None = None) -> list[np.ndarray]:
    """포물선으로 이어지는 공 비행 구간들. 각 구간은 [[frame, x, y, 색, 넓이], ...] (시간순)."""
    rng = np.random.default_rng(seed)
    rows = [(f, *c) for f in sorted(cands) for c in cands[f]]
    if len(rows) < 6:
        return []
    P = np.array(rows, float)
    byf: dict[int, list[int]] = {}
    for k, p in enumerate(P):
        byf.setdefault(int(p[0]), []).append(k)
    tol = max(4.0, 0.05 * person_h)
    win = max(8, int(0.45 * fps))
    vmax = 3.0 * person_h * 30 / fps      # 한 프레임에 갈 수 있는 최대 거리(대략 스파이크 속도)

    def inliers(m, f0, f1, t=tol):
        got = []
        for f in range(f0, f1 + 1):
            ks = byf.get(f)
            if not ks:
                continue
            px, py = _pred(m, f)
            d = np.hypot(P[ks, 1] - px, P[ks, 2] - py)
            j = int(np.argmin(d))
            if d[j] < t:
                got.append(ks[j])
        return got

    segs = []
    frames = sorted(byf)
    for s in range(frames[0], frames[-1], max(2, win // 3)):
        pool = [k for f in range(s, s + win) for k in byf.get(f, [])]
        if len(pool) < 6:
            continue
        fr = sorted({int(P[k, 0]) for k in pool})
        if len(fr) < 3:
            continue
        models: dict[frozenset, float] = {}
        for _ in range(iters):
            # 서로 다른 세 프레임을 고른 뒤 각 프레임에서 (공 색일수록 자주) 후보 하나씩
            f3 = rng.choice(fr, 3, replace=False)
            tri = []
            for f in f3:
                ks = byf[int(f)]
                q = P[ks, 3] + 0.05
                tri.append(ks[int(rng.choice(len(ks), p=q / q.sum()))])
            m = _fit(P, list(tri))
            if m[2][2] < -0.05 * person_h / 150 or abs(m[1][1]) > vmax or abs(m[2][1]) > vmax:
                continue                     # 위로 가속하거나 너무 빠르면 공이 아니다
            inl = inliers(m, s, s + win - 1)
            if len(inl) >= 6:
                models[frozenset(inl)] = sum(0.3 + P[k, 3] for k in inl)
        # 가장 잘 맞는 하나만 쓰면 잡음(움직이는 팔·옷)이 이길 때 진짜 공을 놓친다: 서로 다른 상위 몇 개를 모두 검사
        picked: list[frozenset] = []
        for inl0, _ in sorted(models.items(), key=lambda kv: -kv[1]):
            if len(picked) >= 4:
                break
            if any(len(inl0 & q) > 0.5 * len(inl0) for q in picked):
                continue
            picked.append(inl0)
            inl = list(inl0)
            for _ in range(30):              # 앞뒤로 늘려 비행 구간 전체를 잡는다
                m = _fit(P, inl)
                a, b = int(P[inl, 0].min()), int(P[inl, 0].max())
                new = inliers(m, a - 4, b + 4, tol * 1.2)
                if len(new) <= len(inl):
                    break
                inl = new
            seg = P[sorted(set(inl), key=lambda k: P[k, 0])]
            step = np.hypot(np.diff(seg[:, 1]), np.diff(seg[:, 2])) / np.maximum(np.diff(seg[:, 0]), 1)
            if (np.ptp(seg[:, 1]) + np.ptp(seg[:, 2]) < 0.3 * person_h      # 거의 안 움직임
                    or np.mean(seg[:, 3]) < 0.12                              # 공 색이 아님
                    or np.median(seg[:, 4]) < 0.0025 * person_h ** 2          # 공치고 너무 작음(팔다리 끝 등)
                    or np.median(step) * fps < 1.2 * person_h                 # 너무 느림(사람과 함께 움직이는 무늬 등)
                    or (torsos and _on_body(seg, torsos) > 0.5)):             # 사람 몸통에 붙어 움직임(유니폼)
                continue
            segs.append(seg)
    return _dedupe(segs)


def _dedupe(segs: list[np.ndarray]) -> list[np.ndarray]:
    segs = sorted(segs, key=len, reverse=True)
    final = []
    for s in segs:                           # 겹치는 구간은 긴 것 하나만
        if any(len(set(s[:, 0]) & set(f[:, 0])) > 0.3 * len(s) for f in final):
            continue
        final.append(s)
    return sorted(final, key=lambda s: s[0, 0])


def ball_touches(flights: list[np.ndarray], fps: float, size: tuple[int, int]) -> list[dict]:
    """공을 친 순간 후보.
    - 비행이 시작되는 곳: 공이 떠오르며 출발했으면 누군가 친 것(내려오며 시작하면 화면 밖에서 들어온 것)
    - 비행이 끝나는 곳: 공이 내려오다 사라졌으면 누군가 쳐서 방향이 바뀐 것(강하게 맞으면 공이 흐려져 안 보임)
    화면 가장자리에서 시작·끝나면 화면 밖을 드나든 것이라 뺀다."""
    w, h = size
    m = 0.04 * max(w, h)

    def inside(x, y):
        return m < x < w - m and m < y < h - m

    out = []
    for k, s in enumerate(flights):
        n = min(4, len(s) - 1)
        vy0 = (s[n, 2] - s[0, 2]) / max(s[n, 0] - s[0, 0], 1)
        vy1 = (s[-1, 2] - s[-1 - n, 2]) / max(s[-1, 0] - s[-1 - n, 0], 1)
        if vy0 < 0 and inside(s[0, 1], s[0, 2]):
            out.append({"frame": int(s[0, 0]), "x": float(s[0, 1]), "y": float(s[0, 2]), "kind": "start"})
        nxt = flights[k + 1] if k + 1 < len(flights) else None
        if vy1 > 0 and inside(s[-1, 1], s[-1, 2]) and (nxt is None or nxt[0, 0] - s[-1, 0] > 0.15 * fps):
            out.append({"frame": int(s[-1, 0]), "x": float(s[-1, 1]), "y": float(s[-1, 2]), "kind": "end"})
    return out


def toucher(touch: dict, boxes: dict[int, list], fps: float) -> tuple[float, int] | None:
    """한 선수(boxes: 프레임 → [x,y,w,h])가 이 터치를 했을 가능성. (손 닿는 범위 대비 거리, 가장 가까운 프레임)."""
    f = touch["frame"]
    near = [g for g in boxes if abs(g - f) <= 0.3 * fps]
    if not near:
        return None
    g = min(near, key=lambda g: abs(g - f))
    x, y, w, h = boxes[g][:4]
    # 손이 닿는 범위: 몸 상자(손목까지 포함) + 조금의 여유. 인식이 손을 놓치는 경우를 생각해 위로는 조금 더
    cx = x + w / 2
    dx = max(0.0, abs(touch["x"] - cx) - (w / 2 + 0.12 * h))
    dy = max(0.0, (y - 0.25 * h) - touch["y"], touch["y"] - (y + h))
    return float(np.hypot(dx, dy) / h), g


def find_touches(frames: list[np.ndarray], fps: float, person_h: float, detections=None) -> list[dict]:
    """영상에서 공을 친 순간 후보들. 공을 못 찾으면 빈 목록(공 추적은 보조 정보라 실패해도 분석은 계속).

    detections(프레임별 사람 자세)가 있으면 사람 몸통 위를 따라 움직이는 것(유니폼 무늬)은 공에서 뺀다."""
    try:
        cands = ball_candidates(frames, max_area=int(0.05 * person_h ** 2) + 50)
        h, w = frames[0].shape[:2]
        torsos = torso_boxes({f: [p[0] for p in d] for f, d in enumerate(detections)}) if detections else None
        return ball_touches(ball_flights(cands, fps, person_h, torsos=torsos), fps, (w, h))
    except Exception:
        import logging

        logging.getLogger(__name__).exception("ball tracking failed")
        return []


def assign_touches(touches: list[dict], players: list[dict], fps: float, limit: float = 0.25) -> None:
    """각 터치를 손이 닿는 가장 가까운 선수에게 준다. players[i]["boxes"]: 프레임 → [x,y,w,h].
    선수마다 players[i]["touches"] = [터치 프레임, ...]."""
    for p in players:
        p.setdefault("touches", [])
    for t in touches:
        best = None
        for p in players:
            r = toucher(t, p["boxes"], fps)
            if r and r[0] < limit and (best is None or r[0] < best[0]):
                best = (r[0], p)
        if best:
            best[1]["touches"].append(t["frame"])


def hand_contacts(frames: list, seq, reach: float = 0.3) -> list[int]:
    """분석 구간(seq) 안에서 공이 선수 손에 맞은 프레임들(seq 기준 번호).

    공 비행 구간의 끝(날아오던 공이 손에 닿음)과 시작(손에서 떠남)을 포물선으로 조금 늘려 보고,
    예측한 공 위치가 손목에 가장 가까워지는 프레임이 손 닿는 범위(키의 reach배) 안이면 맞은 순간으로 본다.
    맞는 순간 공은 흐려져 잘 안 잡히므로, 마지막으로 보인 위치 대신 포물선으로 이어 본 위치를 쓴다.
    """
    try:
        n = len(seq)
        sub = frames[seq.offset:seq.offset + n]
        if len(sub) < n or any(f is None for f in sub):
            return []
        P = seq.points
        body = float(np.median(P[:, :, 1].max(1) - P[:, :, 1].min(1)))
        if body < 20:
            return []
        cands = ball_candidates(sub, max_area=int(0.05 * body ** 2) + 50)
        # 짧은 구간은 무작위 탐색 결과가 흔들리므로 여러 번 찾아 합친다(손 근처인지로 다시 거른다)
        torsos = torso_boxes({i: [P[i]] for i in range(n) if seq.detected[i]})
        flights = _dedupe([f for seed in range(3) for f in ball_flights(cands, seq.fps, body, seed, torsos=torsos)])
        hands = P[:, [15, 16]]                      # 왼손목·오른손목
        k = max(2, int(0.12 * seq.fps))
        out = []
        for s in flights:
            m = _fit(s, list(range(len(s))))
            f0, f1 = int(s[0, 0]), int(s[-1, 0])
            for lo, hi in ((f0 - k, f0 + 2), (f1 - 2, f1 + k)):
                best = None
                for g in range(max(0, lo), min(n - 1, hi) + 1):
                    bx, by = _pred(m, g)
                    d = float(np.min(np.hypot(hands[g, :, 0] - bx, hands[g, :, 1] - by))) / body
                    if best is None or d < best[0]:
                        best = (d, g)
                if best and best[0] < reach:
                    out.append(best[1])
        return sorted(set(out))
    except Exception:
        import logging

        logging.getLogger(__name__).exception("hand contact search failed")
        return []
