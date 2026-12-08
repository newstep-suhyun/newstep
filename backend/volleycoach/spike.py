"""스파이크 동작 분석: 구간(도움닫기·도약·타점·착지) 찾기와 측정값 계산.

측면에서 찍은 스파이크 영상이 가장 정확하다(다른 방향은 각도 지표를 참고용으로 표시). 모든 길이는 선수 몸 크기(다리 길이,
몸통 길이)로 나눈 비율로 다뤄서 촬영 거리와 해상도에 영향을 덜 받게 한다.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np

from .geometry import (
    angle,
    angle_from_vertical_up,
    dist,
    local_lift,
    midpoint,
    rolling_median,
)
from .pose import LM, PoseSequence, snap_contact


@dataclass
class Metric:
    key: str
    name: str            # 한국어 이름
    value: float | None
    unit: str
    status: str          # good / ok / improve / unknown
    reference: str       # 권장 범위 설명
    feedback: str        # 측정 결과 해석
    tip: str = ""        # 개선 방법 (improve/ok일 때)
    frame: int | None = None
    priority: int = 5    # 낮을수록 먼저 고칠 것
    confidence: str = "high"  # high / low (촬영 각도·인식 품질 때문에 참고용)

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.value is not None:
            d["value"] = round(float(self.value), 2)
        return d


@dataclass
class Phases:
    load: int | None = None      # 도약 직전 가장 깊이 앉은 순간
    takeoff: int | None = None   # 발이 땅에서 떨어지는 순간
    peak: int | None = None      # 점프 최고점
    contact: int | None = None   # 타점(손목이 가장 높은 순간)
    landing: int | None = None   # 착지
    toss: int | None = None      # (서브) 토스한 손이 가장 높은 순간
    follow: int | None = None    # (서브) 팔로스루가 끝난 순간
    ready: int | None = None     # (리시브) 공이 오기 전 준비 자세

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items()}


@dataclass
class SpikeAnalysis:
    hitting_arm: str                     # "right" / "left"
    phases: Phases
    metrics: list[Metric]
    warnings: list[str] = field(default_factory=list)
    view: str = "side"                   # side / oblique / front_back
    skill: str = "spike"
    phase_order: list[tuple[str, str]] = field(default_factory=lambda: list(SPIKE_PHASES))
    kind: str = ""                       # 세부 종류 (서브: float / jump)
    view3d: bool = False                 # 옆이 아닌 영상을 3D 자세로 보정해 분석했는지
    ball_contact: bool = False           # 타점을 공 추적(공이 손에 맞은 순간)으로 확인했는지

    def to_dict(self, fps: float, offset: int = 0) -> dict:
        def t(i):
            return None if i is None else round((i + offset) / fps, 2)

        return {
            "skill": self.skill,
            "kind": self.kind,
            "hitting_arm": self.hitting_arm,
            "view": self.view,
            "view3d": self.view3d,
            "ball_contact": self.ball_contact,
            "phases": {k: {"frame": v, "time_sec": t(v)} for k, v in self.phases.to_dict().items()},
            "phase_order": [{"key": k, "label": label} for k, label in self.phase_order],
            "metrics": [m.to_dict() for m in self.metrics],
            "warnings": self.warnings,
        }


# 결과 화면에 보여 줄 동작 단계 (키, 한국어 이름)
SPIKE_PHASES = [("load", "도약 준비"), ("takeoff", "도약"), ("contact", "타점"), ("landing", "착지")]


def apply_moments(ph: Phases, seq: PoseSequence) -> Phases:
    """사용자가 결과 화면에서 직접 고친 장면(도약·타점·착지 등)이 있으면 자동으로 찾은 장면 대신 쓴다."""
    for k, f in (getattr(seq, "moments", None) or {}).items():
        if hasattr(ph, k) and f is not None and 0 <= int(f) < len(seq):
            setattr(ph, k, int(f))
    return ph


def _grade(value: float, good: tuple[float, float], ok: tuple[float, float]) -> str:
    if good[0] <= value <= good[1]:
        return "good"
    if ok[0] <= value <= ok[1]:
        return "ok"
    return "improve"


def _knee_angles(seq: PoseSequence) -> np.ndarray:
    left = angle(seq.joint("l_hip"), seq.joint("l_knee"), seq.joint("l_ankle"))
    right = angle(seq.joint("r_hip"), seq.joint("r_knee"), seq.joint("r_ankle"))
    return (left + right) / 2.0


def hitting_side(seq: PoseSequence, start: int = 0, end: int | None = None) -> str:
    """때리는 팔: [start, end] 구간에서 손목이 가장 빠르게 '아래로' 휘둘린 쪽.

    도약 때 두 팔을 위로 올리는 동작도 빠르기 때문에, 아래 방향 속도만 비교한다.
    """
    end = len(seq) if end is None else end + 1

    def max_down(name):
        y = seq.joint(name)[start:end, 1]
        return float(np.diff(y).max()) if len(y) > 1 else 0.0

    return "right" if max_down("r_wrist") >= max_down("l_wrist") else "left"


def contact_elbow(seq: PoseSequence, c: int, side: str) -> float:
    """타점 팔꿈치 각도: 부드럽게 하기 전 좌표로, 타점과 앞뒤 한 장면 중 때리는 팔이 가장 펴진 값.

    때리는 팔은 한 장면에 크게 움직여 5장면 평균을 내면 펴진 팔도 굽은 것처럼 나온다(예: 실제 160°가 110°).
    타점을 한 장면쯤 어긋나게 잡아도 팔을 끝까지 뻗은 순간을 놓치지 않게 앞뒤 한 장면도 본다.
    """
    raw = seq.raw if seq.raw is not None and len(seq.raw) == len(seq) else seq.points
    p = side[0]
    sh, el, wr = (raw[:, LM[f"{p}_{j}"]] for j in ("shoulder", "elbow", "wrist"))
    near = range(max(0, c - 1), min(len(seq), c + 2))
    vals = [float(angle(sh[i], el[i], wr[i])) for i in near if wr[i, 1] < sh[i, 1]]   # 머리 위로 뻗은 장면만
    if not vals:
        vals = [float(angle(seq.joint(f"{p}_shoulder")[c], seq.joint(f"{p}_elbow")[c], seq.joint(f"{p}_wrist")[c]))]
    return max(vals)


COCKED = 0.8     # 손목이 가장 높은 장면인데 팔 곧음이 이보다 낮으면 아직 팔을 젖힌(코킹) 순간
REACHED = 0.85   # 팔을 뻗었다고 보는 곧음(어깨~손목 직선거리 / 위팔+아래팔)
REACH_WINDOW = 0.25


def _straight(P: np.ndarray, i: int, s: str) -> float:
    sh, el, wr = P[i, LM[f"{s}_shoulder"], :2], P[i, LM[f"{s}_elbow"], :2], P[i, LM[f"{s}_wrist"], :2]
    return float(np.linalg.norm(wr - sh) / max(np.linalg.norm(el - sh) + np.linalg.norm(wr - el), 1e-6))


def reach_contact(seq: PoseSequence, c: int, side: str, hi: int | None = None) -> int:
    """손목이 가장 높은 장면(c)에서 팔이 굽어 있으면 공을 치기 전 팔을 젖힌 순간이다.

    빠르게 휘두르는 팔은 흐려져 자세 추정이 공을 맞히는 장면에서 손목을 놓치곤 한다(손목이 갑자기 어깨 아래로).
    그러면 '손목이 가장 높은 순간'은 팔을 젖힌 순간이 되어 실제 타점보다 0.1~0.2초 이르다.
    타점은 팔을 뻗은 순간이므로, 그 뒤 REACH_WINDOW초 안에서 팔이 처음 곧게 펴진 장면으로 옮긴다.
    팔 곧음은 부드럽게 하기 전 좌표로 잰다(5장면 평균은 굽은 팔과 뻗은 팔을 섞는다).
    """
    raw = seq.raw if seq.raw is not None and len(seq.raw) == len(seq) else seq.points
    s = side[0]
    if _straight(raw, c, s) >= COCKED:
        return c
    hi = len(seq) - 1 if hi is None else min(hi, len(seq) - 1)
    for i in range(c + 1, min(hi, c + int(REACH_WINDOW * seq.fps)) + 1):
        if seq.detected[i] and _straight(raw, i, s) >= REACHED:
            return i
    return c


def body_scale(seq: PoseSequence) -> np.ndarray:
    """프레임별 몸통 길이(어깨 중앙~엉덩이 중앙). 선수가 카메라와 가까워지거나 멀어져도 비율 유지."""
    mid_sh = midpoint(seq.joint("l_shoulder"), seq.joint("r_shoulder"))
    mid_hip = midpoint(seq.joint("l_hip"), seq.joint("r_hip"))
    return np.maximum(rolling_median(dist(mid_sh, mid_hip), int(seq.fps * 0.5)), 1.0)


CORE_WINDOW = 0.6      # 초: 타점을 찾을 '높이 떠 있는' 구간은 이 기준으로(도약·착지 근처 팔 동작 제외)
GROUND_WINDOW = 1.0    # 초: 앞뒤 이만큼 안에서 지면 높이를 찾는다. 높이 뛰면 체공이 0.9초쯤이라
                       # 이보다 짧으면 공중 가운데쯤에서야 '떴다'고 보고 도약·착지를 늦게/이르게 잡는다


def ankle_lift(seq: PoseSequence, window: float = GROUND_WINDOW) -> np.ndarray:
    """프레임별 발 높이(앞뒤 window초 지면 기준, 몸통 길이 비율)."""
    ankle_y = np.maximum(seq.joint("l_ankle")[:, 1], seq.joint("r_ankle")[:, 1])  # 더 낮은 발
    return local_lift(ankle_y, int(window * seq.fps)) / body_scale(seq)


def hip_lift(seq: PoseSequence, window: float = GROUND_WINDOW) -> np.ndarray:
    """프레임별 엉덩이가 뜬 정도(앞뒤 기준, 몸통 길이 비율). 점프 때 발보다 조금 크게 움직여 0.8을 곱한다."""
    hip_y = (seq.joint("l_hip")[:, 1] + seq.joint("r_hip")[:, 1]) / 2
    return 0.8 * local_lift(hip_y, int(window * seq.fps)) / body_scale(seq)


def camera_view(seq: PoseSequence, frames: slice | None = None) -> str:
    """어깨 폭/몸통 길이로 촬영 방향 추정. 측면이면 두 어깨가 겹쳐 작게 보인다."""
    sel = frames or slice(None)
    width = dist(seq.joint("l_shoulder")[sel], seq.joint("r_shoulder")[sel])
    ratio = float(np.median(width / body_scale(seq)[sel]))
    if ratio < 0.4:
        return "side"
    if ratio < 0.7:
        return "oblique"
    return "front_back"


def find_phases(seq: PoseSequence) -> tuple[Phases, str, list[str]]:
    """점프 구간을 먼저 찾고, 그 안에서 때리는 팔과 타점을 찾는다."""
    warnings: list[str] = []
    n, fps = len(seq), seq.fps
    lift, short = ankle_lift(seq), ankle_lift(seq, CORE_WINDOW)
    if lift.max() <= 0.10:
        # 발로는 점프가 안 보임(겹친 선수 다리가 붙었거나 발이 가려짐) → 엉덩이 높이로 찾는다
        hip = hip_lift(seq)
        if hip.max() > 0.15:
            lift, short = hip, hip_lift(seq, CORE_WINDOW)
            warnings.append("발이 잘 보이지 않아 엉덩이 높이로 점프 순간을 찾았습니다.")
    ph = Phases()
    ph.peak = int(np.argmax(short)) if short.max() > 0.10 else int(np.argmax(lift))

    def air_span(lv, top):
        """top이 든 공중 구간(발이 앞뒤 지면보다 몸통 길이의 10% 넘게 뜬 구간) (시작, 끝) 또는 None."""
        air = lv > 0.10
        if not air[top]:
            return None
        t = top
        while t > 0 and air[t - 1]:
            t -= 1
        e = top
        while e < n - 1 and air[e + 1]:
            e += 1
        return t, e

    span = air_span(lift, int(np.argmax(lift))) or air_span(lift, ph.peak)
    if span is not None:
        ph.takeoff = span[0]
        ph.landing = span[1] + 1 if span[1] < n - 1 else None
        if ph.landing is None:
            warnings.append("착지 장면이 영상에 없습니다. 착지까지 찍으면 착지 자세도 분석할 수 있습니다.")
    else:
        warnings.append("점프(발이 지면에서 떨어진 구간)를 찾지 못했습니다. 발이 화면에 보이도록 촬영해 주세요.")

    # 때리는 팔과 타점: 몸이 높이 떠 있는 동안(짧은 기준으로 본 공중 구간, 없으면 전체)에서
    # 가장 빠른 하향 스윙 직전, 손목이 가장 높은 순간. 도약·착지 근처의 팔 움직임은 섞지 않는다.
    core = air_span(short, ph.peak) if short.max() > 0.10 else None
    a0, a1 = core if core is not None else (ph.takeoff or 0, ph.landing if ph.landing is not None else n - 1)
    if core is not None and core[1] < n - 1:
        a1 = core[1] + 1
    side = hitting_side(seq, a0, a1)
    wrist_y = seq.joint(f"{side[0]}_wrist")[:, 1]
    down = np.r_[0, np.diff(wrist_y)]
    fastest = a0 + int(np.argmax(down[a0:a1 + 1]))
    a = max(a0, fastest - int(0.25 * fps))
    ph.contact = a + int(np.argmin(wrist_y[a:fastest + 1]))
    ph.contact = reach_contact(seq, ph.contact, side, a1)
    ph.contact = snap_contact(seq, ph.contact, 0.25, max(0, a0 - int(0.1 * fps)), a1)

    if ph.takeoff is not None:
        knees = _knee_angles(seq)
        start = max(0, ph.takeoff - int(1.0 * fps))
        if ph.takeoff - start >= 2:
            ph.load = start + int(np.argmin(knees[start:ph.takeoff + 1]))
        else:
            warnings.append("도약 전 준비 동작이 영상에 충분히 담기지 않았습니다.")
    return apply_moments(ph, seq), side, warnings


def analyze_spike(seq: PoseSequence) -> SpikeAnalysis:
    fps = seq.fps
    warnings: list[str] = []
    if seq.note:
        warnings.append(seq.note)
    if seq.detection_rate < 0.6:
        warnings.append(
            f"선수 인식률이 낮습니다({seq.detection_rate:.0%}). 선수 전신이 화면에 크게 나오도록 찍어 주세요."
        )

    ph, side, w = find_phases(seq)
    p = side[0]
    warnings += w

    shoulder = seq.joint(f"{p}_shoulder")
    elbow = seq.joint(f"{p}_elbow")
    wrist = seq.joint(f"{p}_wrist")
    mid_hip = midpoint(seq.joint("l_hip"), seq.joint("r_hip"))
    scale = body_scale(seq)
    torso = float(np.median(scale))
    knees = _knee_angles(seq)
    metrics: list[Metric] = []

    # 1) 도약 전 무릎 굽힘
    if ph.load is not None:
        v = float(knees[ph.load])
        st = _grade(v, (90, 130), (75, 145))
        if st == "good":
            fb = f"도약 전 무릎을 {v:.0f}°까지 적절히 굽혀 힘을 잘 모았습니다."
        elif v > 130:
            fb = f"도약 전 무릎 각도가 {v:.0f}°로 덜 굽혀져 점프 힘을 충분히 모으지 못했습니다."
        else:
            fb = f"도약 전 무릎 각도가 {v:.0f}°로 너무 깊게 앉아 도약이 느려질 수 있습니다."
        metrics.append(Metric(
            "knee_load", "도약 전 무릎 굽힘", v, "°", st, "90~130°", fb,
            "마지막 두 스텝(오른손잡이: 오른발-왼발)에서 엉덩이를 뒤로 빼며 무릎을 90~120°까지 굽힌 뒤 "
            "팔 스윙과 함께 폭발적으로 뛰어오르세요.",
            ph.load, 2,
        ))

    # 2) 팔 백스윙(도약 직전 두 팔을 뒤로 젖혔는지)
    if ph.load is not None and ph.takeoff is not None:
        direction = np.sign(mid_hip[ph.takeoff, 0] - mid_hip[0, 0]) or 1.0
        a = max(0, ph.load - int(0.4 * fps))
        wrists_x = (seq.joint("l_wrist")[:, 0] + seq.joint("r_wrist")[:, 0]) / 2
        behind = -(wrists_x[a:ph.takeoff + 1] - mid_hip[a:ph.takeoff + 1, 0]) * direction / scale[a:ph.takeoff + 1]
        v = float(behind.max())
        st = _grade(v, (0.3, 9), (0.05, 9))
        fb = ("도약 전 두 팔을 뒤로 크게 젖혀 점프에 반동을 잘 활용했습니다." if st == "good"
              else "도약 전 두 팔을 뒤로 충분히 젖히지 않아 팔 반동을 활용하지 못하고 있습니다.")
        if abs(mid_hip[ph.takeoff, 0] - mid_hip[0, 0]) < 0.3 * torso:
            st, fb = "unknown", "도움닫기 방향을 판단하기 어려워 팔 백스윙은 평가하지 않았습니다."
        metrics.append(Metric(
            "arm_backswing", "도약 전 팔 백스윙", v, "몸통 비율", st, "몸통 길이의 0.3배 이상 뒤로", fb,
            "마지막 스텝을 밟을 때 두 팔을 엉덩이 뒤로 길게 뻗었다가, 도약과 동시에 앞·위로 힘차게 끌어올리세요.",
            ph.load, 3,
        ))

    # 3) 점프 높이(발 들림 / 다리 길이)
    if ph.takeoff is not None:
        v = float(ankle_lift(seq)[ph.peak])
        st = _grade(v, (0.45, 9), (0.27, 9))
        fb = (f"발이 몸통 길이의 {v:.0%}만큼 떠올라 점프 높이가 좋습니다." if st == "good"
              else f"발이 몸통 길이의 {v:.0%}만큼 떠올랐습니다. 점프 높이를 더 키울 여지가 있습니다.")
        metrics.append(Metric(
            "jump_height", "점프 높이", v * 100, "% (몸통 길이 대비)", st, "45% 이상", fb,
            "도움닫기 마지막 스텝을 길고 빠르게 가져가고, 무릎 굽힘과 팔 스윙을 동시에 써서 위로 뛰세요. "
            "평소 스쿼트 점프·박스 점프로 하체 탄력을 키우면 좋습니다.",
            ph.peak, 4,
        ))

    # 4) 타점 전 '활 당기기' 자세: 때리는 팔꿈치가 어깨 높이 이상
    if ph.takeoff is not None and ph.contact > ph.takeoff:
        lift = (shoulder[ph.takeoff:ph.contact, 1] - elbow[ph.takeoff:ph.contact, 1]) / scale[ph.takeoff:ph.contact]
        i = ph.takeoff + int(np.argmax(lift))
        v = float(lift.max())
        st = _grade(v, (0.1, 9), (-0.05, 9))
        fb = ("스윙 전 팔꿈치를 어깨보다 높이 들어 올려 활 당기기 자세를 잘 만들었습니다." if st == "good"
              else "스윙 전 팔꿈치가 어깨보다 낮아 활 당기기 자세가 부족합니다. 스윙 힘이 약해지고 어깨에 부담이 갈 수 있습니다.")
        metrics.append(Metric(
            "elbow_cocking", "스윙 전 팔꿈치 높이(활 당기기)", v, "몸통 비율", st, "어깨보다 몸통 0.1배 이상 위", fb,
            "공중에서 때리는 팔의 팔꿈치를 귀 높이 이상으로 뒤로 끌어올리고, 반대 팔은 공을 가리키며 앞으로 뻗으세요.",
            int(i), 3,
        ))

    # 5) 타점에서 팔꿈치 펴짐
    c = ph.contact
    v = contact_elbow(seq, c, side)
    st = _grade(v, (155, 180), (140, 180))
    fb = (f"타점에서 팔을 {v:.0f}°로 거의 끝까지 펴서 높은 타점을 잡았습니다." if st == "good"
          else f"타점에서 팔꿈치 각도가 {v:.0f}°로 팔이 덜 펴진 상태에서 공을 치고 있습니다.")
    metrics.append(Metric(
        "elbow_contact", "타점 팔꿈치 펴짐", v, "°", st, "155° 이상", fb,
        "공을 머리 앞 위쪽 가장 높은 지점에서 팔을 쭉 뻗어 때리세요. 벽 앞에서 팔을 끝까지 편 상태로 "
        "손바닥 스냅만 쓰는 '벽 때리기' 연습이 도움이 됩니다.",
        c, 1,
    ))

    # 6) 타점 팔 각도(수직에서 벗어난 정도)
    v = float(angle_from_vertical_up(shoulder[c], wrist[c]))
    st = _grade(v, (0, 25), (0, 40))
    fb = (f"타점에서 팔이 수직에서 {v:.0f}°로 높게 뻗어 있습니다." if st == "good"
          else f"타점에서 팔이 수직에서 {v:.0f}° 기울어 타점이 낮거나 몸 옆으로 벌어져 있습니다.")
    metrics.append(Metric(
        "arm_reach", "타점 높이(팔 각도)", v, "° (수직 기준)", st, "수직에서 25° 이내", fb,
        "토스된 공이 때리는 쪽 어깨 앞 위에 오도록 도움닫기 위치를 맞추고, 팔을 귀 옆으로 높이 뻗어 치세요.",
        c, 1,
    ))

    # 7) 타이밍: 점프 최고점 대비 타점 시점
    if ph.takeoff is not None:
        dt = (ph.contact - ph.peak) / fps
        st = _grade(abs(dt), (0, 0.08), (0, 0.15))
        if st == "good":
            fb = "점프 최고점 근처에서 공을 때려 타이밍이 좋습니다."
        elif dt < 0:
            fb = f"점프 최고점보다 {abs(dt):.2f}초 빨리 공을 때렸습니다. 아직 올라가는 중에 치고 있습니다."
        else:
            fb = f"점프 최고점보다 {dt:.2f}초 늦게 공을 때렸습니다. 내려오면서 치고 있습니다."
        metrics.append(Metric(
            "contact_timing", "타점 타이밍", dt, "초 (최고점 기준)", st, "최고점 ±0.08초", fb,
            "세터의 토스가 최고점에 이를 때 마지막 스텝을 시작하도록 도움닫기 출발 시점을 조절하세요. "
            "늦게 치면 출발을 조금 빨리, 빨리 치면 조금 늦게 출발합니다.",
            ph.contact, 2,
        ))

    # 8) 착지 무릎 굽힘
    if ph.landing is not None:
        b = min(len(seq), ph.landing + int(0.4 * fps) + 1)
        i = ph.landing + int(np.argmin(knees[ph.landing:b]))
        v = float(knees[i])
        st = _grade(v, (0, 150), (0, 165))
        fb = ("착지할 때 무릎을 충분히 굽혀 충격을 잘 흡수했습니다." if st == "good"
              else f"착지할 때 무릎이 {v:.0f}°로 거의 펴진 채 내려와 무릎·발목 부상 위험이 있습니다.")
        metrics.append(Metric(
            "landing_knee", "착지 무릎 굽힘", v, "°", st, "150° 이하로 굽혀 착지", fb,
            "두 발로 동시에, 발 앞쪽부터 닿으며 무릎과 엉덩이를 굽혀 착지하세요. 박스 위에서 뛰어내려 "
            "조용히 착지하는 연습이 효과적입니다.",
            int(i), 1,
        ))

    # 촬영 방향·인식 품질에 따른 신뢰도
    a0 = ph.takeoff if ph.takeoff is not None else 0
    a1 = ph.landing if ph.landing is not None else len(seq) - 1
    view = camera_view(seq, slice(a0, a1 + 1))
    angle_keys = {"knee_load", "arm_backswing", "elbow_cocking", "elbow_contact", "arm_reach", "landing_knee"}
    if view != "side":
        warnings.append(
            "측면이 아닌 방향(정면·후면·대각선)에서 찍혀 팔·무릎 각도가 실제와 다르게 보일 수 있습니다. "
            "각도 지표는 참고용으로 보세요. 정확한 분석을 위해 네트와 나란한 옆쪽에서 찍어 주세요."
        )
    arm_ids = [f"{p}_shoulder", f"{p}_elbow", f"{p}_wrist"]
    # 측면이 아니면 화면 속 높이·시점이 원근 때문에 왜곡된다: 점프 높이·타이밍·착지도 참고용
    depth_keys = {"jump_height", "contact_timing", "landing_knee"}
    for m in metrics:
        if m.key == "jump_height" and m.value is not None and m.value > 150:
            m.status = "unknown"
            m.feedback = "선수가 카메라에서 멀어지며 점프해 점프 높이를 측정할 수 없었습니다."
        low = view != "side" and (m.key in angle_keys or m.key in depth_keys)
        if m.frame is not None and m.key in angle_keys:
            v = seq.visibility[m.frame, [LM[j] for j in arm_ids]]
            if seq.detected[m.frame] and v.min() < 0.5 and m.key in ("elbow_contact", "arm_reach", "elbow_cocking"):
                low = True
        if low:
            m.confidence = "low"
    return SpikeAnalysis(hitting_arm=side, phases=ph, metrics=metrics, warnings=warnings, view=view)
