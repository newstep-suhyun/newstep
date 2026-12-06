"""주심 팔 신호로 서브 팀 다시 확인하기.

주심은 서브 허락 호루라기를 불면서 서브할 팀 쪽으로 한 팔을 어깨 높이로 뻗는다.
네트 기둥 옆 심판대에 선 주심은 코트를 보고 서 있어서, 한쪽 팀은 늘 왼팔, 다른 팀은 늘 오른팔로 가리킨다.

1) 서브 호루라기 직후 장면들에서 '팔을 옆으로 뻗은 사람'이 늘 같은 자리에 있으면 그 사람이 주심
2) 서브 호루라기마다 주심의 어느 팔이 올라갔는지(왼팔/오른팔)
3) 왼팔·오른팔이 앞쪽/뒤쪽 중 어디인지는 공 궤적으로 본 서브 쪽과 많이 맞는 쪽으로 정한다
4) 그래서 공 궤적과 주심 신호가 다르면 주심 신호를 따르고 '확인 필요'로 표시한다
"""

from __future__ import annotations

import logging
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

LOCATE_WHISTLES = 8          # 주심 자리를 찾을 때 볼 서브 호루라기 수
NEAR = 0.07                  # 같은 자리로 보는 거리(화면 너비 비율)
STEP = 0.1                   # 신호를 볼 때 프레임 간격(초)
WINDOW = (-0.2, 1.2)         # 서브 호루라기 기준으로 신호를 볼 구간(초)
HOLD_CHECK = (-3.5, -2.5, 2.5, 3.5)    # 이때도 같은 팔이 뻗어 있으면 신호가 아니라 계속 그런 자세
NO_GAME_HOLD = 6             # 노게임 자세가 0.1초 간격으로 이만큼 이어져야(0.6초) 신호
NO_GAME_MAX_GAP = 240.0      # 랠리 사이를 이만큼까지만 본다(작전 타임 등 긴 쉼)
MIN_AGREE = 0.7              # 공 궤적 서브 쪽과 이만큼 맞아야 주심 신호를 믿는다
MIN_PAIRS = 4


class _Models:
    def __init__(self):
        import mediapipe as mp  # noqa: F401
        from mediapipe.tasks.python import BaseOptions, vision

        from .pose import ensure_model
        from .wide import _detector

        self.det = _detector(0.3)
        self.pose = vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(ensure_model(variant="heavy"))),
            running_mode=vision.RunningMode.IMAGE))

    def close(self):
        for m in (self.det, self.pose):
            try:
                m.close()
            except Exception:  # noqa: BLE001
                pass


def arm_of(models: _Models, img: np.ndarray, box) -> str | None:
    """사람 상자 안에서 옆으로(어깨 높이) 뻗은 팔: "L"(본인 왼팔) | "R" | None(안 들거나 두 팔 다)."""
    up = arms_out(models, img, box)
    return next(iter(up)) if up and len(up) == 1 else None


def _landmarks(models: _Models, img: np.ndarray, box):
    """사람 상자의 자세 점들(크롭 안 비율 좌표)과 몸통 길이. 못 읽으면 None."""
    import mediapipe as mp

    x, y, w, h = box[:4]
    s = max(w, h) * 1.5
    cx, cy = x + w / 2, y + h / 2
    x0, y0 = int(max(0, cx - s / 2)), int(max(0, cy - s / 2))
    crop = img[y0:y0 + int(s), x0:x0 + int(s)]
    if crop.size == 0 or min(crop.shape[:2]) < 24:
        return None
    crop = cv2.resize(crop, (256, 256))
    r = models.pose.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                                    data=np.ascontiguousarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))))
    if not r.pose_landmarks:
        return None
    p = np.array([[q.x, q.y] for q in r.pose_landmarks[0]])
    torso = np.linalg.norm((p[11] + p[12]) / 2 - (p[23] + p[24]) / 2)
    if torso < 0.05:
        return None
    return p, torso


def arms_out(models: _Models, img: np.ndarray, box) -> set[str] | None:
    """옆으로(어깨 높이) 뻗은 팔들 {"L", "R"}. 자세를 못 읽으면 None."""
    lm = _landmarks(models, img, box)
    if lm is None:
        return None
    p, torso = lm
    up = set()
    for sh, wr, name in ((11, 15, "L"), (12, 16, "R")):
        dx, dy = (p[wr] - p[sh]) / torso
        if abs(dx) >= 0.35 and dy <= 0.3:     # 손목이 어깨에서 옆으로 멀고, 어깨 높이쯤(아래로 늘어뜨리지 않음)
            up.add(name)
    return up


def no_game_pose(models: _Models, img: np.ndarray, box) -> bool | None:
    """노게임(재경기) 신호 자세인가: 선 채로 두 팔을 어깨 높이로 앞(또는 옆)으로 쭉 내밀고(두 엄지),
    손이 얼굴에서 떨어져 있다. 호루라기를 두 손으로 입에 가져가는 동작, 쪼그려 앉아 기둥을 잡은 자세,
    두 팔뚝을 세우는 아웃 신호는 아니다. 자세를 못 읽으면 None."""
    lm = _landmarks(models, img, box)
    if lm is None:
        return None
    p, torso = lm
    hip, knee = (p[23] + p[24]) / 2, (p[25] + p[26]) / 2
    if (knee[1] - hip[1]) / torso < 0.45:             # 쪼그려 앉음
        return False
    for sh, wr in ((11, 15), (12, 16)):
        d = (p[wr] - p[sh]) / torso
        if np.hypot(*d) < 0.55 or not -0.4 <= d[1] <= 0.25:
            return False
        if np.linalg.norm(p[wr] - p[0]) / torso < 0.45:   # 손이 얼굴 가까이(호루라기 물기)
            return False
    return True


def _frames(cap, t0: float, t1: float, step: float):
    """t0~t1 사이를 step 간격으로 (시각, 이미지)."""
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t0) * 1000)
    want = max(0.0, t0)
    while want <= t1:
        if not cap.grab():                            # 건너뛸 장면은 꺼내지 않는다(빠름)
            return
        now = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if now + 1e-3 >= want:
            ok, img = cap.retrieve()
            if not ok:
                return
            yield now, img
            want += step


def locate(models: _Models, cap, serve_times: list[float]) -> tuple[float, float] | None:
    """서브 호루라기 직후 팔을 옆으로 뻗은 사람이 자꾸 나오는 자리(화면 비율 x, y)."""
    from .wide import find_boxes

    hits = []                                         # (호루라기 번호, x, y)
    for k, t in enumerate(serve_times[:LOCATE_WHISTLES]):
        for _, img in _frames(cap, t + 0.3, t + 0.7, 0.2):
            H, W = img.shape[:2]
            for b in find_boxes(models.det, img):
                if b[3] < H * 0.04:
                    continue
                if arm_of(models, img, b):
                    hits.append((k, (b[0] + b[2] / 2) / W, (b[1] + b[3] / 2) / H))
    best, best_n = None, 0
    for _, x, y in hits:
        near = [(k, hx, hy) for k, hx, hy in hits if np.hypot(hx - x, (hy - y) * 0.6) <= NEAR]
        n = len({k for k, _, _ in near})
        if n > best_n:
            best_n, best = n, (float(np.median([h[1] for h in near])), float(np.median([h[2] for h in near])))
    seen = min(len(serve_times), LOCATE_WHISTLES)
    if best is None or best_n < max(3, seen // 2):
        return None
    log.info("referee at %.2f,%.2f (%d/%d whistles)", best[0], best[1], best_n, seen)
    return best


def _ref_arm(models: _Models, img: np.ndarray, pos: tuple[float, float], fn=None):
    """이 장면에서 주심(pos 가까운 사람)이 옆으로 뻗은 팔(fn, 기본 arm_of)과 그 사람 자리. 주심을 못 찾으면 (None, None)."""
    from .wide import _detect

    H, W = img.shape[:2]
    # 주심 둘레만 찾는다(빠르고, 작은 사람도 잘 잡힘)
    rw, rh = int(W * 0.14), int(H * 0.28)
    x0, y0 = int(np.clip(pos[0] * W - rw, 0, W)), int(np.clip(pos[1] * H - rh, 0, H))
    region = img[y0:y0 + 2 * rh, x0:x0 + 2 * rw]
    if region.size == 0:
        return None, None
    boxes = _detect(models.det, region, x0, y0)
    if not boxes:
        return None, None
    c = np.array([[(b[0] + b[2] / 2) / W, (b[1] + b[3] / 2) / H] for b in boxes])
    d = np.hypot(c[:, 0] - pos[0], (c[:, 1] - pos[1]) * 0.6)
    k = int(np.argmin(d))
    if d[k] > NEAR:
        return None, None
    return (fn or arm_of)(models, img, boxes[k]), (float(c[k, 0]), float(c[k, 1]))


def _held(models: _Models, cap, t: float, pos: tuple[float, float], arm: str) -> bool:
    """신호보다 한참 앞·뒤에도 같은 팔이 뻗어 있으면 신호가 아니다
    (합의판정·항의 때 주심이 쪼그려 앉아 네트 기둥을 잡고 있거나 난간에 손을 올린 자세)."""
    same = other = 0
    for dt in HOLD_CHECK:
        for _, img in _frames(cap, t + dt, t + dt, 1.0):
            up, where = _ref_arm(models, img, pos, arms_out)
            if up is None:
                continue                      # 주심·자세를 못 찾은 장면은 빼고
            same += arm in up
            other += arm not in up
    return same >= 2 and same > other


def signal_at(models: _Models, cap, t: float, pos: tuple[float, float]):
    """서브 호루라기 t 무렵 주심이 든 팔("L"/"R")과 그때 주심 자리. 모르겠으면 (None, pos)."""
    votes = {"L": 0, "R": 0}
    for _, img in _frames(cap, t + WINDOW[0], t + WINDOW[1], STEP):
        arm, where = _ref_arm(models, img, pos)
        if arm:
            votes[arm] += 1
            # 신호를 준 사람 자리로 조금씩 옮긴다(카메라가 조금 움직여도 따라감, 옆 사람에게 끌려가지 않게 신호 때만)
            pos = (0.8 * pos[0] + 0.2 * where[0], 0.8 * pos[1] + 0.2 * where[1])
    a, b = sorted(votes.values(), reverse=True)
    if a < 3 or a < 2 * b:
        return None, pos
    arm = max(votes, key=votes.get)
    if _held(models, cap, t, pos, arm):
        return None, pos
    return arm, pos


def no_game_in(models: _Models, cap, t0: float, t1: float, pos: tuple[float, float]) -> float | None:
    """t0~t1 동안 주심이 노게임 신호를 한 시각. 없으면 None.

    노게임 신호는 두 팔을 내민 채 잠깐 멈춘다(약 0.8초). 심판들을 부르는 손짓이나 던져 준 공을 받는 동작은
    같은 자세가 0.2~0.3초뿐이라, 0.6초 넘게 이어질 때만 신호로 본다."""
    t1 = min(t1, t0 + NO_GAME_MAX_GAP)
    cands = [t for t, img in _frames(cap, t0, t1, 0.4) if _ref_arm(models, img, pos, no_game_pose)[0]]
    for t in cands:                                   # 후보 둘레를 촘촘히 다시 본다
        run = best = 0
        for _, img in _frames(cap, t - 0.8, t + 0.8, 0.1):
            run = run + 1 if _ref_arm(models, img, pos, no_game_pose)[0] else 0
            best = max(best, run)
        if best >= NO_GAME_HOLD:
            return round(t, 2)
    return None


def arm_signals(video_path: str | Path, serve_times: list[float], gaps: list[tuple[float, float]] | None = None,
                on_progress=None, want_pos: bool = False):
    """({서브 호루라기 시각: "L"|"R"}, {gaps 번호: 노게임 신호 시각}). 주심을 못 찾으면 ({}, {}).

    gaps: 랠리가 끝난 뒤 ~ 다음 서브 전 구간들. 노게임 신호는 주장들을 불러 설명하기 전이나 뒤에 나와서
    구간 전체를 본다."""
    if len(serve_times) < 3:
        return ({}, {}, None) if want_pos else ({}, {})
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return ({}, {}, None) if want_pos else ({}, {})
    models = _Models()
    try:
        pos = locate(models, cap, serve_times)
        if pos is None:
            return ({}, {}, None) if want_pos else ({}, {})
        out = {}
        for i, t in enumerate(serve_times):
            arm, pos = signal_at(models, cap, t, pos)
            if arm:
                out[t] = arm
            if on_progress:
                on_progress((i + 1) / len(serve_times))
        replays = _scan_no_games(models, cap, gaps or [], pos)
        return (out, replays, pos) if want_pos else (out, replays)
    finally:
        models.close()
        cap.release()


def _scan_no_games(models: _Models, cap, gaps, pos, on_progress=None) -> dict[int, float]:
    replays = {}
    for k, (a, b) in enumerate(gaps):
        t = no_game_in(models, cap, a, b, pos)
        if t is not None:
            replays[k] = t
        if on_progress:
            on_progress((k + 1) / max(1, len(gaps)))
    return replays


def gaps_of(rallies: list[dict]) -> list[tuple[float, float]]:
    """랠리가 끝난 뒤 ~ 다음 서브 전 구간들(노게임 신호를 찾는 곳)."""
    def serve_t(r):
        return r["serve"]["t0"] if "serve" in r else r.get("serve_t", r["start"])
    return [(r["end"] + 0.5, (serve_t(rallies[k + 1]) if k + 1 < len(rallies) else r["end"] + 60) - 0.5)
            for k, r in enumerate(rallies)]


def find_no_games(video_path: str | Path, rallies: list[dict], pos, on_progress=None) -> list[int]:
    """노게임 신호 찾기(점수는 안 바꾸고 표시만): 랠리 사이를 모두 훑어 오래 걸려서, 점수를 먼저 보여 준 뒤 따로 한다.
    rallies에 no_game을 붙이고, 붙인 랠리 id들을 돌려준다."""
    if not pos or not rallies:
        return []
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return []
    models = _Models()
    try:
        return mark_no_games(rallies, _scan_no_games(models, cap, gaps_of(rallies), tuple(pos), on_progress))
    except Exception:                                 # 실패해도 경기 분석 결과는 그대로
        log.exception("no-game scan failed")
        return []
    finally:
        models.close()
        cap.release()


def apply_signals(rallies: list[dict], whistles: list[dict], signals: dict[float, str]) -> dict | None:
    """주심 신호로 랠리의 서브 쪽을 다시 확인한다. 각 랠리에 ref={"side", "agree"}를 붙이고,
    다르면 serve_side를 주심 쪽으로 바꾼다. 신호를 믿을 수 없으면 아무것도 안 바꾸고 None."""
    serves = sorted(w["t"] for w in whistles if w["kind"] == "serve")
    pairs = []                                        # (랠리, 팔)
    for r in rallies:
        t0 = r["serve"]["t0"] if "serve" in r else r["start"]
        before = [w for w in serves if 0 <= t0 - w <= 10]
        if before and before[-1] in signals:
            pairs.append((r, signals[before[-1]]))
    if len(pairs) < MIN_PAIRS:
        return None
    same = sum(1 for r, a in pairs if (a == "L") == (r["serve_side"] == "near"))
    left = "near" if same * 2 >= len(pairs) else "far"
    agree = max(same, len(pairs) - same) / len(pairs)
    if agree < MIN_AGREE:
        log.info("referee signals disagree too much (%.0f%%), ignored", agree * 100)
        return None
    other = "far" if left == "near" else "near"
    changed = 0
    for r, a in pairs:
        side = left if a == "L" else other
        r["ref"] = {"side": side, "agree": r["serve_side"] == side}
        if r["serve_side"] != side:
            r["serve_side"] = side
            changed += 1
        r["sure"] = True
    return {"signals": len(pairs), "changed": changed, "left": left}


def mark_no_games(rallies: list[dict], replays: dict[int, float]) -> list[int]:
    """노게임 신호처럼 보이는 자세가 나온 구간 바로 앞 랠리에 no_game(그 시각)을 붙인다. 붙인 랠리 id들.

    주심이 던져 주는 공을 두 손으로 받을 때도 거의 같은 자세라서, 점수는 바꾸지 않고 '확인 필요'로만 알린다."""
    out = []
    for k, t in replays.items():
        if 0 <= k < len(rallies):
            rallies[k]["no_game"] = t
            out.append(rallies[k]["id"])
    return out


def check_serves(video_path: str | Path, rallies: list[dict], whistles: list[dict], on_progress=None,
                 no_games: bool = True) -> dict | None:
    """no_games=False면 노게임 신호는 찾지 않고 주심 자리(pos)만 돌려준다(나중에 find_no_games로)."""
    try:
        serves = sorted(w["t"] for w in whistles if w["kind"] == "serve")
        signals, replays, pos = arm_signals(video_path, serves, gaps_of(rallies) if no_games else [],
                                            on_progress, want_pos=True)
        info = apply_signals(rallies, whistles, signals)
        found = mark_no_games(rallies, replays)
        if found:
            info = {**(info or {}), "no_games": found}
        if pos is not None and not no_games:
            info = {**(info or {}), "pos": [round(float(pos[0]), 4), round(float(pos[1]), 4)]}
        return info
    except Exception:                                 # 신호 확인이 실패해도 경기 분석은 계속
        log.exception("referee signal check failed")
        return None
