"""리시브·디그(언더핸드 패스) 분석: 준비 자세 · 공 받는 순간 · 마무리 장면과 측정값.

공 위치는 보지 않고, 두 손을 모아 팔을 아래로 뻗은 '플랫폼' 자세가 가장 뚜렷한 순간을 공 받는 순간으로 본다.
측면(받는 방향과 직각) 촬영이 가장 정확하다.
"""

from __future__ import annotations

import numpy as np

from .geometry import angle, midpoint
from .pose import LM, PoseSequence, snap_contact
from .serve import serve_direction
from .spike import (
    Metric,
    Phases,
    SpikeAnalysis,
    _grade,
    _knee_angles,
    apply_moments,
    body_scale,
    camera_view,
)

RECEIVE_PHASES = [("ready", "준비 자세"), ("contact", "공 받는 순간"), ("follow", "마무리")]


def _elbows(seq: PoseSequence) -> np.ndarray:
    l = angle(seq.joint("l_shoulder"), seq.joint("l_elbow"), seq.joint("l_wrist"))
    r = angle(seq.joint("r_shoulder"), seq.joint("r_elbow"), seq.joint("r_wrist"))
    return (l + r) / 2


def find_receive_phases(seq: PoseSequence) -> tuple[Phases, list[str]]:
    n, fps = len(seq), seq.fps
    warnings: list[str] = []
    ph = Phases()
    scale = body_scale(seq)
    sh = midpoint(seq.joint("l_shoulder"), seq.joint("r_shoulder"))
    lw, rw = seq.joint("l_wrist"), seq.joint("r_wrist")
    hands = (lw + rw) / 2
    joined = np.linalg.norm(lw - rw, axis=1) / scale
    reach = np.linalg.norm(hands - sh, axis=1) / scale
    below = (hands[:, 1] > sh[:, 1] - 0.3 * scale).astype(float)    # 어깨 높이로 앞으로 뻗어 받는 경우 포함
    straight = np.clip((_elbows(seq) - 90) / 90, 0, 1)
    score = below * (reach - joined - 2 * np.maximum(joined - 0.4, 0)) * (0.5 + 0.5 * straight)
    best = float(score.max())
    # 플랫폼 자세가 이어지는 동안 몸이 가장 낮은 순간(공 밑으로 들어간 순간)을 공 받는 순간으로 본다
    hip_y = midpoint(seq.joint("l_hip"), seq.joint("r_hip"))[:, 1] / scale
    ok = score >= 0.7 * best if best > 0 else np.ones(n, bool)
    low = int(np.argmax(np.where(ok, hip_y, -np.inf)))
    # 가장 낮게 기다린 뒤, 공이 맞으면서 팔이 위로 밀려 올라가기 시작한다: 0.4초 안에서 손이 가장 빠르게 올라가는 순간
    up = np.r_[0, -np.diff(hands[:, 1])] / scale
    e = min(n, low + int(0.4 * fps) + 1)
    k = low + int(np.argmax(up[low:e])) if e - low >= 2 else low
    ph.contact = k if up[k] > 0.08 and score[k] > 0 else low
    ph.contact = snap_contact(seq, ph.contact, 0.35)
    if best <= 0:
        warnings.append("두 손을 모아 팔을 뻗은 리시브 자세를 찾지 못했습니다. 공을 받는 장면이 잘 보이게 찍어 주세요.")

    # 준비 자세: 받기 1.2초~0.2초 전 중 몸(엉덩이)이 가장 덜 움직인 순간
    a, b = max(0, ph.contact - int(1.2 * fps)), ph.contact - int(0.2 * fps)
    if b - a >= 3:
        hip = midpoint(seq.joint("l_hip"), seq.joint("r_hip"))
        step = np.linalg.norm(np.diff(hip, axis=0), axis=1)
        speed = np.r_[step[:1], step] / scale
        # 거의 멈춰 있는 프레임 중 무릎을 가장 굽힌 순간 (서 있다가 준비하는 경우를 구분)
        still = speed[a:b] <= np.percentile(speed[a:b], 40) + 1e-6
        ph.ready = a + int(np.argmin(np.where(still, _knee_angles(seq)[a:b], np.inf)))
    else:
        warnings.append("받기 전 준비 자세가 영상에 충분히 담기지 않았습니다. 공이 오기 전부터 찍어 주세요.")

    # 마무리: 받은 뒤 0.6초 안에서 손이 가장 높이 올라간 순간
    e = min(n, ph.contact + int(0.6 * fps) + 1)
    if e - ph.contact >= 3:
        ph.follow = ph.contact + 1 + int(np.argmin(hands[ph.contact + 1:e, 1]))
    return apply_moments(ph, seq), warnings


def analyze_receive(seq: PoseSequence) -> SpikeAnalysis:
    fps = seq.fps
    warnings: list[str] = [seq.note] if seq.note else []
    if seq.detection_rate < 0.6:
        warnings.append(
            f"선수 인식률이 낮습니다({seq.detection_rate:.0%}). 선수 전신이 화면에 크게 나오도록 찍어 주세요.")
    ph, w = find_receive_phases(seq)
    warnings += w
    c = ph.contact
    scale = body_scale(seq)
    knees = _knee_angles(seq)
    elbows = _elbows(seq)
    sh = midpoint(seq.joint("l_shoulder"), seq.joint("r_shoulder"))
    hip = midpoint(seq.joint("l_hip"), seq.joint("r_hip"))
    hands = midpoint(seq.joint("l_wrist"), seq.joint("r_wrist"))
    metrics: list[Metric] = []

    # 1) 준비 자세 무릎
    if ph.ready is not None:
        v = float(knees[ph.ready])
        st = _grade(v, (100, 150), (85, 160))
        if st == "good":
            fb = f"준비 자세에서 무릎을 {v:.0f}°로 굽혀 어느 쪽으로든 움직일 수 있는 자세를 잘 만들었습니다."
        elif v > 150:
            fb = f"준비 자세에서 무릎이 {v:.0f}°로 거의 서 있습니다. 공이 오면 첫발이 늦어집니다."
        else:
            fb = f"준비 자세에서 무릎을 {v:.0f}°로 너무 깊게 굽혀 오히려 움직이기 어렵습니다."
        metrics.append(Metric(
            "receive_ready_knee", "준비 자세 무릎", v, "°", st, "100~150°", fb,
            "발은 어깨너비보다 조금 넓게, 체중은 발 앞쪽에 두고 무릎을 가볍게 굽혀 언제든 출발할 수 있게 하세요.",
            ph.ready, 2))

    # 2) 받는 순간 자세 높이(무릎)
    v = float(knees[c])
    st = _grade(v, (70, 145), (60, 160))
    fb = (f"공을 받을 때 무릎을 {v:.0f}°로 굽혀 몸을 낮추고 공 밑으로 들어갔습니다." if st == "good"
          else f"공을 받을 때 무릎이 {v:.0f}°로 펴져 있어 몸이 높습니다. 팔로만 받게 되어 공이 튀기 쉽습니다.")
    metrics.append(Metric(
        "receive_contact_knee", "받는 순간 자세 높이(무릎)", v, "°", st, "145° 이하로 굽힘", fb,
        "공이 오는 곳으로 먼저 발을 옮기고, 무릎을 굽혀 공보다 몸을 낮춘 상태에서 받으세요.",
        c, 1))

    # 3) 플랫폼: 두 팔 펴짐
    v = float(elbows[c])
    st = _grade(v, (160, 180), (145, 180))
    fb = (f"두 팔을 {v:.0f}°로 쭉 펴서 평평한 플랫폼을 만들었습니다." if st == "good"
          else f"공을 받을 때 팔꿈치가 {v:.0f}°로 굽어 있습니다. 팔이 굽으면 공이 맞는 면이 고르지 않아 방향이 흔들립니다.")
    metrics.append(Metric(
        "receive_platform", "플랫폼(두 팔 펴짐)", v, "°", st, "160° 이상", fb,
        "두 손을 포개 엄지를 나란히 붙이고, 팔꿈치를 안쪽으로 모아 쭉 펴서 넓고 평평한 면을 만드세요.",
        c, 1))

    # 4) 두 손 모으기
    v = float(np.linalg.norm(seq.joint("l_wrist")[c] - seq.joint("r_wrist")[c]) / scale[c])
    st = _grade(v, (0, 0.25), (0, 0.4))
    fb = ("공을 받는 순간 두 손을 잘 모아 한 면으로 받았습니다." if st == "good"
          else "공을 받는 순간 두 손이 벌어져 있습니다. 한 팔에만 맞으면 공이 옆으로 튑니다.")
    metrics.append(Metric(
        "receive_hands", "두 손 모으기", v, "몸통 비율", st, "몸통 길이의 0.25배 이내", fb,
        "공이 오는 것을 보면 바로 두 손을 포개 쥐고, 받을 때까지 떼지 마세요.",
        c, 2))

    # 5) 받는 높이: 손이 허리~무릎 사이(몸 앞)
    v = float((hands[c, 1] - hip[c, 1]) / scale[c])
    st = _grade(v, (-0.35, 0.6), (-0.6, 0.9))
    if st == "good":
        fb = "허리 높이 몸 앞에서 공을 받아 공을 안정적으로 보낼 수 있는 위치입니다."
    elif v < 0:
        fb = "공을 가슴 가까이 높은 곳에서 받고 있습니다. 몸을 더 낮추거나 한 걸음 물러나 허리 높이에서 받으세요."
    else:
        fb = "공을 무릎 아래 너무 낮은 곳에서 받고 있습니다. 공이 떨어지기 전에 더 빨리 들어가세요."
    metrics.append(Metric(
        "receive_height", "받는 높이", v, "몸통 비율 (허리 기준 아래 +)", st, "허리~무릎 사이", fb,
        "발로 먼저 공 밑에 들어가서, 공이 허리 높이 몸 앞에 왔을 때 받으세요.",
        c, 2))

    # 6) 팔 휘두름: 받은 뒤 손이 어깨 위로 올라가면 팔을 휘두른 것
    e = min(len(seq), c + int(0.5 * fps) + 1)
    if e - c >= 3:
        rise = (sh[c:e, 1] - hands[c:e, 1]) / scale[c:e]
        i = c + int(np.argmax(rise))
        v = float(rise.max())
        st = _grade(v, (-9, 0.0), (-9, 0.3))
        fb = ("받은 뒤 팔을 어깨 아래에서 멈춰, 팔 스윙 없이 다리로 공을 보냈습니다." if st == "good"
              else "받으면서 팔을 어깨 위로 휘둘러 올렸습니다. 공이 너무 높거나 멀리 날아가 세터가 받기 어렵습니다.")
        metrics.append(Metric(
            "receive_swing", "팔 휘두름", v, "몸통 비율", st, "손이 어깨보다 아래에서 멈춤", fb,
            "팔은 각도만 만들고 휘두르지 마세요. 공을 보내는 힘은 무릎을 펴며 다리로 밀어 줍니다.",
            int(i), 3))

    # 7) 상체 앞으로 기울기
    d = serve_direction(seq, c)
    tilt = sh[c] - hip[c]
    v = float(np.degrees(np.arctan2(tilt[0] * d, -tilt[1])))
    st = _grade(v, (15, 50), (5, 60))
    if st == "good":
        fb = f"상체를 {v:.0f}° 앞으로 숙여 체중을 공 쪽으로 실었습니다."
    elif v < 15:
        fb = f"상체가 {v:.0f}°로 거의 서 있거나 뒤로 젖혀져 있습니다. 공이 뒤로 튀거나 위로 솟기 쉽습니다."
    else:
        fb = f"상체를 {v:.0f}°로 너무 많이 숙였습니다. 공이 앞쪽 바닥으로 떨어지기 쉽습니다."
    if not -60 <= v <= 85:       # 어깨가 엉덩이보다 아래 등: 자세 인식이 잘못된 경우
        st, fb = "unknown", "이 순간의 상체 자세를 제대로 인식하지 못해 기울기를 평가하지 않았습니다."
    metrics.append(Metric(
        "receive_lean", "상체 앞으로 기울기", v, "° (앞으로 +)", st, "15~50°", fb,
        "어깨가 무릎보다 앞에 오도록 상체를 숙이고, 체중을 발 앞쪽에 실어 공 쪽으로 기대듯 받으세요.",
        c, 3))

    # 촬영 방향과 신뢰도: 측면이 아니면 각도는 참고용
    view = camera_view(seq, slice(max(0, c - int(0.5 * fps)), c + 1))
    if view != "side":
        warnings.append(
            "측면이 아닌 방향에서 찍혀 팔·무릎 각도가 실제와 다르게 보일 수 있습니다. 각도 지표는 참고용으로 보세요. "
            "공이 오는 방향과 직각인 옆쪽에서 찍으면 정확합니다.")
    arm_ids = [LM[k] for k in ("l_elbow", "r_elbow", "l_wrist", "r_wrist")]
    for m in metrics:
        low = view != "side"
        if m.key in ("receive_platform", "receive_hands") and seq.detected[c] and seq.visibility[c, arm_ids].min() < 0.4:
            low = True
        if low:
            m.confidence = "low"
    # 그림에서 각도를 표시할 팔: 카메라 쪽(더 잘 보이는) 팔
    vis = seq.visibility[:, [LM["l_elbow"], LM["r_elbow"]]].mean(0)
    near = "left" if vis[0] > vis[1] else "right"
    return SpikeAnalysis(hitting_arm=near, phases=ph, metrics=metrics, warnings=warnings, view=view,
                         skill="receive", phase_order=list(RECEIVE_PHASES))
