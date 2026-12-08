"""옆이 아닌 방향(뒤·앞·대각선)에서 찍은 영상을 위한 3D 자세 보정.

MediaPipe는 2D 화면 좌표와 함께 몸 중심 기준 3D 좌표(world landmarks, 미터)를 추정한다. 뒤에서 찍으면 화면 속
무릎·팔꿈치 각도는 원근 때문에 실제보다 펴져 보이지만, 3D 좌표는 방향과 관계없이 실제 굽힘에 가깝다.
여기서는 3D 자세를 몸 옆에서 보는 방향으로 돌려 '가상 측면 영상'을 만든다. 위치(점프·이동)는 실제 화면의
엉덩이 위치를 그대로 쓰므로 점프 높이·타이밍은 그대로 측정된다. 3D 추정은 ±10~15° 정도 오차가 있어 결과에
'3D 추정'이라고 표시한다.
"""

from __future__ import annotations

from dataclasses import replace

import cv2
import numpy as np

from .pose import LM, MP_FLIP, PoseSequence, ensure_model

L_HIP, R_HIP, L_SH, R_SH = LM["l_hip"], LM["r_hip"], LM["l_shoulder"], LM["r_shoulder"]


def world_landmarks(frames: list[np.ndarray], seq: PoseSequence, precise: bool = False, on_progress=None) -> np.ndarray:
    """분석하는 선수 주변을 잘라 크게 다시 인식해 프레임별 3D 좌표 (n, 33, 3)를 구한다. 못 구한 프레임은 NaN."""
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    n = len(seq)
    h, w = frames[seq.offset].shape[:2]      # 앞부분이 비어 있는(None) 프레임 목록도 받는다
    out = np.full((n, 33, 3), np.nan)
    opts = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(ensure_model(variant="heavy" if precise else "full"))),
        running_mode=vision.RunningMode.IMAGE, num_poses=2,
        min_pose_detection_confidence=0.3, min_pose_presence_confidence=0.3)
    core = [L_SH, R_SH, L_HIP, R_HIP]
    with vision.PoseLandmarker.create_from_options(opts) as lm:
        for i in range(n):
            pts = seq.points[i]
            lo, hi = pts.min(0), pts.max(0)
            size = float(max(hi - lo))
            side = int(min(max(size * 1.5, 64), min(h, w)))
            c = (lo + hi) / 2
            x0 = int(np.clip(c[0] - side / 2, 0, w - side))
            y0 = int(np.clip(c[1] - side / 2, 0, h - side))
            crop = frames[seq.offset + i][y0:y0 + side, x0:x0 + side]
            k = 256 / side if side < 256 else 1.0           # 작은 선수는 키워서 인식
            if k > 1:
                crop = cv2.resize(crop, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
            r = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                                   data=np.ascontiguousarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))))
            best = None
            for L2, L3 in zip(r.pose_landmarks or [], r.pose_world_landmarks or []):
                q = np.array([(p.x * side + x0, p.y * side + y0) for p in L2])
                d = float(np.linalg.norm(q[core].mean(0) - pts[core].mean(0)))
                if best is None or d < best[0]:
                    best = (d, np.array([(p.x, p.y, p.z) for p in L3]))
            if best and best[0] < 0.3 * size:              # 같은 선수일 때만
                out[i] = best[1]
            if on_progress and i % 10 == 0:
                on_progress(i / n)
    return out


LR_CLEAR = 0.3      # 화면에서 어깨·엉덩이 좌우 폭이 몸통 길이의 이만큼 넘으면 좌우가 분명하다
LR_SURE = 0.15      # 3D에서 좌우 폭이 이만큼(미터) 넘으면 3D 쪽 좌우도 분명하다


def align_world(seq: PoseSequence, world: np.ndarray) -> tuple[np.ndarray, int]:
    """3D 좌표에서 왼쪽·오른쪽 이름이 뒤바뀐 장면을 화면(2D) 기준으로 되돌린다. (고친 3D, 뒤집은 장면 수)

    MediaPipe 3D는 점프 중 몇 장면만 앞뒤를 헷갈려 좌우 이름을 통째로 바꿔 붙인다. 2D는 RTMO로 이미
    바로잡았고(limbs.fix_limbs), MediaPipe 3D의 x축은 화면 가로와 같은 방향이라, 몸이 옆으로 서지 않아
    두 쪽 모두 좌우가 분명한 장면에서 방향이 반대면 3D 쪽을 뒤집는다. 그대로 두면 가상 측면 영상에서
    양팔·양다리가 섞여 때리는 팔 지표가 엉뚱하게 나온다."""
    raw = seq.raw if seq.raw is not None and len(seq.raw) == len(seq) else seq.points
    W = np.array(world, dtype=float, copy=True)
    n = 0
    for i in range(min(len(W), len(seq))):
        if np.isnan(W[i, 0, 0]):
            continue
        P = raw[i]
        T = float(np.linalg.norm((P[L_SH] + P[R_SH]) / 2 - (P[L_HIP] + P[R_HIP]) / 2))
        a2 = float(((P[R_SH] - P[L_SH]) + (P[R_HIP] - P[L_HIP]))[0]) / max(T, 1e-6)
        aw = float(((W[i, R_SH] - W[i, L_SH]) + (W[i, R_HIP] - W[i, L_HIP]))[0])
        if abs(a2) > LR_CLEAR and abs(aw) > LR_SURE and (a2 > 0) != (aw > 0):
            W[i] = W[i][MP_FLIP]
            n += 1
    return W, n


def _fill(arr: np.ndarray) -> np.ndarray | None:
    ok = ~np.isnan(arr[:, 0, 0])
    if ok.sum() < max(5, 0.5 * len(arr)):
        return None
    idx = np.arange(len(arr))
    flat = arr.reshape(len(arr), -1).copy()
    for c in range(flat.shape[1]):
        flat[:, c] = np.interp(idx, idx[ok], flat[ok, c])
    return flat.reshape(arr.shape)


def virtual_side(seq: PoseSequence, world: np.ndarray) -> PoseSequence | None:
    """3D 자세를 몸 옆에서 본 방향으로 돌려 만든 가상 측면 시퀀스. 3D를 충분히 못 구하면 None."""
    W = _fill(world)
    if W is None:
        return None
    from .pose import smooth
    W = smooth(W, 5)                                       # 프레임마다 흔들리는 3D 추정을 고르게
    # 몸의 좌우 축(양 엉덩이·양 어깨)을 카메라 깊이 방향으로 돌리면 옆모습이 된다. 영상 전체에 하나의 회전을 쓴다
    axis = (W[:, R_HIP] - W[:, L_HIP]) + (W[:, R_SH] - W[:, L_SH])
    yaw = float(np.median(np.arctan2(axis[:, 2], axis[:, 0])))
    rot = np.pi / 2 - yaw                                  # 좌우 축을 z(깊이)로
    c, s = np.cos(rot), np.sin(rot)
    x = W[..., 0] * c - W[..., 2] * s
    y = W[..., 1]
    # 미터 → 화면 픽셀: 화면 속 몸통 길이와 3D 몸통 길이의 비
    def torso(P):
        return np.linalg.norm((P[:, L_SH] + P[:, R_SH]) / 2 - (P[:, L_HIP] + P[:, R_HIP]) / 2, axis=-1)
    scale = float(np.median(torso(seq.points) / np.maximum(torso(W[..., :2]), 1e-3)))
    hip_img = (seq.points[:, L_HIP] + seq.points[:, R_HIP]) / 2
    hip_w = np.stack([(x[:, L_HIP] + x[:, R_HIP]) / 2, (y[:, L_HIP] + y[:, R_HIP]) / 2], axis=1)
    pts = hip_img[:, None, :] + (np.stack([x, y], axis=-1) - hip_w[:, None, :]) * scale
    return replace(seq, points=pts, raw=None)   # 2D 원래 좌표는 가상 측면과 맞지 않는다


def _straightness(P: np.ndarray, s: str) -> float:
    """어깨~손목 직선거리 / (위팔 + 아래팔). 1이면 곧게 편 팔."""
    sh, el, wr = P[LM[f"{s}_shoulder"]], P[LM[f"{s}_elbow"]], P[LM[f"{s}_wrist"]]
    return float(np.linalg.norm(wr - sh) / max(np.linalg.norm(el - sh) + np.linalg.norm(wr - el), 1e-6))


MISSING_MAX = 0.3   # 지표를 재는 구간에서 3D가 없는(앞뒤로 메운) 장면이 이 비율을 넘으면 3D를 믿지 않는다


def world_missing(world: np.ndarray, a: int, b: int) -> bool:
    """[a, b] 구간에서 3D를 못 구해 앞뒤 값으로 메운 장면이 많은지(가상 측면이 지어낸 자세)."""
    a, b = max(0, a), min(len(world) - 1, b)
    if b < a:
        return False
    return float(np.isnan(world[a:b + 1, 0, 0]).mean()) > MISSING_MAX


def arm_collapsed(seq: PoseSequence, world: np.ndarray, i: int, side2d: str, side3d: str) -> bool:
    """i번째 장면 때리는 팔의 3D 좌표를 믿을 수 없는지.

    머리 위로 빠르게 휘두르는 팔은 흐려져, MediaPipe 3D가 팔을 어깨 근처에 접힌 모양으로 내놓곤 한다
    (실제로는 곧게 뻗었는데 어깨~손목이 0.3m, 팔꿈치 50°). 화면(2D, RTMO로 바로잡은 좌표)에서는 팔이 곧은데
    가상 측면을 만들 때 섞이는 앞뒤 두 장면 안에 3D 팔이 접혔거나 3D가 없으면 믿지 않는다."""
    raw = seq.raw if seq.raw is not None and len(seq.raw) == len(seq) else seq.points
    near = range(max(0, i - 1), min(len(seq), i + 2))     # 3D 쪽 타점이 한 장면쯤 다를 수 있다
    if not near or max(_straightness(raw[j], side2d[0]) for j in near) < 0.9:
        return False                       # 화면에서도 굽어 보이면 3D 쪽이 더 정확하다
    for j in range(max(0, i - 2), min(len(world), i + 3)):
        if np.isnan(world[j, 0, 0]) or _straightness(world[j], side3d[0]) < 0.8:
            return True
    return False
