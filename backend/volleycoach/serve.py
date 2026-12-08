"""서브 동작 분석: 토스·타점·팔로스루(점프 서브는 도약·착지까지) 구간 찾기와 측정값 계산.

플로터(서서 치는) 서브와 점프 서브를 점프 여부로 자동 구분한다. 측면 촬영이 가장 정확하고,
길이는 몸통 길이 비율로 다뤄 촬영 거리에 영향을 덜 받게 한다.
"""

from __future__ import annotations

import numpy as np

from .geometry import angle, angle_from_vertical_up, midpoint
from .pose import LM, PoseSequence, snap_contact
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

FLOAT_PHASES = [("toss", "토스"), ("contact", "타점"), ("follow", "팔로스루")]
JUMP_PHASES = [("toss", "토스"), ("takeoff", "도약"), ("contact", "타점"), ("landing", "착지")]
KIND_NAME = {"float": "플로터 서브", "jump": "점프 서브"}


def _jump(seq: PoseSequence, around: int) -> tuple[int | None, int | None, int | None]:
    """타점 주변에서 발이 몸통 길이의 15% 이상 뜬 구간 → (도약, 최고점, 착지). 없으면 None."""
    n, fps = len(seq), seq.fps
    lift = ankle_lift(seq)
    a, b = max(0, around - int(0.7 * fps)), min(n, around + int(0.5 * fps) + 1)
    peak = a + int(np.argmax(lift[a:b]))
    if lift[peak] < 0.15:
        return None, None, None
    air = lift > 0.10
    t = peak
    while t > 0 and air[t - 1]:
        t -= 1
    land = peak
    while land < n - 1 and air[land + 1]:
        land += 1
    return t, peak, (land + 1 if land < n - 1 else None)


def find_serve_phases(seq: PoseSequence) -> tuple[Phases, str, str, list[str]]:
    """(구간, 때리는 팔, 서브 종류, 경고). 타점은 가장 빠른 내려치기 직전 손목이 가장 높은 순간."""
    warnings: list[str] = []
    n, fps = len(seq), seq.fps
    ph = Phases()

    # 때리는 팔: 어깨 위에서 가장 빠르게 움직인 손(스윙). 토스한 팔이 내려오는 동작과 구분된다
    def swing(q):
        wr, sh = seq.joint(f"{q}_wrist"), seq.joint(f"{q}_shoulder")
        speed = np.r_[0, np.linalg.norm(np.diff(wr, axis=0), axis=1)]
        return speed * (wr[:, 1] < sh[:, 1])

    sw = {"right": swing("r"), "left": swing("l")}

    def find_contact(lo: int, hi: int) -> tuple[str, int]:
        side = "right" if sw["right"][lo:hi].max() >= sw["left"][lo:hi].max() else "left"
        wy = seq.joint(f"{side[0]}_wrist")[:, 1]
        fastest = lo + int(np.argmax(sw[side][lo:hi]))
        a, b = max(lo, fastest - int(0.2 * fps)), min(hi, fastest + int(0.1 * fps) + 1)
        return side, a + int(np.argmin(wy[a:b]))

    side, ph.contact = find_contact(0, n)
    takeoff, peak, landing = _jump(seq, ph.contact)
    if takeoff is not None:
        # 점프 서브: 도약할 때 두 팔을 휘두르는 동작과 헷갈리지 않게, 공중에 떠 있는 동안에서 타점을 다시 찾는다
        side, ph.contact = find_contact(takeoff, (landing or n - 1) + 1)
    ph.contact = snap_contact(seq, ph.contact, 0.25)
    p = side[0]
    wrist_y = seq.joint(f"{p}_wrist")[:, 1]
    kind = "jump" if takeoff is not None else "float"
    if kind == "jump":
        ph.takeoff, ph.peak, ph.landing = takeoff, peak, landing
        if landing is None:
            warnings.append("착지 장면이 영상에 없습니다. 착지까지 찍으면 착지 자세도 분석할 수 있습니다.")

    # 토스: 타점 전 2초~0.35초 사이에 손목(어느 손이든)이 가장 높이 올라간 순간
    t0, t1 = max(0, ph.contact - int(2.0 * fps)), ph.contact - int(0.35 * fps)
    if t1 - t0 >= 2:
        high = np.minimum(seq.joint("l_wrist")[:, 1], seq.joint("r_wrist")[:, 1])
        ph.toss = t0 + int(np.argmin(high[t0:t1]))
    else:
        warnings.append("토스 장면이 영상에 충분히 담기지 않았습니다. 공을 올리기 전부터 찍어 주세요.")

    # 팔로스루: 타점 뒤 0.6초 안에서 때리는 손이 가장 낮게 내려온 순간
    b = min(n, ph.contact + int(0.6 * fps) + 1)
    if b - ph.contact >= 3:
        ph.follow = ph.contact + int(np.argmax(wrist_y[ph.contact:b]))
    return apply_moments(ph, seq), side, kind, warnings


def serve_direction(seq: PoseSequence, contact: int) -> float:
    """서브하는 방향(+1: 화면 오른쪽, -1: 왼쪽). 옆에서 보면 코가 귀보다 앞에 있다. 애매하면 몸이 움직인 방향."""
    nose = seq.points[:, 0, 0]
    ears = (seq.points[:, 7, 0] + seq.points[:, 8, 0]) / 2
    scale = body_scale(seq)
    a = max(0, contact - int(1.0 * seq.fps))
    face = float(np.median((nose[a:contact + 1] - ears[a:contact + 1]) / scale[a:contact + 1]))
    if abs(face) > 0.05:
        return 1.0 if face > 0 else -1.0
    hip_x = (seq.joint("l_hip")[:, 0] + seq.joint("r_hip")[:, 0]) / 2
    return 1.0 if hip_x[-1] >= hip_x[0] else -1.0


def analyze_serve(seq: PoseSequence) -> SpikeAnalysis:
    fps = seq.fps
    warnings: list[str] = [seq.note] if seq.note else []
    if seq.detection_rate < 0.6:
        warnings.append(
            f"선수 인식률이 낮습니다({seq.detection_rate:.0%}). 선수 전신이 화면에 크게 나오도록 찍어 주세요.")
    ph, side, kind, w = find_serve_phases(seq)
    warnings += w
    p = side[0]
    shoulder, elbow, wrist = (seq.joint(f"{p}_{j}") for j in ("shoulder", "elbow", "wrist"))
    mid_sh = midpoint(seq.joint("l_shoulder"), seq.joint("r_shoulder"))
    mid_hip = midpoint(seq.joint("l_hip"), seq.joint("r_hip"))
    scale = body_scale(seq)
    c = ph.contact
    metrics: list[Metric] = []

    direction = serve_direction(seq, c)

    # 1) 토스하는 팔 펴짐: 공을 '들어 올리듯' 팔을 펴서 올려야 토스가 일정하다
    if ph.toss is not None:
        hi_side = "l" if seq.joint("l_wrist")[ph.toss, 1] < seq.joint("r_wrist")[ph.toss, 1] else "r"
        v = float(angle(seq.joint(f"{hi_side}_shoulder")[ph.toss], seq.joint(f"{hi_side}_elbow")[ph.toss],
                        seq.joint(f"{hi_side}_wrist")[ph.toss]))
        st = _grade(v, (150, 180), (130, 180))
        fb = (f"토스할 때 팔을 {v:.0f}°로 쭉 펴서 공을 들어 올렸습니다. 토스가 일정해지는 좋은 습관입니다."
              if st == "good" else
              f"토스할 때 팔꿈치가 {v:.0f}°로 굽어 있습니다. 손목·팔꿈치로 던지면 토스 높이와 위치가 매번 달라집니다.")
        metrics.append(Metric(
            "serve_toss_arm", "토스 팔 펴짐", v, "°", st, "150° 이상", fb,
            "토스하는 팔을 편 채 어깨에서부터 들어 올리고, 공이 손을 떠날 때 손바닥이 하늘을 보게 하세요.",
            ph.toss, 2))

    # 2) 활 당기기: 토스 뒤 팔을 가장 많이 접은 순간(스윙 직전) 팔꿈치가 어깨보다 높은지
    a0 = ph.toss if ph.toss is not None else max(0, c - int(0.8 * fps))
    if c - a0 >= 2:
        bend = angle(shoulder[a0:c], elbow[a0:c], wrist[a0:c])
        i = a0 + int(np.argmin(bend))
        v = float((shoulder[i, 1] - elbow[i, 1]) / scale[i])
        st = _grade(v, (0.05, 9), (-0.1, 9))
        fb = ("때리기 전에 팔꿈치를 어깨 높이 이상으로 끌어올려 백스윙을 잘 만들었습니다." if st == "good"
              else "때리기 전에 팔꿈치가 어깨보다 낮게 처져 있습니다. 공을 아래에서 밀어 치게 되어 서브가 뜨기 쉽습니다.")
        metrics.append(Metric(
            "serve_elbow_cocking", "백스윙 팔꿈치 높이", v, "몸통 비율", st, "어깨 높이 이상", fb,
            "토스를 올리는 동시에 때리는 팔꿈치를 귀 높이로 뒤로 당겨 '활 당기기' 자세를 만드세요.",
            int(i), 2))

    # 3) 타점 팔꿈치 펴짐
    v = float(angle(shoulder[c], elbow[c], wrist[c]))
    st = _grade(v, (155, 180), (140, 180))
    fb = (f"타점에서 팔을 {v:.0f}°로 쭉 펴서 높은 곳에서 공을 맞혔습니다." if st == "good"
          else f"타점에서 팔꿈치가 {v:.0f}°로 굽어 있습니다. 타점이 낮아지고 공에 힘이 덜 실립니다.")
    metrics.append(Metric(
        "serve_elbow_contact", "타점 팔꿈치 펴짐", v, "°", st, "155° 이상", fb,
        "공을 손이 닿는 가장 높은 곳에서, 팔을 끝까지 편 채 손바닥 아랫부분으로 단단하게 맞히세요.",
        c, 1))

    # 4) 타점 위치(팔 각도): 머리 앞 위에서 맞혀야 한다
    v = float(angle_from_vertical_up(shoulder[c], wrist[c]))
    st = _grade(v, (0, 30), (0, 45))
    fb = (f"타점에서 팔이 수직에서 {v:.0f}°로 머리 위 높은 곳에서 공을 맞혔습니다." if st == "good"
          else f"타점에서 팔이 수직에서 {v:.0f}° 기울어 있습니다. 토스가 너무 앞·옆이거나 공이 떨어질 때까지 기다리고 있습니다.")
    metrics.append(Metric(
        "serve_arm_reach", "타점 높이(팔 각도)", v, "° (수직 기준)", st, "수직에서 30° 이내", fb,
        "토스를 때리는 어깨 앞 위, 팔을 뻗었을 때 닿는 높이보다 조금 높게 올리세요.",
        c, 1))

    # 5) 타점 상체 기울기: 앞으로 살짝(+) 숙여야 공이 길게 날아가지 않는다
    tilt = mid_sh[c] - mid_hip[c]
    v = float(np.degrees(np.arctan2(tilt[0] * direction, -tilt[1])))
    st = _grade(v, (-5, 25), (-15, 35))
    if st == "good":
        fb = "타점에서 상체가 곧게 서거나 살짝 앞으로 실려 공을 앞으로 보내기 좋은 자세입니다."
    elif v < 0:
        fb = f"타점에서 상체가 뒤로 {abs(v):.0f}° 젖혀져 있습니다. 공이 위로 떠서 길게 나가기(아웃) 쉽습니다."
    else:
        fb = f"타점에서 상체가 앞으로 {v:.0f}° 숙여져 있습니다. 공이 네트에 걸리기 쉽습니다."
    metrics.append(Metric(
        "serve_body_lean", "타점 상체 기울기", v, "° (앞으로 +)", st, "-5~25° (곧게 또는 살짝 앞으로)", fb,
        "공 뒤에 몸을 두고, 때리는 순간 배꼽이 네트 쪽을 향하며 체중이 앞발로 넘어가게 하세요.",
        c, 3))

    if kind == "float":
        # 6) 체중 이동: 토스부터 타점까지 엉덩이가 서브 방향으로 이동
        if ph.toss is not None:
            v = float((mid_hip[c, 0] - mid_hip[ph.toss, 0]) * direction / scale[c])
            st = _grade(v, (0.15, 9), (0.03, 9))
            fb = ("토스부터 타점까지 체중을 앞으로 잘 옮기며 공을 쳤습니다." if st == "good"
                  else "제자리에 선 채 팔 힘으로만 치고 있습니다. 체중이 앞으로 실리지 않으면 서브가 약해지고 짧아집니다.")
            metrics.append(Metric(
                "serve_weight_shift", "체중 이동", v, "몸통 비율", st, "몸통 길이의 0.15배 이상 앞으로", fb,
                "토스와 함께 앞발을 한 걸음 내딛고, 뒷발에서 앞발로 체중을 옮기면서 때리세요.",
                c, 2))
        # 7) 플로터는 짧게 끊어 쳐야 공이 흔들린다: 타점 뒤 손이 어깨 아래로 크게 휘둘러지지 않을 것
        if ph.follow is not None:
            v = float((wrist[ph.follow, 1] - shoulder[ph.follow, 1]) / scale[ph.follow])
            st = _grade(v, (-9, 0.6), (-9, 1.0))
            fb = ("타점 뒤 팔을 짧게 끊어 플로터 서브에 맞는 팔로스루를 했습니다." if st == "good"
                  else "타점 뒤 팔이 아래로 크게 휘둘러졌습니다. 플로터는 공에 회전이 걸리지 않도록 짧게 끊어 쳐야 공이 흔들립니다.")
            metrics.append(Metric(
                "serve_float_stop", "플로터 끊어 치기", v, "몸통 비율", st, "손이 어깨 아래 몸통 0.6배 이내에서 멈춤", fb,
                "공을 맞히는 순간 손바닥을 단단히 세우고 '탁' 멈추듯 끊으세요. 손은 공을 따라 앞으로만 살짝 나갑니다.",
                ph.follow, 3))
    else:
        knees = _knee_angles(seq)
        # 6) 점프 높이
        v = float(ankle_lift(seq)[ph.peak])
        st = _grade(v, (0.35, 9), (0.2, 9))
        fb = (f"발이 몸통 길이의 {v:.0%}만큼 떠올라 높은 곳에서 서브를 쳤습니다." if st == "good"
              else f"발이 몸통 길이의 {v:.0%}만큼 떠올랐습니다. 점프가 낮아 타점이 낮아집니다.")
        if v > 1.5:          # 카메라 쪽으로 다가오거나 멀어지며 뛰면 화면 속 높이가 왜곡된다
            st, fb = "unknown", "선수가 카메라 쪽으로 움직이며 뛰어 점프 높이를 측정할 수 없었습니다."
        metrics.append(Metric(
            "serve_jump_height", "점프 높이", v * 100, "% (몸통 길이 대비)", st, "35% 이상", fb,
            "토스를 충분히 높고 앞으로 올리고, 스파이크처럼 마지막 두 스텝을 빠르게 밟아 위로 뛰세요.",
            ph.peak, 3))
        # 7) 타점 타이밍(최고점 기준)
        dt = (c - ph.peak) / fps
        st = _grade(abs(dt), (0, 0.1), (0, 0.18))
        if st == "good":
            fb = "점프 최고점 근처에서 공을 때려 타이밍이 좋습니다."
        elif dt < 0:
            fb = f"점프 최고점보다 {abs(dt):.2f}초 빨리 쳤습니다. 토스가 낮거나 너무 빨리 출발했습니다."
        else:
            fb = f"점프 최고점보다 {dt:.2f}초 늦게 쳤습니다. 내려오면서 치고 있습니다."
        metrics.append(Metric(
            "serve_contact_timing", "타점 타이밍", dt, "초 (최고점 기준)", st, "최고점 ±0.1초", fb,
            "토스 높이를 매번 같게 하고, 공이 꼭대기에서 내려오기 시작할 때 도움닫기를 출발하세요.",
            c, 2))
        # 8) 착지 무릎
        if ph.landing is not None:
            b = min(len(seq), ph.landing + int(0.4 * fps) + 1)
            i = ph.landing + int(np.argmin(knees[ph.landing:b]))
            v = float(knees[i])
            st = _grade(v, (0, 150), (0, 165))
            fb = ("착지할 때 무릎을 굽혀 충격을 잘 흡수했습니다." if st == "good"
                  else f"착지할 때 무릎이 {v:.0f}°로 거의 펴진 채 내려와 무릎·발목 부상 위험이 있습니다.")
            metrics.append(Metric(
                "serve_landing_knee", "착지 무릎 굽힘", v, "°", st, "150° 이하로 굽혀 착지", fb,
                "코트 안으로 두 발로, 발 앞쪽부터 닿으며 무릎과 엉덩이를 굽혀 착지하세요.",
                int(i), 1))

    # 촬영 방향·인식 품질에 따른 신뢰도
    view = camera_view(seq, slice(max(0, c - int(0.5 * fps)), c + 1))
    if view != "side":
        warnings.append(
            "측면이 아닌 방향(정면·후면·대각선)에서 찍혀 팔·몸 각도가 실제와 다르게 보일 수 있습니다. "
            "각도 지표는 참고용으로 보세요. 서브하는 선수를 옆에서(엔드라인과 나란히) 찍으면 정확합니다.")
    arm_ids = [LM[f"{p}_{j}"] for j in ("shoulder", "elbow", "wrist")]
    for m in metrics:
        low = view != "side"
        if m.frame is not None and m.key in ("serve_elbow_contact", "serve_arm_reach", "serve_elbow_cocking"):
            if seq.detected[m.frame] and seq.visibility[m.frame, arm_ids].min() < 0.5:
                low = True
        if low:
            m.confidence = "low"
    return SpikeAnalysis(hitting_arm=side, phases=ph, metrics=metrics, warnings=warnings, view=view,
                         skill="serve", phase_order=JUMP_PHASES if kind == "jump" else FLOAT_PHASES, kind=kind)
