"""토스(오버핸드 세트) 분석: 준비 · 공 받는 순간 · 팔 뻗기 장면과 측정값.

두 손을 이마 위에 모았다가 팔과 다리를 함께 펴서 공을 밀어 보내는 동작을 본다. 공은 보지 않고,
손이 머리 위에 있는 동안 팔꿈치가 가장 빠르게 펴지는 순간을 기준으로 받는 순간과 마무리를 찾는다.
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

SET_PHASES = [("ready", "준비"), ("contact", "공 받는 순간"), ("follow", "팔 뻗기")]


def _elbows(seq: PoseSequence) -> np.ndarray:
    return (angle(seq.joint("l_shoulder"), seq.joint("l_elbow"), seq.joint("l_wrist"))
            + angle(seq.joint("r_shoulder"), seq.joint("r_elbow"), seq.joint("r_wrist"))) / 2


def find_set_phases(seq: PoseSequence) -> tuple[Phases, list[str]]:
    n, fps = len(seq), seq.fps
    warnings: list[str] = []
    ph = Phases()
    elbows = _elbows(seq)
    hands_y = (seq.joint("l_wrist")[:, 1] + seq.joint("r_wrist")[:, 1]) / 2
    sh_y = midpoint(seq.joint("l_shoulder"), seq.joint("r_shoulder"))[:, 1]
    up = hands_y < sh_y
    if not up.any():
        warnings.append("손을 머리 위로 올린 토스 자세를 찾지 못했습니다. 상체와 손이 잘 보이게 찍어 주세요.")
    # 손이 어깨 위에 있는 동안 팔꿈치가 가장 빠르게 펴지는 순간(공을 밀어 내는 순간)
    # 선수가 가려져 자세를 앞뒤 값으로 메운 장면은 팔꿈치가 고르게 펴지는 것처럼 보이므로, 보인 장면이 있으면 그 장면만 본다
    seen = np.asarray(seq.detected, bool)
    ok = up & seen if (up & seen).any() else up
    opening = np.r_[0, np.diff(elbows)] * ok
    push = int(np.argmax(opening)) if up.any() else int(np.argmin(hands_y))
    a = max(0, push - int(0.35 * fps))
    # 받는 순간: 밀기 직전, 손이 머리 위에 있으면서 팔꿈치를 가장 많이 굽힌 순간
    cand = np.where(ok[a:push + 1], elbows[a:push + 1], np.inf)
    ph.contact = a + int(np.argmin(cand)) if np.isfinite(cand).any() else push
    ph.contact = snap_contact(seq, ph.contact, 0.3)
    # 팔 뻗기: 그 뒤 0.5초 안에서 팔꿈치가 가장 펴진 순간
    e = min(n, ph.contact + int(0.5 * fps) + 1)
    if e - ph.contact >= 2:
        ph.follow = ph.contact + int(np.argmax(elbows[ph.contact:e]))
    # 준비: 받기 1초~0.25초 전 중 몸이 가장 덜 움직인 순간
    s, t = max(0, ph.contact - int(1.0 * fps)), ph.contact - int(0.25 * fps)
    if t - s >= 2:
        hip = midpoint(seq.joint("l_hip"), seq.joint("r_hip"))
        step = np.linalg.norm(np.diff(hip, axis=0), axis=1)
        speed = np.r_[step[:1], step]
        ph.ready = t - 1 - int(np.argmin(speed[s:t][::-1]))     # 멈춰 있던 순간 중 받기에 가장 가까운 순간
    else:
        warnings.append("공이 오기 전 준비 동작이 영상에 충분히 담기지 않았습니다.")
    return apply_moments(ph, seq), warnings


def analyze_set(seq: PoseSequence) -> SpikeAnalysis:
    fps = seq.fps
    warnings: list[str] = [seq.note] if seq.note else []
    if seq.detection_rate < 0.6:
        warnings.append(
            f"선수 인식률이 낮습니다({seq.detection_rate:.0%}). 선수 전신이 화면에 크게 나오도록 찍어 주세요.")
    ph, w = find_set_phases(seq)
    warnings += w
    c = ph.contact
    scale = body_scale(seq)
    knees = _knee_angles(seq)
    elbows = _elbows(seq)
    sh = midpoint(seq.joint("l_shoulder"), seq.joint("r_shoulder"))
    hip = midpoint(seq.joint("l_hip"), seq.joint("r_hip"))
    hands = midpoint(seq.joint("l_wrist"), seq.joint("r_wrist"))
    nose = seq.joint("nose")
    metrics: list[Metric] = []

    # 1) 받는 위치: 이마 위·앞에서 받아야 한다(손이 코보다 위)
    v = float((nose[c, 1] - hands[c, 1]) / scale[c])
    st = _grade(v, (0.1, 0.7), (0.0, 0.9))
    if st == "good":
        fb = "이마 위에서 공을 받아 공을 보기 쉽고 정확하게 보낼 수 있는 위치입니다."
    elif v < 0.1:
        fb = "공을 얼굴이나 가슴 앞, 너무 낮은 곳에서 받고 있습니다. 공 밑으로 빨리 들어가지 못했다는 뜻입니다."
    else:
        fb = "팔을 너무 높이 뻗은 채 공을 받고 있습니다. 팔꿈치를 굽혀 받을 여유가 없어 손목으로만 보내게 됩니다."
    metrics.append(Metric(
        "set_hand_height", "받는 위치(이마 위)", v, "몸통 비율 (코 위 +)", st, "이마 위 주먹 하나 높이", fb,
        "공 밑으로 먼저 발을 옮기고, 두 손으로 이마 위에 삼각형(창문)을 만들어 그 사이로 공을 보세요.",
        c, 1))

    # 2) 받는 순간 팔꿈치 굽힘: 공을 감싸 받았다가 밀어 낼 여유
    v = float(elbows[c])
    st = _grade(v, (70, 125), (55, 145))
    if st == "good":
        fb = f"받는 순간 팔꿈치를 {v:.0f}°로 굽혀 공을 부드럽게 감싸 받았습니다."
    elif v > 125:
        fb = f"받는 순간 팔꿈치가 {v:.0f}°로 많이 펴져 있습니다. 공을 받아 줄 여유가 없어 공이 튕겨 나가기 쉽습니다(핸들링 반칙 위험)."
    else:
        fb = f"받는 순간 팔꿈치를 {v:.0f}°로 너무 많이 굽혔습니다. 공이 얼굴 가까이 내려와 밀어 낼 힘이 약해집니다."
    metrics.append(Metric(
        "set_elbow", "받는 순간 팔꿈치 굽힘", v, "°", st, "70~125°", fb,
        "팔꿈치를 어깨 너비로 벌려 굽히고, 공이 손에 닿으면 팔꿈치를 함께 접었다가 펴며 밀어 주세요.",
        c, 2))

    # 3) 팔 뻗기: 보낸 뒤 팔을 끝까지 편다
    if ph.follow is not None:
        v = float(elbows[ph.follow])
        st = _grade(v, (155, 180), (140, 180))
        fb = (f"보낸 뒤 팔을 {v:.0f}°로 끝까지 뻗어 공을 끝까지 밀어 줬습니다." if st == "good"
              else f"보낸 뒤 팔이 {v:.0f}°에서 멈췄습니다. 손목으로만 튕겨 보내면 거리와 높이가 일정하지 않습니다.")
        metrics.append(Metric(
            "set_extension", "팔 끝까지 뻗기", v, "°", st, "155° 이상", fb,
            "공을 보낸 뒤 팔을 보내려는 방향으로 끝까지 뻗고, 손끝이 목표를 가리키게 하세요.",
            ph.follow, 2))

        # 4) 다리 사용: 받는 순간부터 무릎을 펴며 함께 밀어 줬는지
        v = float(knees[ph.follow] - knees[c])
        st = _grade(v, (8, 90), (3, 90))
        fb = ("팔과 함께 무릎을 펴며 다리 힘으로 공을 밀어 줬습니다." if st == "good"
              else "다리를 거의 쓰지 않고 팔로만 보냈습니다. 먼 곳으로 보낼 때 힘이 모자라고 정확도가 떨어집니다.")
        metrics.append(Metric(
            "set_legs", "다리 사용(무릎 펴기)", v, "° (무릎 펴진 정도)", st, "8° 이상 펴짐", fb,
            "공을 받을 때 무릎을 살짝 굽히고, 팔을 뻗는 순간 무릎도 함께 펴서 온몸으로 밀어 주세요.",
            ph.follow, 3))

    # 5) 받는 순간 몸 정렬: 상체가 곧게(공 밑에 몸 전체가)
    d = serve_direction(seq, c)
    tilt = sh[c] - hip[c]
    v = float(np.degrees(np.arctan2(tilt[0] * d, -tilt[1])))
    st = _grade(v, (-15, 20), (-30, 30))
    if st == "good":
        fb = "공을 받을 때 상체가 곧게 서서 공 밑에 몸 전체가 들어가 있습니다."
    elif v > 20:
        fb = f"공을 받을 때 상체가 앞으로 {v:.0f}° 숙여져 있습니다. 공 밑으로 늦게 들어가 손을 뻗어 받고 있습니다."
    else:
        fb = f"공을 받을 때 상체가 뒤로 {abs(v):.0f}° 젖혀져 있습니다. 공이 머리 뒤로 넘어간 뒤에 받고 있습니다."
    if abs(v) > 80:
        st, fb = "unknown", "이 순간의 상체 자세를 제대로 인식하지 못해 평가하지 않았습니다."
    metrics.append(Metric(
        "set_posture", "받는 순간 몸 정렬", v, "° (앞으로 +)", st, "-15~20° (곧게)", fb,
        "공이 떨어질 곳에 먼저 가서 멈추고, 공이 이마 위로 떨어지도록 기다렸다가 받으세요.",
        c, 3))

    view = camera_view(seq, slice(max(0, c - int(0.4 * fps)), c + 1))
    if view != "side":
        warnings.append(
            "측면이 아닌 방향에서 찍혀 팔·무릎 각도가 실제와 다르게 보일 수 있습니다. 각도 지표는 참고용으로 보세요. "
            "토스하는 선수 옆쪽에서 찍으면 정확합니다.")
    arm_ids = [LM[k] for k in ("l_elbow", "r_elbow", "l_wrist", "r_wrist")]
    for m in metrics:
        low = view != "side"
        if m.key in ("set_elbow", "set_extension", "set_hand_height") and seq.detected[c] \
                and seq.visibility[c, arm_ids].min() < 0.4:
            low = True
        if low:
            m.confidence = "low"
    vis = seq.visibility[:, [LM["l_elbow"], LM["r_elbow"]]].mean(0)
    return SpikeAnalysis(hitting_arm="left" if vis[0] > vis[1] else "right", phases=ph, metrics=metrics,
                         warnings=warnings, view=view, skill="toss", phase_order=list(SET_PHASES))
