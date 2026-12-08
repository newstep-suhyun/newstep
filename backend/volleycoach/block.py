"""블로킹 분석: 준비 자세 · 도약 · 블로킹 순간(최고점) · 착지 장면과 측정값.

측면(네트와 나란한 방향) 촬영 기준. 손을 네트 너머로 뻗는지, 공중에서 몸이 흐르는지(네트 터치 위험)를 본다.
"""

from __future__ import annotations

import numpy as np

from .geometry import angle, midpoint
from .pose import LM, PoseSequence
from .serve import serve_direction
from .spike import (
    Metric,
    Phases,
    SpikeAnalysis,
    _grade,
    _knee_angles,
    ankle_lift,
    apply_moments,
    body_scale,
    camera_view,
)

BLOCK_PHASES = [("ready", "준비 자세"), ("takeoff", "도약"), ("contact", "블로킹 순간"), ("landing", "착지")]


def find_block_phases(seq: PoseSequence) -> tuple[Phases, list[str]]:
    n, fps = len(seq), seq.fps
    warnings: list[str] = []
    ph = Phases()
    lift = ankle_lift(seq)
    ph.peak = int(np.argmax(lift))
    air = lift > 0.10
    if not air[ph.peak]:
        warnings.append("점프를 찾지 못했습니다. 발이 화면에 보이도록, 도약부터 착지까지 찍어 주세요.")
        ph.contact = ph.peak
        return apply_moments(ph, seq), warnings
    t = ph.peak
    while t > 0 and air[t - 1]:
        t -= 1
    ph.takeoff = t
    land = ph.peak
    while land < n - 1 and air[land + 1]:
        land += 1
    ph.landing = land + 1 if land < n - 1 else None
    if ph.landing is None:
        warnings.append("착지 장면이 영상에 없습니다. 착지까지 찍으면 착지 자세와 몸 흐름도 분석할 수 있습니다.")

    # 블로킹 순간: 공중에서 두 손이 가장 높은 순간
    hands_y = (seq.joint("l_wrist")[:, 1] + seq.joint("r_wrist")[:, 1]) / 2
    end = (ph.landing or n - 1) + 1
    ph.contact = ph.takeoff + int(np.argmin(hands_y[ph.takeoff:end]))

    # 준비 자세: 도약 1초~0.25초 전 중 무릎을 가장 덜 굽히고 멈춰 있던 순간(도약 준비로 앉기 전)
    a, b = max(0, ph.takeoff - int(1.0 * fps)), ph.takeoff - int(0.25 * fps)
    if b - a >= 2:
        hip = midpoint(seq.joint("l_hip"), seq.joint("r_hip"))
        step = np.linalg.norm(np.diff(hip, axis=0), axis=1)
        speed = np.r_[step[:1], step]
        ph.ready = b - 1 - int(np.argmin(speed[a:b][::-1]))     # 멈춰 있던 순간 중 도약에 가장 가까운 순간
    else:
        warnings.append("도약 전 준비 자세가 영상에 충분히 담기지 않았습니다.")
    return apply_moments(ph, seq), warnings


def analyze_block(seq: PoseSequence) -> SpikeAnalysis:
    fps = seq.fps
    warnings: list[str] = [seq.note] if seq.note else []
    if seq.detection_rate < 0.6:
        warnings.append(
            f"선수 인식률이 낮습니다({seq.detection_rate:.0%}). 선수 전신이 화면에 크게 나오도록 찍어 주세요.")
    ph, w = find_block_phases(seq)
    warnings += w
    c = ph.contact
    scale = body_scale(seq)
    knees = _knee_angles(seq)
    sh = midpoint(seq.joint("l_shoulder"), seq.joint("r_shoulder"))
    hip = midpoint(seq.joint("l_hip"), seq.joint("r_hip"))
    hands = midpoint(seq.joint("l_wrist"), seq.joint("r_wrist"))
    elbows = (angle(seq.joint("l_shoulder"), seq.joint("l_elbow"), seq.joint("l_wrist"))
              + angle(seq.joint("r_shoulder"), seq.joint("r_elbow"), seq.joint("r_wrist"))) / 2
    d = serve_direction(seq, c)            # 네트 쪽(선수가 보는 방향)
    metrics: list[Metric] = []

    # 1) 준비 자세 손 높이: 손을 어깨 높이 이상 들고 기다려야 빨리 뻗는다
    if ph.ready is not None:
        v = float((sh[ph.ready, 1] - hands[ph.ready, 1]) / scale[ph.ready])
        st = _grade(v, (-0.1, 9), (-0.4, 9))
        fb = ("준비 자세에서 두 손을 어깨 높이 이상으로 들고 기다렸습니다." if st == "good"
              else "준비 자세에서 손이 어깨보다 낮습니다. 손을 들어 올리는 데 시간이 걸려 블로킹이 늦어집니다.")
        metrics.append(Metric(
            "block_ready_hands", "준비 자세 손 높이", v, "몸통 비율 (어깨 위 +)", st, "어깨 높이 이상", fb,
            "네트 앞에서 손바닥을 네트 쪽으로 펴고, 손을 어깨~얼굴 높이에 든 채 기다리세요.",
            ph.ready, 2))

    if ph.takeoff is not None:
        # 2) 도약 전 무릎 굽힘
        s0 = max(0, ph.takeoff - int(0.6 * fps))
        if ph.takeoff - s0 >= 2:
            i = s0 + int(np.argmin(knees[s0:ph.takeoff + 1]))
            v = float(knees[i])
            st = _grade(v, (100, 145), (85, 160))
            if st == "good":
                fb = f"도약 전 무릎을 {v:.0f}°로 적당히 굽혀 빠르게 뛰어올랐습니다."
            elif v > 145:
                fb = f"도약 전 무릎을 {v:.0f}°로 거의 굽히지 않아 점프 힘이 부족합니다."
            else:
                fb = f"도약 전 무릎을 {v:.0f}°로 너무 깊게 굽혀 블로킹 타이밍이 늦어질 수 있습니다."
            metrics.append(Metric(
                "block_knee", "도약 전 무릎 굽힘", v, "°", st, "100~145°", fb,
                "깊게 앉지 말고 무릎을 반쯤 굽혔다가 바로 튀어 오르세요. 블로킹은 높이보다 빠르기가 먼저입니다.",
                int(i), 3))

        # 3) 점프 높이
        v = float(ankle_lift(seq)[ph.peak])
        st = _grade(v, (0.35, 9), (0.2, 9))
        fb = (f"발이 몸통 길이의 {v:.0%}만큼 떠올라 블로킹 높이가 좋습니다." if st == "good"
              else f"발이 몸통 길이의 {v:.0%}만큼 떠올랐습니다. 점프가 낮아 공격수의 공을 막기 어렵습니다.")
        if v > 1.5:
            st, fb = "unknown", "선수가 카메라 쪽으로 움직이며 뛰어 점프 높이를 측정할 수 없었습니다."
        metrics.append(Metric(
            "block_jump", "점프 높이", v * 100, "% (몸통 길이 대비)", st, "35% 이상", fb,
            "팔을 아래에서 휘두르지 말고 몸 앞에서 바로 위로 밀어 올리며, 무릎과 발목의 반동으로 뛰세요.",
            ph.peak, 3))

    # 4) 블로킹 순간 두 팔 펴짐
    v = float(elbows[c])
    st = _grade(v, (155, 180), (140, 180))
    fb = (f"블로킹 순간 두 팔을 {v:.0f}°로 쭉 뻗어 높은 벽을 만들었습니다." if st == "good"
          else f"블로킹 순간 팔꿈치가 {v:.0f}°로 굽어 있습니다. 팔이 굽으면 블로킹 높이가 낮아지고 공에 밀립니다.")
    metrics.append(Metric(
        "block_arms", "블로킹 팔 펴짐", v, "°", st, "155° 이상", fb,
        "어깨를 귀에 붙이듯 으쓱 올리고, 두 팔을 끝까지 펴서 위로 밀어 올리세요.",
        c, 1))

    # 5) 네트 너머로 팔 뻗기: 팔이 수직보다 네트 쪽(앞)으로 기울어야 공을 상대 코트로 떨어뜨린다
    arm = hands[c] - sh[c]
    v = float(np.degrees(np.arctan2(arm[0] * d, -arm[1])))
    st = _grade(v, (5, 40), (-5, 50))
    if st == "good":
        fb = f"두 팔을 수직보다 {v:.0f}° 앞으로 뻗어 네트 너머로 손을 넣었습니다."
    elif v < 5:
        fb = "두 팔이 수직이거나 뒤로 넘어가 있습니다. 공이 손에 맞고 우리 코트 쪽으로 튀거나 블록 아웃되기 쉽습니다."
    else:
        fb = f"두 팔을 {v:.0f}°로 너무 앞으로 눕혔습니다. 높이가 낮아지고 네트에 손이 닿기 쉽습니다."
    if abs(v) > 90:
        st, fb = "unknown", "팔 방향을 제대로 인식하지 못해 평가하지 않았습니다."
    metrics.append(Metric(
        "block_reach", "네트 너머로 팔 뻗기", v, "° (앞으로 +)", st, "앞으로 5~40°", fb,
        "점프 최고점에서 손을 네트 위로 넘겨 상대 코트 쪽으로 '덮듯이' 뻗고, 손목을 살짝 아래로 꺾으세요.",
        c, 1))

    if ph.takeoff is not None and ph.landing is not None:
        # 6) 공중에서 몸 흐름: 도약 지점과 착지 지점의 차이(네트 쪽으로 흐르면 네트 터치)
        v = float(abs(hip[ph.landing, 0] - hip[ph.takeoff, 0]) / scale[ph.takeoff])
        st = _grade(v, (0, 0.3), (0, 0.6))
        fb = ("뛴 자리에 거의 그대로 내려와 공중에서 몸이 흐르지 않았습니다." if st == "good"
              else "뛴 자리보다 앞이나 옆으로 흘러 내려왔습니다. 네트 터치나 옆 선수와 부딪힐 위험이 있습니다.")
        metrics.append(Metric(
            "block_drift", "공중 몸 흐름", v, "몸통 비율", st, "몸통 길이의 0.3배 이내", fb,
            "도약 전에 공격수 앞까지 스텝으로 먼저 이동해 멈춘 뒤, 제자리에서 수직으로 뛰세요.",
            ph.landing, 2))
        # 7) 착지 무릎
        b = min(len(seq), ph.landing + int(0.4 * fps) + 1)
        i = ph.landing + int(np.argmin(knees[ph.landing:b]))
        v = float(knees[i])
        st = _grade(v, (0, 150), (0, 165))
        fb = ("착지할 때 무릎을 굽혀 충격을 잘 흡수했습니다." if st == "good"
              else f"착지할 때 무릎이 {v:.0f}°로 거의 펴진 채 내려와 무릎·발목 부상 위험이 있습니다.")
        metrics.append(Metric(
            "block_landing", "착지 무릎 굽힘", v, "°", st, "150° 이하로 굽혀 착지", fb,
            "두 발로 동시에, 발 앞쪽부터 닿으며 무릎을 굽혀 착지하고 바로 뒤돌아 공을 찾으세요.",
            int(i), 1))

    view = camera_view(seq, slice(max(0, c - int(0.4 * fps)), c + 1))
    if view != "side":
        warnings.append(
            "측면이 아닌 방향에서 찍혀 팔 각도·몸 흐름이 실제와 다르게 보일 수 있습니다. 각도 지표는 참고용으로 보세요. "
            "네트와 나란한 옆쪽에서 찍으면 정확합니다.")
    arm_ids = [LM[k] for k in ("l_elbow", "r_elbow", "l_wrist", "r_wrist")]
    for m in metrics:
        low = view != "side"
        if m.key in ("block_arms", "block_reach") and seq.detected[c] and seq.visibility[c, arm_ids].min() < 0.4:
            low = True
        if low:
            m.confidence = "low"
    vis = seq.visibility[:, [LM["l_elbow"], LM["r_elbow"]]].mean(0)
    return SpikeAnalysis(hitting_arm="left" if vis[0] > vis[1] else "right", phases=ph, metrics=metrics,
                         warnings=warnings, view=view, skill="block", phase_order=list(BLOCK_PHASES))
