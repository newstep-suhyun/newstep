"""겹친 선수 팔다리 바로잡기.

자세 인식기(MediaPipe)는 한 사람만 그린다. 그런데 같은 유니폼의 두 선수가 겹치면(스파이커 앞을 세터가 지나가는 등)
몸통은 분석하는 선수, 다리는 옆 선수인 '합쳐진 사람'을 내놓곤 한다. 뼈 길이는 그럴듯해서 길이로는 못 걸러낸다.

여러 사람을 따로 찾도록 만든 모델(RTMO, 사람마다 관절 17개)로 같은 장면을 한 번 더 보고,
- 분석하는 선수(몸통이 맞는 사람)의 같은 관절과 가까우면 → 믿는다
- 다른 사람의 관절 위에 있으면 → 빼앗긴 것: RTMO가 그 선수의 관절을 확실히 찾았으면 그 위치로 바꾸고, 아니면 숨긴다
숨긴 관절은 영상·사진에 그리지 않고, 수치 계산용으로는 앞뒤 믿을 만한 장면에서 이어 메운다.
모델 파일이 없으면 아무것도 하지 않는다(원래대로)."""
from __future__ import annotations

import hashlib
import io
import os
import urllib.request
import zipfile
from dataclasses import replace
from pathlib import Path

import numpy as np

from .pose import DEFAULT_MODEL_DIR, LM, PoseSequence, smooth

RTMO_FILE = "rtmo_m_body7_640.onnx"
# 공식 배포본(OpenMMLab, rtmlib가 쓰는 것)과, 그게 안 될 때 쓰는 같은 모델의 사본(해시로 확인)
RTMO_ZIP = ("https://download.openmmlab.com/mmpose/v1/projects/rtmo/onnx_sdk/"
            "rtmo-m_16xb16-600e_body7-640x640-39e78cc4_20231211.zip")
RTMO_MIRROR = "https://github.com/namas191297/rtmo-ort/releases/download/v0.1.0/rtmo_m_640x640_body7.onnx"
RTMO_MIRROR_SHA256 = "dbc092ec789e5755ac0320b90f741c928d70946d7481f91e701dc5bc142a9126"
SIZE = 640

# COCO 관절 번호(RTMO) → MediaPipe 이름. 몸통(어깨·엉덩이)은 같은 사람 찾기에, 팔다리는 확인에 쓴다
COCO = {5: "l_shoulder", 6: "r_shoulder", 7: "l_elbow", 8: "r_elbow", 9: "l_wrist", 10: "r_wrist",
        11: "l_hip", 12: "r_hip", 13: "l_knee", 14: "r_knee", 15: "l_ankle", 16: "r_ankle"}
NAME_TO_COCO = {v: k for k, v in COCO.items()}
TORSO = ["l_shoulder", "r_shoulder", "l_hip", "r_hip"]
LIMBS = ["l_elbow", "r_elbow", "l_wrist", "r_wrist", "l_knee", "r_knee", "l_ankle", "r_ankle"]
# 손목·발목을 옮기거나 숨기면 따라가는 끝점들
# (MediaPipe 번호: 새끼·검지·엄지 손가락, 뒤꿈치·발끝)
FOLLOW = {"l_wrist": [17, 19, 21], "r_wrist": [18, 20, 22], "l_ankle": [29, 31], "r_ankle": [30, 32]}

NEAR = 0.35        # 몸통 길이 비율: 이만큼 가까우면 같은 관절
MATCH = 0.5        # 몸통 4점 평균 거리가 이보다 작아야 같은 사람
SURE = 0.5         # RTMO 관절 점수가 이 이상이면 그 위치로 바꾼다(아니면 숨김)
SEEN = 0.3         # 이 점수 미만인 RTMO 관절은 없는 것으로 본다
MIRROR_GAP = 0.25  # 좌우를 반대로 맞췄을 때 이만큼 더 멀어야 '분명히' 바뀐 것으로 센다
_session = None


# MediaPipe 33점의 좌우 짝을 맞바꾸는 순서(코 0은 그대로)
MP_FLIP = np.array([0, 4, 5, 6, 1, 2, 3, 8, 7, 10, 9, 12, 11, 14, 13, 16, 15, 18, 17, 20, 19, 22, 21,
                    24, 23, 26, 25, 28, 27, 30, 29, 32, 31])


def _swap(name: str) -> str:
    return ("r_" + name[2:]) if name.startswith("l_") else ("l_" + name[2:])


def ensure_rtmo(model_dir: Path = DEFAULT_MODEL_DIR, download: bool = True) -> Path | None:
    """RTMO 모델 파일 경로(없으면 받아 둔다). 받을 수 없으면 None."""
    path = Path(model_dir) / RTMO_FILE
    if path.exists():
        return path
    if not download or os.environ.get("VOLLEYCOACH_NO_RTMO"):
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    data = None
    try:
        with urllib.request.urlopen(RTMO_ZIP, timeout=120) as r:
            z = zipfile.ZipFile(io.BytesIO(r.read()))
        name = next(n for n in z.namelist() if n.endswith(".onnx"))
        data = z.read(name)
    except Exception as e:
        print(f"RTMO 공식 모델 받기 실패({type(e).__name__}: {e}), 사본으로 시도", flush=True)
    if data is None:
        try:
            with urllib.request.urlopen(RTMO_MIRROR, timeout=120) as r:
                data = r.read()
            if hashlib.sha256(data).hexdigest() != RTMO_MIRROR_SHA256:
                print("RTMO 사본 해시가 달라 쓰지 않습니다", flush=True)
                data = None
        except Exception as e:
            print(f"RTMO 모델 받기 실패({type(e).__name__}: {e})", flush=True)
    if not data:
        return None
    tmp = path.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.rename(path)
    return path


def _model():
    global _session
    if _session is None:
        path = ensure_rtmo()
        if path is None:
            _session = False
        else:
            import onnxruntime as ort
            _session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    return _session or None


def _nms(boxes: np.ndarray, scores: np.ndarray, thr: float = 0.45) -> list[int]:
    order = list(np.argsort(-scores))
    keep = []
    while order:
        i = order.pop(0)
        keep.append(i)
        rest = []
        for j in order:
            x0, y0 = max(boxes[i, 0], boxes[j, 0]), max(boxes[i, 1], boxes[j, 1])
            x1, y1 = min(boxes[i, 2], boxes[j, 2]), min(boxes[i, 3], boxes[j, 3])
            inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
            a = (boxes[i, 2] - boxes[i, 0]) * (boxes[i, 3] - boxes[i, 1])
            b = (boxes[j, 2] - boxes[j, 0]) * (boxes[j, 3] - boxes[j, 1])
            if inter / max(a + b - inter, 1e-6) < thr:
                rest.append(j)
        order = rest
    return keep


def rtmo_people(img: np.ndarray, score: float = 0.3) -> np.ndarray:
    """이미지 속 사람들의 관절 (N, 17, 3): x, y, 점수. 모델이 없으면 빈 배열."""
    import cv2

    sess = _model()
    if sess is None:
        return np.zeros((0, 17, 3))
    h, w = img.shape[:2]
    r = min(SIZE / h, SIZE / w)
    pad = np.full((SIZE, SIZE, 3), 114, np.uint8)
    rs = cv2.resize(img, (max(1, int(w * r)), max(1, int(h * r))))
    pad[:rs.shape[0], :rs.shape[1]] = rs
    dets, kpts = sess.run(None, {"input": pad.transpose(2, 0, 1)[None].astype(np.float32)})
    dets, kpts = dets[0], kpts[0]
    ok = dets[:, 4] > score
    dets, kpts = dets[ok], kpts[ok]
    if not len(dets):
        return np.zeros((0, 17, 3))
    keep = _nms(dets[:, :4], dets[:, 4])
    out = kpts[keep].astype(float)
    out[:, :, :2] /= r
    return out


def _torso_len(p: np.ndarray) -> float:
    sh = (p[LM["l_shoulder"]] + p[LM["r_shoulder"]]) / 2
    hip = (p[LM["l_hip"]] + p[LM["r_hip"]]) / 2
    return float(np.linalg.norm(sh - hip))


def _match(p: np.ndarray, people: np.ndarray):
    """분석하는 선수 = 몸통 4점이 가장 가까운 RTMO 사람(좌우가 바뀌어 나온 경우도 본다).

    돌려주는 것: (몸통 대비 거리, 사람 번호, 좌우 바뀜 여부, 좌우를 반대로 했을 때 거리) 또는 None."""
    T = _torso_len(p)
    if T < 4:
        return None
    best, dist = None, {}
    for k, q in enumerate(people):
        for sw in (False, True):
            ds = []
            for n in TORSO:
                c = NAME_TO_COCO[_swap(n) if sw else n]
                if q[c, 2] >= SEEN:
                    ds.append(np.linalg.norm(p[LM[n]] - q[c, :2]))
            if len(ds) >= 3:
                d = float(np.mean(ds)) / T
                dist[(k, sw)] = d
                if best is None or d < best[0]:
                    best = (d, k, sw)
    if best is None:
        return None
    d, k, sw = best
    return d, k, sw, dist.get((k, not sw), np.inf)


def check_frame(p: np.ndarray, people: np.ndarray, fill: bool = False) -> tuple[dict[str, np.ndarray], set[str]]:
    """한 장면: MediaPipe 관절 p (33, 2)와 RTMO 사람들 (N, 17, 3) → (바꿀 관절 {이름: 위치}, 숨길 관절).

    다리(무릎·발목): 두 모델이 다르게 보면, RTMO가 그 선수의 관절을 확실히 찾았을 때 RTMO를 믿는다.
      겹친 장면에서 MediaPipe는 옆 사람 다리를 이어 붙이거나 다리 둘을 엉뚱하게 섞는데, RTMO는 사람마다 따로 찾는다.
    팔(팔꿈치·손목): 같은 쪽 팔꿈치·손목을 RTMO가 둘 다 확실히 찾았으면 RTMO를 믿는다. 그렇지 않으면
      다른 사람 관절 위에 있을 때만 바꾸거나 숨긴다(때리는 팔 수치에 쓰여 조심한다).
    fill=True(MediaPipe가 놓친 장면, 앞뒤로 메운 값): RTMO가 확실히 찾은 관절은 모두 RTMO 값으로."""
    T = _torso_len(p)
    if T < 4 or not len(people):
        return {}, set()
    best = _match(p, people)
    if best is None or best[0] > (0.7 if fill else MATCH):
        return {}, set()
    _, me, sw, _ = best
    own = people[me]
    move, hide = {}, set()
    if fill:
        for n in TORSO + LIMBS:
            c = NAME_TO_COCO[_swap(n) if sw else n]
            if own[c, 2] >= SURE:
                move[n] = own[c, :2].copy()
        return move, hide
    own_mid = own[[5, 6, 11, 12], :2].mean(0)
    others = [q for k, q in enumerate(people)
              if k != me and np.linalg.norm(q[[5, 6, 11, 12], :2].mean(0) - own_mid) > 0.5 * T]
    for n in LIMBS:
        pj = p[LM[n]]
        c = NAME_TO_COCO[_swap(n) if sw else n]
        pair = (c, NAME_TO_COCO[_swap(COCO[c])])          # 그 선수의 같은 종류 관절(좌우 둘 다)
        d_own = min((np.linalg.norm(pj - own[cc, :2]) / T for cc in pair if own[cc, 2] >= SEEN), default=np.inf)
        leg = n.endswith(("knee", "ankle"))
        if not leg and own[c, 2] >= SURE and np.linalg.norm(pj - own[c, :2]) / T > NEAR:
            # 팔: 같은 쪽 팔꿈치·손목을 RTMO가 둘 다 확실히 찾았는데 MediaPipe와 다르면 RTMO를 믿는다.
            # 머리 위로 빠르게 휘두르는 팔은 흐려져 MediaPipe가 어깨 근처에 뭉쳐 찍는데(타점 팔꿈치가
            # 굽은 것처럼 나옴), 그 위치가 반대쪽 팔 근처라 '그 선수 관절 근처'로 통과돼 버렸다.
            side = n.split("_")[0]
            pair_ok = all(own[NAME_TO_COCO[_swap(f"{side}_{j}") if sw else f"{side}_{j}"], 2] >= SURE
                          for j in ("elbow", "wrist"))
            if pair_ok:
                move[n] = own[c, :2].copy()
                continue
        if d_own <= NEAR:
            continue
        d_other = min((np.linalg.norm(pj - q[cc, :2]) / T for q in others for cc in pair if q[cc, 2] >= SEEN),
                      default=np.inf)
        stolen = d_other <= NEAR and d_other < d_own
        if (leg or stolen) and own[c, 2] >= SURE:
            move[n] = own[c, :2].copy()
        elif stolen:
            hide.add(n)
    return move, hide


def _crop_box(p: np.ndarray, w: int, h: int) -> tuple[int, int, int, int] | None:
    T = _torso_len(p)
    if T < 4:
        return None
    mid = p[[LM[n] for n in TORSO]].mean(0)
    span = np.ptp(p[[LM[n] for n in TORSO + LIMBS]], axis=0).max()
    half = max(2.6 * T, 0.65 * span)          # 옆에 겹친 사람도 통째로 들어오게 넉넉히
    x0, y0 = int(max(0, mid[0] - half)), int(max(0, mid[1] - 1.2 * half))
    x1, y1 = int(min(w, mid[0] + half)), int(min(h, mid[1] + 1.2 * half))
    if x1 - x0 < 16 or y1 - y0 < 16:
        return None
    return x0, y0, x1, y1


def _rtmo_in(img: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    """선수 주변(box)만 잘라 RTMO로 보고, 관절 좌표를 전체 이미지 좌표로 돌려준다."""
    x0, y0, x1, y1 = box
    people = rtmo_people(img[y0:y1, x0:x1])
    if len(people):
        people[:, :, 0] += x0
        people[:, :, 1] += y0
    return people


def _fill(raw: np.ndarray, good: np.ndarray) -> np.ndarray:
    """관절마다 믿을 만한 장면(good[:, j])의 값으로 나머지 장면을 선형 보간."""
    out = raw.copy()
    idx = np.arange(len(raw))
    for j in range(raw.shape[1]):
        g = np.flatnonzero(good[:, j])
        if 0 < len(g) < len(raw):
            for d in range(2):
                out[:, j, d] = np.interp(idx, g, raw[g, j, d])
    return out


def fix_limbs(seq: PoseSequence, frame_at, detect=None, on_progress=None) -> tuple[PoseSequence, dict]:
    """seq의 장면마다 겹친 선수에게 빼앗긴 팔다리를 바로잡는다.

    frame_at(i) → (이미지, 배율): seq i번째 장면 이미지와 seq 좌표 → 이미지 픽셀 배율.
    detect(이미지, 자를 상자) → (N, 17, 3) 이미지 좌표: 테스트용으로 바꿔 끼울 수 있다(기본 RTMO).
    MediaPipe가 놓쳐 앞뒤로 메운 장면도 RTMO로 다시 본다(그 선수가 확실히 보이면 그 값으로).
    돌려주는 것: (새 시퀀스, {"checked": 본 장면, "moved": 바꾼 관절, "filled": 놓친 장면에 채운 관절, "hidden": 숨긴 관절})."""
    detect = detect or _rtmo_in
    raw = seq.raw if seq.raw is not None else seq.points
    raw = raw.astype(float).copy()
    n = len(seq)
    good = np.repeat(seq.detected[:, None], raw.shape[1], axis=1)
    hidden = np.zeros(good.shape, dtype=bool)
    info = {"checked": 0, "moved": 0, "filled": 0, "hidden": 0, "flipped": 0, "mirrored": False}
    votes = [0, 0]                                 # RTMO와 좌우가 [같은, 반대인] 장면 수
    if detect is _rtmo_in and _model() is None:
        return seq, dict(info, skipped="no_model")
    seen = []                                      # (장면, 배율, RTMO 사람들)
    for i in range(n):
        if on_progress and i % 10 == 0:
            on_progress(i / max(1, n))
        got = frame_at(i)
        if got is None or got[0] is None:
            continue
        img, s = got
        p = raw[i] * s
        box = _crop_box(p, img.shape[1], img.shape[0])
        if box is None:
            continue
        people = detect(img, box)
        info["checked"] += 1
        if not len(people):
            continue
        seen.append((i, s, people))
        m = _match(p, people)
        if seq.detected[i] and m is not None and m[0] <= MATCH and m[3] - m[0] >= MIRROR_GAP:
            votes[int(m[2])] += 1
    # 분명한 장면 대부분이 한쪽이면 그 좌우 관계를 애매한 장면에도 쓴다
    lean = True if votes[1] >= 5 and votes[1] >= 3 * votes[0] else \
        False if votes[0] >= 5 and votes[0] >= 3 * votes[1] else None
    vis = seq.visibility.copy()
    for i, s, people in seen:
        missed = not seq.detected[i]
        if lean is not None and not missed:
            # 뒤에서 찍으면 MediaPipe가 점프 중 몇 장면만 앞뒤를 헷갈려 왼쪽·오른쪽을 통째로 바꿔 붙인다
            # (몸이 옆으로 서 몸통이 좁아 보일 때). RTMO는 장면마다 일정해서, 영상 대부분과 반대로 나온
            # 장면은 MediaPipe 좌우를 뒤집어 맞춘다. 그대로 두면 타점에서 때리는 팔 이름과 각도가 엉킨다.
            m = _match(raw[i] * s, people)
            if m is not None and m[0] <= MATCH and m[2] != lean:
                raw[i], vis[i] = raw[i][MP_FLIP], vis[i][MP_FLIP]
                info["flipped"] += 1
        move, hide = check_frame(raw[i] * s, people, fill=missed)
        for name, xy in move.items():
            new = xy / s
            delta = new - raw[i, LM[name]]
            raw[i, LM[name]] = new
            good[i, LM[name]] = True
            for f in FOLLOW.get(name, []):
                raw[i, f] += delta
                good[i, f] = good[i, f] or missed
            info["filled" if missed else "moved"] += 1
        for name in hide:
            for f in [LM[name]] + FOLLOW.get(name, []):
                good[i, f] = False
                hidden[i, f] = True
            info["hidden"] += 1
    # 뒤에서 찍으면 MediaPipe가 앞뒤를 헷갈려 왼쪽·오른쪽 이름을 통째로 바꿔 붙이곤 한다. RTMO가 대부분의
    # 장면에서 분명히 반대로 보면 '때리는 팔' 이름을 뒤집어 보여 줄 수 있게 알린다(좌표는 그대로).
    info["mirrored"] = lean is True
    info["votes"] = votes
    if not (info["moved"] or info["filled"] or info["hidden"] or info["flipped"]):
        return seq, info
    raw = _fill(raw, good)
    return replace(seq, points=smooth(raw), raw=raw, hidden=hidden, visibility=vis), info
