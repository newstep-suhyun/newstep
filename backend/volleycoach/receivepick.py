"""상대 서브를 처음 받은 우리 선수 짐작하기(앱의 픽).

랠리마다 서브 앞뒤 몇 초를 보고
1) 서브 전 대형에서 선수 등번호를 읽어 '번호 → 대형 자리'를 배운다(9인제는 자리가 고정).
2) 넘어온 서브 공이 꺾이는 순간(받는 순간)과 그 위치를 찾는다.
3) 공에 가장 가까운 선수를 받은 선수로 본다. 그 순간 등번호가 읽히면 그 번호,
   안 읽히면 그 선수가 서 있던 대형 자리의 번호.
코치가 모든 장면을 직접 고르고, 이 결과는 '앱의 픽'으로 나란히 보여 정확도를 잰다.
"""
from __future__ import annotations

import logging
from collections import defaultdict

import cv2
import numpy as np

log = logging.getLogger(__name__)

WIDTH = 1280          # 이 너비로 줄여서 본다
STEP = 2              # 30fps 기준 2장마다(공 찾기는 매 장)
BEFORE, AFTER = 1.2, 5.0   # 랠리 시작(서브) 앞뒤로 보는 시간
NUMBER_SURE = 2.5     # 받는 순간 이만큼 꾸준히 읽힌 번호면 자리보다 번호를 믿는다
# '확실' 표시: 대형 자리로 정했고(공 옆에서 번호가 세게 읽히면 앞을 가린 다른 선수인 경우가 많았다),
# 받은 곳이 그 자리에 가깝고(SURE_D 픽셀, 1280 너비 기준) 다음 자리와는 충분히 떨어졌을 때(SURE_M)
SURE_D, SURE_M = 45.0, 40.0


def _frames(cap, t0: float, t1: float, fps: float):
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t0) * 1000)
    out, n = [], int((t1 - t0) * fps)
    for _ in range(n):
        ok, f = cap.read()
        if not ok:
            break
        h, w = f.shape[:2]
        if w != WIDTH:
            f = cv2.resize(f, (WIDTH, int(h * WIDTH / w)), interpolation=cv2.INTER_AREA)
        out.append(f)
    return out


def _ball_cands(fr):
    """노란·파란 배구공 색이면서 움직이는 작은 덩어리."""
    G = [cv2.GaussianBlur(cv2.cvtColor(x, cv2.COLOR_BGR2GRAY), (3, 3), 0) for x in fr]
    res = {}
    for i in range(2, len(fr) - 2):
        dd = np.minimum(cv2.absdiff(G[i], G[i - 2]), cv2.absdiff(G[i], G[i + 2]))
        hsv = cv2.cvtColor(fr[i], cv2.COLOR_BGR2HSV)
        col = ((hsv[..., 0] >= 18) & (hsv[..., 0] <= 40) & (hsv[..., 1] > 90) & (hsv[..., 2] > 110)).astype(np.uint8)
        m = cv2.dilate((dd > 18).astype(np.uint8), np.ones((3, 3))) & cv2.dilate(col, np.ones((3, 3)))
        n, _, st, cen = cv2.connectedComponentsWithStats(m)
        res[i] = [(float(cen[k][0]), float(cen[k][1]), int(st[k, 4])) for k in range(1, n)
                  if 15 <= st[k, 4] <= 600 and 0.4 < st[k, 2] / max(st[k, 3], 1) < 2.5]
    return res


def _tracks(C, maxgap=3, jump=45):
    T = []
    for i in sorted(C):
        for (x, y, a) in sorted(C[i], key=lambda c: -c[2]):
            best = None
            for tr in T:
                j, px, py = tr[-1][0], tr[-1][1], tr[-1][2]
                if not 0 < i - j <= maxgap:
                    continue
                if len(tr) >= 2:
                    dt = tr[-1][0] - tr[-2][0]
                    vx, vy = (tr[-1][1] - tr[-2][1]) / dt, (tr[-1][2] - tr[-2][2]) / dt
                else:
                    vx = vy = 0
                e = np.hypot(px + vx * (i - j) - x, py + vy * (i - j) - y)
                if e < jump * (i - j) ** 0.5 and (best is None or e < best[0]):
                    best = (e, tr)
            if best and best[1][-1][0] != i:
                best[1].append((i, x, y, a))
            else:
                T.append([(i, x, y, a)])
    return [t for t in T if len(t) >= 10]


def _kinks(P):
    out = []
    for k in range(3, len(P) - 3):
        v1 = (P[k, 1:3] - P[k - 3, 1:3]) / (P[k, 0] - P[k - 3, 0])
        v2 = (P[k + 3, 1:3] - P[k, 1:3]) / (P[k + 3, 0] - P[k, 0])
        n1, n2 = np.linalg.norm(v1), np.linalg.norm(v2)
        if n1 < 2 or n2 < 2:
            continue
        if np.degrees(np.arccos(np.clip(v1 @ v2 / (n1 * n2), -1, 1))) > 50:
            out.append(k)
    return out


def _contact(fr, fps, start_i):
    """받는 순간: 서브 뒤 처음 나오는 빠른 비행이 처음 크게 꺾이는 곳(없으면 비행 끝)."""
    for tr in sorted(_tracks(_ball_cands(fr)), key=lambda tr: tr[0][0]):
        P = np.array([p[:4] for p in tr], float)
        if len(P) < 15 or P[0, 0] < start_i - 0.5 * fps:
            continue
        if np.median(np.hypot(np.diff(P[:, 1]), np.diff(P[:, 2])) / np.diff(P[:, 0])) < 4:
            continue
        for k in _kinks(P):
            if P[k, 0] - P[0, 0] >= 0.35 * fps:
                return P[k], "kink"
        return P[-1], "end"
    return None, None


def _people(img):
    """화면 왼쪽·오른쪽 두 조각에서 사람 자세(작은 사람도 잡게). 겹친 사람은 하나만."""
    from . import limbs
    H, W = img.shape[:2]
    side = min(H, int(W * 0.56))
    allp = []
    for x0 in (0, W - side):
        for p in limbs.rtmo_people(img[:, x0:x0 + side], 0.3):
            p = p.copy()
            p[:, 0] += x0
            allp.append(p)
    keep = []
    for p in sorted(allp, key=lambda p: -p[:, 2].mean()):
        c = p[[5, 6, 11, 12], :2].mean(0)
        if all(np.linalg.norm(c - k[[5, 6, 11, 12], :2].mean(0)) > 25 for k in keep):
            keep.append(p)
    return keep


def _receiver(people, bx, by):
    """머리·팔꿈치·손목이 공에 가장 가까운 사람(키 대비 0.6 안)."""
    L = []
    for p in people:
        h = (max(p[15, 1], p[16, 1]) - p[0, 1]) * 1.15
        if h < 30:
            continue
        d = np.min(np.hypot(p[[0, 7, 8, 9, 10], 0] - bx, p[[0, 7, 8, 9, 10], 1] - by)) / h
        L.append((d, p, h))
    L.sort(key=lambda x: x[0])
    if not L or L[0][0] >= 0.6:
        return None
    return (*L[0], L[1][0] if len(L) > 1 else 9.0)        # 두 번째로 가까운 사람(헷갈림 정도)


def _anchor(b):
    """사람 상자 [x, y, w, h] → 엉덩이쯤 위치."""
    return np.array([b[0] + b[2] / 2, b[1] + b[3] * 0.55])


def _reads(det, img, boxes):
    from . import jersey
    out = []
    for b in boxes:
        n, cf = jersey.read_number(img, b)
        if n and n.isdigit():
            out.append((int(n), float(cf), _anchor(b), float(b[3])))
    return out


def pick_receivers(video, rallies: list[dict], on_progress=None) -> dict:
    """rallies: [{id, start, end, our}] (상대 서브 랠리만, our = 그때 우리 코트 near/far).
    돌려줌: {"picks": {id: {t, pos, pick, how}}, "spots": {our: {번호: [x, y]}}}"""
    if not rallies:
        return {"picks": {}, "spots": {}}
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened() or not cap.read()[0]:
        cap.release()
        return {"picks": {}, "spots": {}}
    from . import wide
    det = wide._detector(0.3)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    seen = {}
    form = defaultdict(list)        # our → [(rally id, 번호, 자리, 키)]
    for k, r in enumerate(rallies):
        if on_progress:
            on_progress(k / max(1, len(rallies)))
        t0 = r["start"] - BEFORE
        fr = _frames(cap, t0, r["start"] + AFTER, fps)
        if len(fr) < fps:
            continue
        H, W = fr[0].shape[:2]
        start_i = int(BEFORE * fps)
        # 1) 서브 전 대형: 서브 1초 전 ~ 서브 순간, 4장
        for g in np.linspace(max(0, start_i - fps), min(len(fr) - 1, start_i), 4).astype(int):
            boxes = wide.find_boxes(det, fr[g])
            for n, cf, a, h in _reads(det, fr[g], boxes):
                form[r["our"]].append((r["id"], n, a, h, cf))
        # 2) 받는 순간
        c, how = _contact(fr, fps, start_i)
        if c is None:
            seen[r["id"]] = {"t": None, "pos": None, "pick": None, "how": "no_ball"}
            continue
        f = int(c[0])
        item = {"t": round(t0 + f / fps, 2), "pos": [round(c[1] / W, 4), round(c[2] / H, 4)], "pick": None, "how": how}
        rc = _receiver(_people(fr[f]), c[1], c[2])
        if rc is not None:
            from . import jersey
            d1, p, h, d2 = rc
            item["near"], item["near2"] = round(float(d1), 3), round(float(d2), 3)
            hip = p[[11, 12], :2].mean(0)
            item["at"] = [round(float(hip[0]) / W, 4), round(float(hip[1]) / H, 4)]
            item["_px"] = hip
            votes = defaultdict(float)
            box = jersey.box_from_pose(p[:, :2], W, H)
            for g in range(max(0, f - 9), min(len(fr), f + 10), 3):      # 받는 순간 앞뒤로 번호 읽기
                n, cf = jersey.read_number(fr[g], box)
                if n and n.isdigit():
                    votes[int(n)] += cf
            item["votes"] = {str(n): round(v, 2) for n, v in votes.items()}
        seen[r["id"]] = item
    cap.release()
    # 3) 번호 → 대형 자리(여러 랠리에서 같은 자리에서 꾸준히 읽힌 번호만)
    spots = {}
    for our, L in form.items():
        S = {}
        for n in {x[1] for x in L}:
            M = [x for x in L if x[1] == n]
            if len({x[0] for x in M}) < 3:
                continue
            pts = np.array([x[2] for x in M])
            m = np.median(pts, 0)
            R = 0.6 * float(np.median([x[3] for x in M]))
            if np.mean(np.linalg.norm(pts - m, axis=1) < R) >= 0.6:
                S[n] = m
        spots[our] = S
    # 4) 받은 선수: 그 순간 번호가 읽히면 그 번호, 아니면 가장 가까운 대형 자리
    by_our = {r["id"]: r["our"] for r in rallies}
    for rid, it in seen.items():
        if it.get("at") is None:
            continue
        v = {int(k): s for k, s in (it.get("votes") or {}).items()}
        if v and max(v.values()) >= NUMBER_SURE:
            it["pick"], it["how"] = max(v, key=v.get), it["how"] + "+number"
        S = spots.get(by_our[rid]) or {}
        if not S:
            continue
        x, y = it["_px"]
        D = sorted((abs(S[q][0] - x) + 0.5 * abs(S[q][1] - y), q) for q in S)
        it["spot"], it["spot_d"] = D[0][1], round(float(D[0][0]), 1)
        it["spot_m"] = round(float(D[1][0] - D[0][0]), 1) if len(D) > 1 else 999.0
        if it["pick"] is None:
            it["pick"], it["how"] = D[0][1], it["how"] + "+spot"
            it["sure"] = bool(it["spot_d"] < SURE_D and it["spot_m"] > SURE_M)
    for it in seen.values():
        it.pop("_px", None)
    return {"picks": {str(k): v for k, v in seen.items()},
            "spots": {our: {str(n): [round(float(p[0]), 1), round(float(p[1]), 1)] for n, p in S.items()} for our, S in spots.items()}}
