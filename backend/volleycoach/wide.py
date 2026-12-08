"""풀샷(코트 전체가 보이게 멀리서 찍은) 영상 분석.

코트 전체가 나오면 선수가 화면의 1/10 정도로 작아서, 화면 전체를 한 번에 보는 자세 인식은 사람을 거의 찾지 못한다.
그래서 (1) 고해상도 영상을 여러 조각(타일)으로 나눠 '사람 찾기' 모델로 선수 위치(상자)를 찾고,
(2) 상자를 프레임마다 이어 선수별 움직임을 만든 뒤 발이 뜨는(점프) 선수를 후보로 추천하고,
(3) 고른 선수 주변만 고해상도로 잘라 크게 만든 다음 자세(2D·3D)를 인식한다.

좌표는 모두 분석용 축소 영상(read_frames, 긴 변 960) 기준으로 돌려준다.
"""

from __future__ import annotations

import logging
import urllib.request
from pathlib import Path

import cv2

import numpy as np

from .pose import DEFAULT_MODEL_DIR, LM, ensure_model, jump_score, read_frames, smooth, _track_arrays

log = logging.getLogger(__name__)

DETECTOR_URL = ("https://storage.googleapis.com/mediapipe-models/object_detector/"
                "efficientdet_lite0/float32/latest/efficientdet_lite0.tflite")
HI_SIDE = 2560          # 고해상도로 읽을 때 긴 변
SCAN_FPS = 5.0          # 후보를 찾을 때 사람 찾기를 하는 횟수(초당)


def ensure_detector(model_dir: Path = DEFAULT_MODEL_DIR) -> Path:
    path = Path(model_dir) / "efficientdet_lite0.tflite"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(DETECTOR_URL, tmp)
        tmp.rename(path)
    return path


def is_wide(detections, height: int) -> bool:
    """일반 인식으로 사람이 거의 안 잡히거나 아주 작게 잡히면 풀샷으로 본다."""
    n = len(detections)
    seen = [p for people in detections for p in people]
    if n == 0 or sum(1 for people in detections if people) < 0.3 * n:
        return True
    heights = [float(p[0][:, 1].max() - p[0][:, 1].min()) for p in seen]
    return float(np.median(heights)) < 0.2 * height


class HiFrames:
    """고해상도 프레임을 JPEG로 압축해 메모리에 들고 있다가 필요할 때 푼다(15초 2560px도 200MB 안쪽)."""

    def __init__(self, video_path, lo_shape, keep=None):
        """lo_shape: 축소 영상의 (높이, 너비). keep(i): 이 번호의 프레임만 들고 있기(메모리 절약)."""
        data, self.fps, _ = read_frames(video_path, max_side=HI_SIDE, jpeg=True, keep=keep)
        self.data = data
        first = self.get(next(i for i, d in enumerate(data) if d is not None))
        self.h, self.w = first.shape[:2]
        self.scale = self.w / lo_shape[1]          # 고해상도 픽셀 / 축소 픽셀

    def __len__(self):
        return len(self.data)

    def get(self, i: int) -> np.ndarray:
        if self.data[i] is None:
            raise IndexError(f"frame {i} not kept")
        return cv2.imdecode(np.frombuffer(self.data[i], np.uint8), cv2.IMREAD_COLOR)

    def has(self, i: int) -> bool:
        return 0 <= i < len(self.data) and self.data[i] is not None


def _detector(score: float = 0.3):
    import mediapipe as mp  # noqa: F401
    from mediapipe.tasks.python import BaseOptions, vision

    return vision.ObjectDetector.create_from_options(vision.ObjectDetectorOptions(
        base_options=BaseOptions(model_asset_path=str(ensure_detector())), running_mode=vision.RunningMode.IMAGE,
        score_threshold=score, max_results=40, category_allowlist=["person"]))


def _detect(det, img: np.ndarray, x0: int = 0, y0: int = 0) -> list[list[float]]:
    import mediapipe as mp

    r = det.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))))
    return [[d.bounding_box.origin_x + x0, d.bounding_box.origin_y + y0, d.bounding_box.width, d.bounding_box.height,
             d.categories[0].score] for d in r.detections]


def _nms(boxes: list[list[float]], overlap: float = 0.5) -> list[list[float]]:
    keep: list[list[float]] = []
    for b in sorted(boxes, key=lambda b: -b[4]):
        x, y, w, h, _ = b
        if all(max(0, min(x + w, k[0] + k[2]) - max(x, k[0])) * max(0, min(y + h, k[1] + k[3]) - max(y, k[1]))
               <= overlap * min(w * h, k[2] * k[3]) for k in keep):
            keep.append(b)
    return keep


def _tiles(w: int, h: int, side: int):
    nx = int(np.ceil(max(0, w - side) / (side * 0.75))) + 1
    ny = int(np.ceil(max(0, h - side) / (side * 0.75))) + 1
    xs = np.linspace(0, max(0, w - side), nx).astype(int)
    ys = np.linspace(0, max(0, h - side), ny).astype(int)
    return [(int(x), int(y)) for y in ys for x in xs]


def find_boxes(det, img: np.ndarray) -> list[list[float]]:
    """화면 전체에서 사람 상자 [x, y, w, h, 점수]: 겹치는 조각으로 나눠 찾아 작은 사람도 잡는다."""
    h, w = img.shape[:2]
    side = int(min(h, w) * 0.7)
    boxes = []
    for x0, y0 in _tiles(w, h, side):
        boxes += _detect(det, img[y0:y0 + side, x0:x0 + side], x0, y0)
    return _nms([b for b in boxes if b[3] > 0.04 * h and b[3] > b[2] * 0.8])   # 서 있는 사람 모양만


# ---------------------------------------------------------------- 후보 찾기
def _link(scans: dict[int, list], gap: int) -> list[dict[int, list]]:
    """프레임별 상자들을 사람별 경로로 잇는다(가까운 위치·비슷한 크기 순으로 욕심껏 연결)."""
    tracks: list[dict[int, list]] = []
    for i in sorted(scans):
        live = [t for t in tracks if 0 < i - max(t) <= gap]
        pairs = []
        for k, b in enumerate(scans[i]):
            cb = np.array([b[0] + b[2] / 2, b[1] + b[3] / 2])
            for t in live:
                p = t[max(t)]
                cp = np.array([p[0] + p[2] / 2, p[1] + p[3] / 2])
                cost = np.linalg.norm(cb - cp) / max(b[3], p[3]) + abs(np.log(b[3] / p[3]))
                if cost < 0.9:
                    pairs.append((cost, k, id(t), t))
        used_b, used_t = set(), set()
        for cost, k, tid, t in sorted(pairs, key=lambda x: x[0]):
            if k in used_b or tid in used_t:
                continue
            t[i] = scans[i][k]
            used_b.add(k)
            used_t.add(tid)
        for k, b in enumerate(scans[i]):
            if k not in used_b:
                tracks.append({i: b})
    return tracks


def wide_candidates(video_path, lo_frames, fps: float, on_progress=None, limit: int = 6, target: str | None = None):
    """풀샷 영상에서 선수 후보. ([{"frame", "box"(축소 좌표 x,y,w,h), "jump", "touch"}] (추천 순), HiFrames, 공 터치들)."""
    from .geometry import local_lift

    hi = HiFrames(video_path, lo_frames[0].shape)
    det = _detector()
    every = max(1, round(fps / SCAN_FPS))
    scans = {}
    idx = list(range(0, min(len(hi), len(lo_frames)), every))
    for k, i in enumerate(idx):
        scans[i] = [[v / hi.scale for v in b[:4]] + [b[4]] for b in find_boxes(det, hi.get(i))]
        if on_progress:
            on_progress((k + 1) / len(idx))
    tracks = [t for t in _link(scans, gap=3 * every) if len(t) >= max(3, int(0.6 * SCAN_FPS))]
    if not tracks:
        return [], hi, []
    out = []
    lo_h = lo_frames[0].shape[0]
    for t in tracks:
        fr = sorted(t)
        b = np.array([t[f] for f in fr])
        size = float(np.median(b[:, 3]))
        bottom = b[:, 1] + b[:, 3]
        lift = local_lift(bottom, max(3, int(0.6 * SCAN_FPS))) / max(size, 1.0)   # 발(상자 아래)이 뜬 정도
        k = int(np.argmax(lift))
        out.append({"frame": fr[k], "box": [float(v) for v in t[fr[k]][:4]], "jump": float(lift[k]), "size": size,
                    "span": len(fr) / SCAN_FPS, "track": {f: [float(v) for v in t[f][:4]] for f in fr}})
    big = max(c["size"] for c in out)
    out = [c for c in out if c["size"] >= 0.35 * big and c["size"] > 0.03 * lo_h]   # 멀리 있는 관중 등 제외
    touches = _mark_touches(out, lo_frames, fps)
    from .jersey import track_number

    for c in out:                           # 등번호는 고해상도 프레임에서 읽는다
        c["number"] = track_number(hi.get, {f: [v * hi.scale for v in b[:4]] for f, b in c["track"].items()})
    out.sort(key=lambda c: -(min(c["jump"], 1.0) * 2 + 0.3 * c["size"] / big + 0.1 * min(c["span"], 5)
                             + (0.6 if c.get("touch") is not None else 0)
                             + (5 if target and c.get("number") == target else 0)))
    return out[:limit], hi, touches


def _mark_touches(cands: list[dict], lo_frames, fps: float) -> list[dict]:
    """공을 따라가 공을 친 순간을 찾고, 그때 공에 손이 닿는 선수 후보에 표시한다(c["touch"] = 프레임)."""
    from .ball import assign_touches, find_touches

    if not cands:
        return []
    touches = find_touches(lo_frames, fps, float(np.median([c["size"] for c in cands])))
    players = [{"boxes": c["track"]} for c in cands]
    assign_touches(touches, players, fps)
    for c, p in zip(cands, players):
        if not p["touches"]:
            continue
        t = min(p["touches"], key=lambda f: abs(f - c["frame"]))     # 점프에 가장 가까운 터치
        c["touch"] = t
        if not (c["jump"] > 0.12 and abs(c["frame"] - t) < 0.6 * fps):
            g = min(c["track"], key=lambda f: abs(f - t))            # 점프와 상관없는 터치(리시브·토스)는 그 순간으로
            c["frame"], c["box"] = g, list(c["track"][g])
    return touches


def save_wide_candidates(lo_frames, hi: HiFrames, cands: list[dict], fps: float, out_dir: Path) -> list[dict]:
    """후보 사진(고해상도에서 잘라 선명하게)과 번호가 붙은 전체 장면(people.jpg)."""
    info = []
    for n, c in enumerate(cands, 1):
        x, y, w, h = [v * hi.scale for v in c["box"]]
        pad = 0.25 * h
        img = hi.get(c["frame"])
        x0, y0 = int(max(0, x - pad)), int(max(0, y - pad))
        x1, y1 = int(min(hi.w, x + w + pad)), int(min(hi.h, y + h + pad))
        crop = img[y0:y1, x0:x1]
        s = 280 / max(crop.shape[0], 1)
        crop = cv2.resize(crop, (max(1, int(crop.shape[1] * s)), 280),
                          interpolation=cv2.INTER_CUBIC if s > 1 else cv2.INTER_AREA)
        cv2.imwrite(str(out_dir / f"cand_{n}.jpg"), crop, [cv2.IMWRITE_JPEG_QUALITY, 85])
        touched = c.get("touch") is not None
        info.append({"n": n, "image": f"cand_{n}.jpg", "time_sec": round(c["frame"] / fps, 2),
                     "recommended": n == 1 and (c["jump"] > 0.12 or touched or c.get("number") is not None),
                     "jump": round(c["jump"], 2), "touch": touched, "number": c.get("number")})
    if cands:
        f = cands[0]["frame"]
        img = lo_frames[f].copy()
        for n, c in reversed(list(enumerate(cands, 1))):
            box = c["track"].get(f) or min(c["track"].items(), key=lambda kv: abs(kv[0] - f))[1]
            x, y, w, h = [int(v) for v in box]
            color = (73, 191, 252) if n == 1 else (255, 255, 255)
            cv2.rectangle(img, (x, y), (x + w, y + h), (0, 0, 0), 4)
            cv2.rectangle(img, (x, y), (x + w, y + h), color, 2)
            cv2.circle(img, (x + 10, max(12, y - 2)), 11, color, -1)
            cv2.putText(img, str(n), (x + 5, max(12, y - 2) + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 2, cv2.LINE_AA)
        cv2.imwrite(str(out_dir / "people.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return info


# ---------------------------------------------------------------- 고른 선수 따라가기
def _hist(img, box):
    x, y, w, h = [int(v) for v in box[:4]]
    part = img[max(0, y + int(0.2 * h)):max(0, y + int(0.55 * h)), max(0, x + int(0.2 * w)):max(0, x + int(0.8 * w))]
    if part.size < 30:
        return None
    hsv = cv2.cvtColor(part, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], None, [8, 4, 4], [0, 180, 0, 256, 0, 256])
    return cv2.normalize(hist, hist).flatten()


def guide_box(guide: dict | None, i: int, scale: float, max_gap: int = 12):
    """후보 찾기 때 이어 둔 사람 상자 경로(축소 좌표, 듬성듬성)에서 프레임 i의 상자(고해상도 좌표)를 보간."""
    if not guide:
        return None
    fr = sorted(guide)
    if i < fr[0] or i > fr[-1]:
        return None
    k = int(np.searchsorted(fr, i))
    if fr[k] == i:
        return np.array(guide[i][:4], float) * scale
    a, b = fr[k - 1], fr[k]
    if b - a > max_gap:
        return None
    t = (i - a) / (b - a)
    return ((1 - t) * np.array(guide[a][:4], float) + t * np.array(guide[b][:4], float)) * scale


def pick_guide(tracks: list[dict], frame: int, xy: tuple[float, float]) -> dict | None:
    """누른 위치(축소 좌표)를 품은 사람 경로. 없으면 None."""
    best = None
    for tr in tracks:
        g = guide_box(tr, frame, 1.0, max_gap=30)
        if g is None:
            continue
        cx, cy = g[0] + g[2] / 2, g[1] + g[3] / 2
        if abs(xy[0] - cx) <= 0.6 * g[2] and abs(xy[1] - cy) <= 0.6 * g[3]:
            d = np.hypot(xy[0] - cx, xy[1] - cy) / g[3]
            if best is None or d < best[0]:
                best = (d, tr)
    return best[1] if best else None


def _rtmo_body(frame, pred, tall: float, torso: list, misses: int, g, off_guide, size=(0.7, 1.4)):
    """자세 인식이 그 선수를 놓친 장면: 여러 사람 모델(RTMO)로 예상 위치 주변 사람들의 몸통을 찾아
    그 선수 것으로 보이는 (몸통 중심, 관절 (17,3))(고해상도 좌표)을 돌려준다. 없으면 None.

    점프 순간엔 몸이 예상보다 한참 위에 있을 수 있어 위쪽 거리는 덜 따지고, 대신 몸통 크기가 비슷해야 한다.
    도약하는 순간 다른 선수들과 겹치면 MediaPipe는 아무도 못 찾거나 합쳐진 사람을 내놓는데, RTMO는 사람마다 따로 찾는다."""
    from .limbs import rtmo_people

    if not torso:
        return None
    ref_t = float(np.median(torso[-15:]))
    h, w = frame.shape[:2]
    side = int(np.clip(3.2 * tall, 64, min(h, w)))
    cx, cy = pred[0], pred[1] - 0.5 * tall
    x0 = int(np.clip(cx - side / 2, 0, w - side))
    y0 = int(np.clip(cy - side / 2, 0, h - side))
    people = rtmo_people(frame[y0:y0 + side, x0:x0 + side])
    best = None
    for q in people:
        if (q[[5, 6, 11, 12], 2] < 0.3).any():
            continue
        sh, hp = q[[5, 6], :2].mean(0) + (x0, y0), q[[11, 12], :2].mean(0) + (x0, y0)
        t = float(np.linalg.norm(sh - hp))
        c = (sh + hp) / 2
        if off_guide(c[0], g, tall) or not size[0] <= t / ref_t <= size[1]:
            continue
        dv = c - pred
        up = -dv[1] if dv[1] < 0 else 0.0
        gap = float(np.hypot(dv[0], dv[1] + 0.65 * up))
        if gap <= (0.6 + 0.15 * misses) * ref_t and (best is None or gap < best[0]):
            best = (gap, c, q.copy())
    if best is None:
        return None
    q = best[2]
    q[:, :2] += (x0, y0)
    return best[1], q


# RTMO(COCO 17점) → MediaPipe 33점: 없는 점(손끝·발끝·얼굴 세부)은 가까운 관절 위치를 그대로 쓴다
_FROM_COCO = {0: 0, 1: 1, 2: 1, 3: 1, 4: 2, 5: 2, 6: 2, 7: 3, 8: 4, 9: 0, 10: 0, 11: 5, 12: 6, 13: 7, 14: 8,
              15: 9, 16: 10, 17: 9, 19: 9, 21: 9, 18: 10, 20: 10, 22: 10, 23: 11, 24: 12, 25: 13, 26: 14,
              27: 15, 28: 16, 29: 15, 31: 15, 30: 16, 32: 16}


def _coco_pose(k: np.ndarray):
    """RTMO 관절 (17,3) → MediaPipe 형식 ((33,2) 좌표, (33,) 보이는 정도)."""
    idx = [_FROM_COCO[j] for j in range(33)]
    return k[idx, :2].astype(float), k[idx, 2].astype(float)


def _past_peak(track: dict, fps: float, i: int) -> bool:
    """지금까지 따라간 자세에 뚜렷한 점프가 있고, 그 최고점에서 0.15초 넘게 지났나."""
    s0, s1 = min(track), max(track)
    pts, _, _ = _track_arrays(track, s0, s1)
    jump, peak = jump_score(smooth(pts), fps)
    return jump >= JUMP_CLEAR and i - (s0 + peak) >= 0.15 * fps


def _jump_done(track: dict, fps: float) -> bool:
    """지금까지 따라간 자세에 뚜렷한 점프가 있고, 착지까지 들어왔나."""
    if len(track) < int(fps):
        return False
    s0, s1 = min(track), max(track)
    pts, _, _ = _track_arrays(track, s0, s1)
    jump, peak = jump_score(smooth(pts), fps)
    return jump >= JUMP_CLEAR and s1 - (s0 + peak) >= 0.6 * fps


def _jump_size(track: dict, fps: float) -> float:
    s0, s1 = min(track), max(track)
    pts, _, _ = _track_arrays(track, s0, s1)
    return float(jump_score(smooth(pts), fps)[0])


def _cores(track: dict, scale: float = 1.0):
    """프레임 순서대로 (프레임들, 몸 중심(n,2), 몸통 길이(n,))."""
    fr = sorted(track)
    sh = np.array([(track[i][0][LM["l_shoulder"]] + track[i][0][LM["r_shoulder"]]) / 2 for i in fr]) * scale
    hp = np.array([(track[i][0][LM["l_hip"]] + track[i][0][LM["r_hip"]]) / 2 for i in fr]) * scale
    return fr, (sh + hp) / 2, np.linalg.norm(sh - hp, axis=1)


def _find_jumper(hi: HiFrames, track: dict, fps: float, last: int, have: float = 0.0, after: float = 1.2):
    """따라간 선수 근처에서 점프한(몸통이 끊김 없이 크게 떠오른) 사람을 여러 사람 모델(RTMO)로 찾는다.

    도약 순간 겹쳐 있던 옆 선수로 넘어가면 따라간 자세엔 점프가 없다. 그때 그 근처(가로로 몸통 2배 안,
    크기 비슷)에서 점프한 사람이 원래 선수다. 따라간 자세에 이미 있는 점프(have, 몸통 길이 비율)보다
    0.3 넘게 높이 뛴 사람만, 그리고 그 순간 이미 따라가고 있던 사람이 아닐 때만 고른다. 돌려주는 값: (가장 높이 뜬 프레임, 그때 몸 중심, 몸통 길이, 그 사람의 경로 {프레임: 몸 중심})(고해상도) 또는 None."""
    from .limbs import rtmo_people

    fr, cores, torsos = _cores(track, hi.scale)
    lvl = float(np.median(torsos))
    end = min(last, fr[-1] + int(after * fps))
    seen = []                                       # (프레임, 몸 중심, 몸통 길이)
    for f in range(fr[0], end + 1, 2):
        if not hi.has(f):
            continue
        k = min(int(np.searchsorted(fr, f, side="right")) - 1, len(fr) - 1)
        k = max(k, 0)
        c, t = cores[k], float(np.median(torsos[max(0, k - 7):k + 8]))
        frame = hi.get(f)
        h, w = frame.shape[:2]
        side = int(np.clip(12 * t, 64, min(h, w)))
        x0 = int(np.clip(c[0] - side / 2, 0, w - side))
        y0 = int(np.clip(c[1] - 1.0 * t - side / 2, 0, h - side))
        for q in rtmo_people(frame[y0:y0 + side, x0:x0 + side]):
            if (q[[5, 6, 11, 12], 2] < 0.3).any():
                continue
            sh, hp = q[[5, 6], :2].mean(0) + (x0, y0), q[[11, 12], :2].mean(0) + (x0, y0)
            tq = float(np.linalg.norm(sh - hp))
            cq = (sh + hp) / 2
            if 0.7 <= tq / t <= 1.45 and abs(cq[0] - c[0]) <= 2.0 * t:
                seen.append((f, cq, tq, c))
    # 프레임 사이로 이어 사람별 경로를 만든다(가까운 것끼리)
    paths = []
    for f, cq, tq, c in seen:
        best = None
        for p in paths:
            pf, pc = p[-1][0], p[-1][1]
            if pf < f and f - pf <= 6:
                d = float(np.linalg.norm(cq - pc))
                if d <= 0.45 * lvl * (f - pf) and (best is None or d < best[0]):
                    best = (d, p)
        if best is not None and best[1][-1][0] != f:
            best[1].append((f, cq, tq, c))
        else:
            paths.append([(f, cq, tq, c)])
    found = None
    for p in paths:
        if len(p) < 5:
            continue
        ys = np.array([e[1][1] for e in p])
        # 처음 자리(서 있을 때)가 따라간 선수 근처여야 한다
        if np.linalg.norm(p[0][1] - p[0][3]) > 1.2 * lvl:
            continue
        lows = np.maximum.accumulate(ys)            # 지금까지 가장 낮았던(화면에서 아래) 높이
        rise = lows - ys
        k = int(np.argmax(rise))
        f_top = p[k][0]
        if f_top in track and np.linalg.norm(cores[fr.index(f_top)] - p[k][1]) <= 0.4 * lvl:
            continue                                # 이미 따라가고 있는 그 사람
        if rise[k] >= max(0.9, have + 0.3) * lvl and (found is None or rise[k] > found[0]):
            found = (float(rise[k]), p[k][0], p[k][1], p[k][2], {e[0]: e[1] for e in p})
    return None if found is None else found[1:]


def _fix_jump(hi: HiFrames, track: dict, world: dict, fps: float, around: float = 0.7) -> int:
    """점프 구간(최고점 앞뒤 around초)을 여러 사람 모델(RTMO)로 한 장씩 다시 이어 본다.

    이륙·착지 순간엔 몸이 빠르게 움직여 속도로만 예상하면 옆이나 바로 아래 서 있는 선수에게 잠깐 붙는다.
    최고점(따라간 자세)의 그 선수에서 시작해 앞뒤로 속도까지 맞춰 가며 같은 사람을 잇고, 따라간 자세가
    그 사람에게서 벗어났거나 빈 장면은 RTMO 관절로 바꾼다(3D는 비워 앞뒤 값으로 메워지게). 바꾼 장면 수."""
    from .limbs import rtmo_people

    fr, cores, torsos = _cores(track, hi.scale)
    if len(fr) < fps:
        return 0
    s0, s1 = fr[0], fr[-1]
    pts, _, _ = _track_arrays(track, s0, s1)
    jump, peak = jump_score(smooth(pts), fps)
    if jump < JUMP_CLEAR:
        return 0
    top = s0 + peak
    lvl = float(np.median(torsos))
    pos = dict(zip(fr, cores))

    def people_at(f, c, t):
        if not hi.has(f):
            return []
        frame = hi.get(f)
        h, w = frame.shape[:2]
        side = int(np.clip(10 * t, 64, min(h, w)))
        x0 = int(np.clip(c[0] - side / 2, 0, w - side))
        y0 = int(np.clip(c[1] - 0.5 * t - side / 2, 0, h - side))
        out = []
        for q in rtmo_people(frame[y0:y0 + side, x0:x0 + side]):
            if (q[[5, 6, 11, 12], 2] < 0.3).any():
                continue
            q = q.copy()
            q[:, :2] += (x0, y0)
            sh, hp = q[[5, 6], :2].mean(0), q[[11, 12], :2].mean(0)
            out.append(((sh + hp) / 2, float(np.linalg.norm(sh - hp)), q))
        return out

    k = min(range(len(fr)), key=lambda j: abs(fr[j] - top))
    start = fr[k]
    seen = people_at(start, cores[k], lvl)
    near = [p for p in seen if np.linalg.norm(p[0] - cores[k]) <= 0.4 * lvl]
    if not near:
        return 0
    first = min(near, key=lambda p: np.linalg.norm(p[0] - cores[k]))
    path = {start: first}
    for step in (1, -1):
        prev, vel, f, lost = first, np.zeros(2), start + step, 0
        while abs(f - start) <= around * fps and s0 <= f <= s1 and lost <= 2:
            guess = prev[0] + vel * (lost + 1)
            cand = [p for p in people_at(f, guess, prev[1])
                    if 0.75 <= p[1] / prev[1] <= 1.33 and np.linalg.norm(p[0] - guess) <= 0.5 * prev[1] * (lost + 1)]
            if not cand:
                lost += 1
                f += step
                continue
            best = min(cand, key=lambda p: np.linalg.norm(p[0] - guess))
            vel = 0.5 * vel + 0.5 * (best[0] - prev[0]) / (lost + 1)
            path[f], prev, lost = best, best, 0
            f += step
    changed = 0
    for f, (c, t, q) in path.items():
        if f in pos and np.linalg.norm(pos[f] - c) <= 0.5 * t:
            continue                                    # 따라간 자세가 그 사람 위에 있음
        pts2, vis = _coco_pose(q)
        track[f] = (pts2 / hi.scale, vis)
        world.pop(f, None)
        changed += 1
    if changed:
        log.info("track: re-followed %d jump frames with RTMO", changed)
    return changed


def _path_at(path: dict | None, i: int):
    """띄엄띄엄 찍힌 경로에서 i 프레임의 위치(앞뒤 점 사이 직선). 경로 밖이면 None."""
    if not path:
        return None
    if i in path:
        return np.asarray(path[i], float)
    fs = sorted(path)
    k = int(np.searchsorted(fs, i))
    if k == 0 or k >= len(fs) or fs[k] - fs[k - 1] > 6:
        return None
    a, b = fs[k - 1], fs[k]
    return np.asarray(path[a], float) + (np.asarray(path[b], float) - np.asarray(path[a], float)) * (i - a) / (b - a)


def _splice(track: dict, world: dict, new: dict, new_world: dict, top: int):
    """원래 경로 앞부분 + 다시 따라간 경로(점프 포함)를, 점프 최고점(top) 전에 둘이 같은 사람을 가리키는
    마지막 자리에서 잇는다(최고점 뒤에 둘이 다시 만나는 건 둘 다 옆 선수로 넘어간 것일 수 있어 보지 않는다).
    겹치는 곳이 없으면 다시 따라간 경로만 쓴다(바로 앞까지 이어지는 원래 경로는 붙인다)."""
    fr, cores, torsos = _cores(track)
    lvl = float(np.median(torsos))
    nfr, ncores, _ = _cores(new)
    pos = dict(zip(fr, cores))
    same = [f for f, c in zip(nfr, ncores) if f <= top and f in pos and np.linalg.norm(pos[f] - c) <= 0.3 * lvl]
    cut = max(same) if same else min(nfr)
    if not same:
        nc = dict(zip(nfr, ncores))
        prev = [f for f in fr if f < cut]
        if not prev or cut - prev[-1] > 2 or np.linalg.norm(pos[prev[-1]] - nc[cut]) > 0.5 * lvl:
            return dict(new), dict(new_world)
    out = {f: v for f, v in track.items() if f < cut}
    out_w = {f: v for f, v in world.items() if f < cut}
    out.update({f: v for f, v in new.items() if f >= cut})
    out_w.update({f: v for f, v in new_world.items() if f >= cut})
    # 다시 따라간 경로가 놓친 장면(도약 직전 겹침 등)은 원래 경로가 그 사이를 자연스럽게 잇는 경우만 채운다
    nf = sorted(new)
    for f in range(cut + 1, top):
        if f in new or f not in pos:
            continue
        k = int(np.searchsorted(nf, f))
        if k == 0 or k >= len(nf):
            continue
        a, b = nf[k - 1], nf[k]
        ca, cb = dict(zip(nfr, ncores))[a], dict(zip(nfr, ncores))[b]
        guess = ca + (cb - ca) * (f - a) / (b - a)
        if np.linalg.norm(pos[f] - guess) <= 0.6 * lvl:
            out[f] = track[f]
            if f in world:
                out_w[f] = world[f]
    return out, out_w


JUMP_CLEAR = 0.25      # 몸통 길이 비율: 이만큼 뜨면 뚜렷한 점프
JUMP_SURE = 1.2        # 이보다 낮으면 근처에 더 높이 뛴 사람이 있는지 확인한다(도약 순간 옆 선수로 넘어간 경우)


def track_wide(hi: HiFrames, fps: float, start: int, xy: tuple[float, float], precise: bool = False,
               on_progress=None, window: float = 3.0, guide: dict | None = None, ahead: float = 0.0,
               jumps: bool = False, reseed: bool = True, body: tuple | None = None,
               path: dict | None = None) -> dict:
    """누른 위치(축소 좌표)의 선수를 고해상도에서 앞뒤 window초 따라가며 자세(2D·3D)를 인식한다.

    프레임마다: 예상 위치 주변에서 사람 상자를 찾고(못 찾으면 예상 위치 그대로), 그 주변을 잘라 자세를 인식한다.
    위치는 자세(어깨·엉덩이 중심)로 갱신한다. 점프 중 팔을 들거나 흐려서 상자를 놓쳐도 자세로 이어 갈 수 있다.
    돌려주는 후보(dict)는 track_from_point와 같은 형식이고, 3D 좌표(world: 프레임→(33,3))가 더 붙는다.
    guide: 후보 찾기 때 이어 둔 이 선수의 상자 경로(축소 좌표). 있으면 그 경로에서 옆으로 벗어난 사람은
    고르지 않는다(같은 색 유니폼 선수와 겹쳤다 떨어질 때 다른 선수로 넘어가지 않게).
    ahead: 앞으로 window초를 따라갔는데도 뚜렷한 점프(와 착지)가 없으면 최대 이만큼(초) 더 따라간다.
      도움닫기 시작할 때 선수를 누르면 점프가 3초 뒤에 나와 분석 구간에서 빠지곤 했다.
    jumps: 점프하는 기술(스파이크·블로킹). 선수를 놓치면 위쪽도 찾아본다(높이 뛰면 예상 위치보다 한참 위에 있다).
      다른 기술에선 끄는데, 뒤쪽에 서 있는 다른 선수(화면에선 위에 보임)로 넘어갈 수 있어서다.
      따라간 자세에 뚜렷한 점프가 없으면(도약 순간 겹친 옆 선수로 넘어간 경우) 그 근처에서 점프한 선수를
      찾아 거기서부터 다시 따라가 이어 붙인다(reseed).
    body: (몸 중심, 몸통 길이)(고해상도). 알고 있으면 처음부터 그 위치·크기로 받아들일 자세를 거른다
      (공중에 뜬 순간처럼 첫 장면 자세 인식이 어려울 때 옆 선수로 시작하지 않게).
    path: {프레임: 몸 중심}(고해상도, 띄엄띄엄). 있으면 그 사이 프레임은 이 경로로 예상 위치를 잡는다
      (빠르게 떠오르고 내려오는 동안 속도로만 예상하면 바로 아래 서 있는 선수로 넘어간다).
    """
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    det = _detector(0.2)
    n = len(hi)
    tap = np.array(xy, float) * hi.scale
    img = hi.get(start)
    boxes = []
    for side in (0.35, 0.6, 1.0):                    # 누른 점 주변에서 사람 상자 찾기
        sd = int(min(hi.h, hi.w) * side)
        x0 = int(np.clip(tap[0] - sd / 2, 0, hi.w - sd))
        y0 = int(np.clip(tap[1] - sd / 2, 0, hi.h - sd))
        boxes += _detect(det, img[y0:y0 + sd, x0:x0 + sd], x0, y0)
    boxes = _nms(boxes)

    def miss(b):
        inside = b[0] - 0.1 * b[2] <= tap[0] <= b[0] + 1.1 * b[2] and b[1] - 0.1 * b[3] <= tap[1] <= b[1] + 1.1 * b[3]
        c = np.array([b[0] + b[2] / 2, b[1] + b[3] / 2])
        return (0 if inside else 1, float(np.linalg.norm(c - tap) / b[3]))

    boxes = [b for b in boxes if miss(b)[1] < 1.0]
    if not boxes:
        raise ValueError("누른 곳에서 선수를 찾지 못했습니다. 선수가 잘 보이는 장면에서 몸 가운데를 눌러 주세요.")
    first = min(boxes, key=miss)

    opts = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(ensure_model(variant="heavy" if precise else "full"))),
        running_mode=vision.RunningMode.IMAGE, num_poses=2,
        min_pose_detection_confidence=0.3, min_pose_presence_confidence=0.3)
    core_ids = [LM["l_shoulder"], LM["r_shoulder"], LM["l_hip"], LM["r_hip"]]
    track, world = {}, {}
    ref = _hist(img, first)
    lo_i, hi_i = max(0, start - int(window * fps)), min(n - 1, start + int(window * fps))
    far_i = min(n - 1, start + int((window + ahead) * fps))
    total = hi_i - lo_i + 1

    with vision.PoseLandmarker.create_from_options(opts) as lm:
        def off_guide(x, g, tall):
            """몸 중심 x가 경로 상자에서 옆으로 벗어났나(겹쳐 있는 동안은 구분이 안 되니 가로만 본다)."""
            return g is not None and abs(x - (g[0] + g[2] / 2)) > max(0.5 * g[2], 0.2 * tall)

        torso = [] if body is None else [float(body[1])]    # 받아들인 자세의 몸통 길이(어깨 중심~엉덩이 중심) 최근 값들

        def torso_of(q):
            return float(np.linalg.norm((q[LM["l_shoulder"]] + q[LM["r_shoulder"]]) / 2
                                        - (q[LM["l_hip"]] + q[LM["r_hip"]]) / 2))

        landed = [False]    # 점프 최고점을 지났나(앞으로 따라갈 때)

        def size_range(misses, high_up=False):
            """받아들일 몸통 길이 비율(최근 값 기준). 점프하는 기술은 최고점을 지난 뒤엔 좁게 본다: 착지하면
            네트 앞에 모인 선수들과 겹치는데, 뒤쪽(카메라에서 먼) 선수는 몸통이 20~30% 작게 보여
            넓게 보면 그 선수로 넘어간다(도움닫기 땐 몸을 숙이거나 가려져 크기가 많이 흔들려 넓게 본다)."""
            if landed[0]:
                return max(0.55, 0.8 - 0.03 * misses), min(1.6, 1.25 + 0.04 * misses)
            return (0.75, 1.35) if high_up else (0.55, 1.6)

        def pose_in(frame, c, side, expect, tall, g=None, misses=0):
            """c 중심 side 크기로 잘라 자세 인식 → 예상 몸 중심(expect)에 가장 가까운 사람.

            앞을 지나가는 다른 선수로 넘어가지 않게: 한 프레임 사이에 몸통 길이보다 멀리 튀거나
            몸통 크기가 확 달라진 자세는 받지 않는다(못 찾은 동안은 허용 거리를 조금씩 넓힌다)."""
            side = int(np.clip(side, 64, min(hi.h, hi.w)))
            x0 = int(np.clip(c[0] - side / 2, 0, hi.w - side))
            y0 = int(np.clip(c[1] - side / 2, 0, hi.h - side))
            crop = frame[y0:y0 + side, x0:x0 + side]
            z = 256 / side if side < 256 else 1.0
            if z > 1:
                crop = cv2.resize(crop, None, fx=z, fy=z, interpolation=cv2.INTER_CUBIC)
            r = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                                   data=np.ascontiguousarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))))
            best = None
            for L2, L3 in zip(r.pose_landmarks or [], r.pose_world_landmarks or []):
                q = np.array([(p.x * side + x0, p.y * side + y0) for p in L2])
                cq = q[core_ids].mean(0)
                dv = cq - expect
                up = -dv[1] if dv[1] < 0 and misses and jumps else 0.0
                # 점프로 놓쳤을 때: 몸이 예상보다 위로 크게 올라가 있을 수 있다 → 위쪽 거리는 덜 따진다(대신 크기가 비슷해야)
                gap = float(np.hypot(dv[0], dv[1] + 0.65 * up))
                d = gap / tall
                if off_guide(cq[0], g, tall):
                    continue
                if torso:
                    ref_t = float(np.median(torso[-15:]))
                    tq = torso_of(q)
                    lo_r, hi_r = size_range(misses, up > 0.6 * ref_t)
                    if gap > (0.6 + 0.15 * misses) * ref_t or not lo_r <= tq / ref_t <= hi_r:
                        continue
                if d < 0.5 and (best is None or d < best[0]):
                    best = (d, q, np.array([p.visibility or 0.0 for p in L2]), np.array([(p.x, p.y, p.z) for p in L3]))
            return best

        for step in (1, -1):
            box = np.array(first[:4], float)
            core = box[:2] + box[2:] * (0.5, 0.45) if body is None else np.array(body[0], float)  # 몸 중심(어깨·엉덩이) 예상
            tall, vel, misses = box[3], np.zeros(2), 0
            i = start if step == 1 else start - 1
            end_i = hi_i
            landed[0] = step == 1 and jumps and body is not None     # 최고점에서 다시 따라갈 땐 앞쪽은 이미 내려오는 중
            while lo_i <= i and hi.has(i) and misses <= int((1.0 if jumps else 0.5) * fps):
                if i > end_i:
                    if step != 1 or i > far_i or _jump_done(track, fps):
                        break
                    end_i = i + int(0.3 * fps)          # 점프가 아직 없으면 조금씩 더 따라간다
                    total += int(0.3 * fps)
                if step == 1 and jumps and not landed[0] and len(track) > fps and (i - start) % 3 == 0:
                    landed[0] = _past_peak(track, fps, i)
                frame = hi.get(i)
                pred = core + vel
                on_path = _path_at(path, i)
                if on_path is not None:
                    pred = on_path
                g = guide_box(guide, i, hi.scale)
                if g is not None and off_guide(pred[0], g, tall):     # 예상이 경로에서 벗어났으면 경로 쪽으로 되돌린다
                    pred = np.array([g[0] + g[2] / 2, pred[1]])
                    vel = np.zeros(2)
                # 1) 예상 위치 주변 사람 상자
                sd = int(np.clip(3.0 * tall, 0.2 * min(hi.h, hi.w), min(hi.h, hi.w)))
                x0 = int(np.clip(pred[0] - sd / 2, 0, hi.w - sd))
                y0 = int(np.clip(pred[1] - sd / 2, 0, hi.h - sd))
                bbest = None
                for b in _detect(det, frame[y0:y0 + sd, x0:x0 + sd], x0, y0):
                    cb = np.array([b[0] + b[2] / 2, b[1] + b[3] * 0.45])
                    if off_guide(cb[0], g, tall):
                        continue
                    grow = abs(np.log(b[3] / tall))
                    hb = _hist(frame, b)
                    color = cv2.compareHist(ref, hb, cv2.HISTCMP_BHATTACHARYYA) if ref is not None and hb is not None else 0.3
                    cost = np.linalg.norm(cb - pred) / tall + 0.7 * grow + 1.2 * color
                    if grow < 0.6 and color < 0.65 and cost < 1.1 and (bbest is None or cost < bbest[0]):
                        bbest = (cost, b)
                # 2) 자세: 상자가 있으면 상자 주변, 없으면 예상 위치 주변(조금 크게)
                tries = []
                if bbest:
                    b = bbest[1]
                    tries.append(((b[0] + b[2] / 2, b[1] + b[3] / 2), 1.35 * max(b[2], b[3])))
                # 못 찾으면 크기·위치를 바꿔 다시(점프 중엔 몸이 위로 올라가 있음)
                tries += [(pred - (0, 0.1 * tall), 1.9 * tall), (pred - (0, 0.35 * tall), 1.6 * tall),
                          (pred, 2.6 * tall)]
                if misses and jumps:        # 놓쳤으면 위쪽도 본다(높이 뛰면 몸이 예상 위치보다 한참 위에 있다)
                    tries += [(pred - (0, 0.7 * tall), 1.8 * tall), (pred - (0, 1.1 * tall), 2.0 * tall)]
                got = None
                for c_try, side_try in tries:
                    got = pose_in(frame, c_try, side_try, pred, tall, g, misses)
                    if got:
                        break
                if got:
                    _, q, vis, w3 = got
                    c = q[core_ids].mean(0)
                    vel = 0.5 * vel + 0.5 * (c - core) if (i - step) in track else vel
                    core, misses = c, 0
                    torso.append(torso_of(q))
                    if bbest:
                        tall = 0.8 * tall + 0.2 * bbest[1][3]
                    track[i], world[i] = (q / hi.scale, vis), w3
                else:
                    seen = _rtmo_body(frame, pred, tall, torso, misses, g, off_guide, size_range(misses)) if jumps else None
                    if seen is not None:
                        # 자세 인식은 못 했지만(겹침·흐림·공중에서 흔들림) 여러 사람 모델로 그 선수를 찾음 →
                        # 그 관절을 이 장면 자세로 쓴다(3D는 없음: 앞뒤 값으로 메워진다)
                        c, k = seen
                        vel = 0.5 * vel + 0.5 * (c - core)
                        core = c
                        q, vis = _coco_pose(k)
                        torso.append(torso_of(q))
                        track[i] = (q / hi.scale, vis)
                    else:
                        vel *= 0.8
                        core = pred
                    misses += 1
                i += step
                if on_progress and len(track) % 10 == 0:
                    on_progress(min(1.0, len(track) / total))
    _drop_switches(track, world, start, fps=fps, jumps=jumps)
    if len(track) < max(8, int(0.4 * fps)):
        raise ValueError("선수 자세를 충분히 인식하지 못했습니다. 선수가 더 크게 보이는 영상으로 시도해 주세요.")
    size = _jump_size(track, fps) if jumps and reseed else 0.0
    if jumps and reseed and size < JUMP_SURE:
        seed = _find_jumper(hi, track, fps, far_i, size)
        if seed is not None:
            f, c, t, way = seed
            log.info("track: no jump; re-tracking the player who jumps at frame %d", f)
            try:
                again = track_wide(hi, fps, f, tuple(c / hi.scale), precise, None,
                                   window=max(window, (f - min(track)) / fps + 0.2), guide=guide,
                                   jumps=True, reseed=False, body=(c, t), path=way)
                if _jump_size(again["track"], fps) > size:     # 다시 따라간 쪽에 더 뚜렷한 점프가 있을 때만
                    track, world = _splice(track, world, again["track"], again["world"], f)
            except ValueError:
                pass
    if jumps and reseed:
        _fix_jump(hi, track, world, fps)
    s0, s1 = min(track), max(track)
    pts, _, _ = _track_arrays(track, s0, s1)
    jump, peak = jump_score(smooth(pts), fps)
    return dict(track=track, s0=s0, s1=s1, peak=s0 + peak, jump=jump, world=world)


def _drop_switches(track: dict, world: dict, start: int, step_ratio: float = 0.16, per_frame: float = 0.02,
                   fps: float = 30.0, jumps: bool = False):
    """다른 선수가 앞을 지나가며 그 선수를 따라간 구간을 뺀다.

    한 사람의 몸통 길이(어깨 중심~엉덩이 중심)는 다가오거나 멀어져도 프레임마다 조금씩만 변한다.
    1~2프레임 사이에 16% 넘게 바뀌면 다른 사람으로 넘어간 것으로 보고 그 자리에서 구간을 나눈다.
    처음 누른 장면(start)이 든 구간에서 바깥쪽으로 가며, 남긴 구간 끝과 크기가 이어지지 않는 구간은 버린다
    (떨어진 프레임 수만큼은 크기가 변했을 수 있으니 조금씩 더 봐준다).
    지금까지 남긴 것보다 긴 구간은 크기 차이가 35% 넘을 때만 버린다.
    jumps(스파이크·블로킹): 도약 직전 몸을 숙이면 몸통이 20% 넘게 짧아 보인다. 경계 너머 1.2초 안에
    몸이 끊김 없이 크게 떠오르면(점프) 같은 선수로 보고 그 점프가 끝날 때까지 남긴다."""
    fr = sorted(track)
    if len(fr) < 6:
        return
    ts = np.array([np.linalg.norm((track[i][0][LM["l_shoulder"]] + track[i][0][LM["r_shoulder"]]) / 2
                                  - (track[i][0][LM["l_hip"]] + track[i][0][LM["r_hip"]]) / 2) for i in fr])
    # 한 프레임짜리 튐(자세 오인식)은 경계로 보지 않게 3프레임 중앙값으로 본다
    med = np.array([np.median(ts[max(0, k - 1):k + 2]) for k in range(len(ts))])
    cand = []
    for k in range(1, len(fr)):
        before = np.median(med[max(0, k - 3):k])
        after = np.median(med[k:k + 3])
        if fr[k] - fr[k - 1] <= 2 and before > 0 and abs(np.log(after / before)) > np.log(1 + step_ratio):
            cand.append(k)
    # 붙어 있는 후보들 중 실제로 크기가 바뀐 자리(앞뒤 평균 차이가 가장 큰 곳) 하나만 경계로
    cuts = [0]
    for k in cand:
        def jump(k):
            return abs(np.log(np.mean(ts[k:k + 3]) / max(np.mean(ts[max(0, k - 3):k]), 1e-6)))
        if len(cuts) > 1 and k - cuts[-1] <= 3:
            if jump(k) > jump(cuts[-1]):
                cuts[-1] = k
        else:
            cuts.append(k)
    if len(cuts) == 1:
        return
    cuts.append(len(fr))
    segs = [(cuts[j], cuts[j + 1]) for j in range(len(cuts) - 1)]
    home = next((j for j, (a, b) in enumerate(segs) if fr[a] <= start <= fr[b - 1]),
                min(range(len(segs)), key=lambda j: min(abs(fr[segs[j][0]] - start), abs(fr[segs[j][1] - 1] - start))))
    keep = {home}
    cores = np.array([track[i][0][[LM["l_shoulder"], LM["r_shoulder"], LM["l_hip"], LM["r_hip"]]].mean(0) for i in fr])

    def jump_beyond(edge_k, near_k, direction, lvl):
        """경계(edge_k → near_k) 너머 1.2초 안에 몸이 끊김 없이 몸통 길이의 0.8배 넘게 떠오르나.
        떠오르면 그 점프가 끝나는(다시 내려온) 자리의 인덱스, 아니면 None."""
        if not jumps:
            return None
        base = cores[edge_k, 1]
        k, top, top_k = edge_k, 0.0, None
        while 0 <= k + direction < len(fr) and abs(fr[k + direction] - fr[edge_k]) <= 1.2 * fps:
            nk = k + direction
            if np.linalg.norm(cores[nk] - cores[k]) > 0.7 * lvl * abs(fr[nk] - fr[k]):
                break                                   # 순간이동: 다른 사람으로 넘어감
            rise = base - cores[nk, 1]
            if rise > top:
                top, top_k = rise, nk
            k = nk
        if top < 0.8 * lvl:
            return None
        while 0 <= k + direction < len(fr) and cores[k, 1] < base - 0.3 * lvl:
            k += direction                              # 착지까지
        return k

    for direction in (1, -1):
        a, b = segs[home]
        edge_k = b - 1 if direction == 1 else a          # 남긴 구간의 바깥쪽 끝
        j = home + direction
        while 0 <= j < len(segs):
            a2, b2 = segs[j]
            near_k = a2 if direction == 1 else b2 - 1
            # 경계 바로 옆 3프레임의 크기(남긴 구간은 안쪽으로, 새 구간도 안쪽으로)
            lvl_keep = np.median(med[edge_k:edge_k + 5] if direction == -1 else med[max(edge_k - 4, 0):edge_k + 1])
            lvl_new = np.median(med[near_k:near_k + 5] if direction == 1 else med[max(near_k - 4, 0):near_k + 1])
            tol = np.log(1 + step_ratio) + per_frame * abs(fr[near_k] - fr[edge_k])
            diff = abs(np.log(lvl_new / lvl_keep))
            kept_len = sum(segs[q][1] - segs[q][0] for q in keep)
            # 웅크렸다(몸통 70%쯤) 펴며 뛰면 크기가 40% 넘게 변한다: 끊김 없이 크게 떠오르면 그래도 같은 선수
            land = jump_beyond(edge_k, near_k, direction, lvl_keep) if diff <= np.log(1.6) else None
            if land is not None:
                while 0 <= j < len(segs) and (segs[j][0] <= land if direction == 1 else segs[j][1] - 1 >= land):
                    keep.add(j)
                    a2, b2 = segs[j]
                    j += direction
                edge_k = b2 - 1 if direction == 1 else a2
                continue
            # 다른 선수가 앞을 지나가는 건 잠깐이다: 크기 차이가 아주 크지 않으면(35% 미만)
            # 지금까지 남긴 것보다 긴 구간은 버리지 않는다(팔을 드는 동작 등으로 몸통 길이가 흔들린 것)
            if diff <= tol or (diff <= np.log(1.35) and b2 - a2 > kept_len):
                keep.add(j)
                edge_k = b2 - 1 if direction == 1 else a2
            j += direction
    for j, (a, b) in enumerate(segs):
        if j not in keep:
            for k in range(a, b):
                track.pop(fr[k], None)
                world.pop(fr[k], None)
    log.info("track: dropped %d frames where another player was followed",
             sum(b - a for j, (a, b) in enumerate(segs) if j not in keep))


def world_for(cand: dict, seq) -> np.ndarray | None:
    """후보의 3D 좌표를 분석 구간(seq)에 맞춰 (n, 33, 3)으로. 없으면 None."""
    world = cand.get("world")
    if not world:
        return None
    out = np.full((len(seq), 33, 3), np.nan)
    det = getattr(seq, "detected", None)
    for i in range(len(seq)):
        # 2D 자세가 튀어서 뺀 프레임은 3D도 그 프레임 것이 엉망이라 쓰지 않는다(빈칸은 나중에 메워짐)
        if seq.offset + i in world and (det is None or det[i]):
            out[i] = world[seq.offset + i]
    return out
