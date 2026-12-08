"""분석할 수 있는 기술 목록. 기술마다 분석 함수와 영상 구간 잡는 법이 다르다."""

from __future__ import annotations

from dataclasses import replace

from .block import analyze_block
from .receive import analyze_receive
from .serve import KIND_NAME, analyze_serve
from .setting import analyze_set
from .spike import analyze_spike

SKILLS = {
    "spike": {"name": "스파이크", "analyze": analyze_spike},
    "serve": {"name": "서브", "analyze": analyze_serve},
    "receive": {"name": "리시브", "analyze": analyze_receive},
    "block": {"name": "블로킹", "analyze": analyze_block},
    "toss": {"name": "토스", "analyze": analyze_set},
}
DEFAULT = "spike"


def skill_name(skill: str, kind: str = "") -> str:
    return KIND_NAME.get(kind) or SKILLS.get(skill, SKILLS[DEFAULT])["name"]


# 다리(무릎·발목)를 보고 재는 항목. 다리가 화면 밖이면 위치를 추측한 값이라 평가하지 않는다
LEG_METRICS = {"knee_load", "jump_height", "landing_knee", "serve_weight_shift", "serve_jump_height",
               "serve_landing_knee", "receive_ready_knee", "receive_contact_knee", "block_knee", "block_jump",
               "block_drift", "block_landing", "set_legs"}
LEG_IDS = [25, 26, 27, 28]       # 무릎·발목


def _hide_unseen_legs(analysis, seq):
    hidden = False
    for m in analysis.metrics:
        if m.key not in LEG_METRICS or m.frame is None or m.status == "unknown":
            continue
        a, b = max(0, m.frame - 3), min(len(seq), m.frame + 4)
        vis = seq.visibility[a:b][:, LEG_IDS]
        if vis.size and float(vis.mean()) < 0.5:
            m.status, m.confidence = "unknown", "high"
            m.feedback = "무릎·발이 화면에 잘 보이지 않아 평가하지 않았습니다."
            hidden = True
    if hidden:
        analysis.warnings.append("다리(무릎·발)가 화면 밖이거나 가려져 다리 관련 항목은 평가하지 않았습니다. "
                                 "발끝까지 화면에 들어오게 조금 떨어져서 찍으면 모든 항목을 볼 수 있어요.")
    return analysis


def analyze(seq, skill: str = DEFAULT):
    a = _hide_unseen_legs(SKILLS.get(skill, SKILLS[DEFAULT])["analyze"](seq), seq)
    a.ball_contact = a.phases.contact is not None and a.phases.contact in seq.ball_contacts
    return a


VIEW_NOTE = ("옆이 아닌 방향(뒤·앞·대각선)에서 찍혀, 무릎·팔 각도는 화면 속 모습 대신 3D 자세 추정으로 계산했어요. "
             "'3D 추정' 항목은 옆에서 찍었을 때보다 ±10~15° 정도 오차가 있을 수 있어요.")


ARM_KEYS = ("elbow_contact", "arm_reach", "elbow_cocking")


def _keep_2d_arm(first, second, seq, world) -> set[str]:
    """때리는 팔 지표 중 3D를 믿을 수 없는 것은 2D 값(참고용)으로 되돌린다. 되돌린 지표 이름을 돌려준다.

    - 3D 팔이 접혀 나온 장면(view3d.arm_collapsed)의 팔 지표는 2D 값으로.
    - 재는 구간에 3D가 없는(앞뒤로 메운) 장면이 많으면 2D 값으로: 스윙 전 팔꿈치 높이는 도약~타점 전체,
      다른 팔 지표는 그 장면 앞뒤 두 장면을 본다.
    - 타점 팔꿈치는 2D가 더 펴져 있으면 2D로: 곧게 편 팔은 어느 방향에서 찍어도 화면에 곧게 보인다."""
    from .view3d import arm_collapsed, world_missing

    ph = second.phases

    flat = {m.key: m for m in first.metrics}
    kept = set()
    for k, m in enumerate(second.metrics):
        a = flat.get(m.key)
        if m.key not in ARM_KEYS or a is None or a.value is None:
            continue
        if m.key == "elbow_cocking" and ph.takeoff is not None and ph.contact is not None:
            span = (ph.takeoff, ph.contact)
        else:
            span = (m.frame - 2, m.frame + 2) if m.frame is not None else None
        bad = m.frame is not None and arm_collapsed(seq, world, m.frame, first.hitting_arm, second.hitting_arm)
        bad = bad or (span is not None and world_missing(world, *span))
        straighter = m.key == "elbow_contact" and m.value is not None and a.value > m.value
        if bad or straighter or m.value is None:
            second.metrics[k] = a
            kept.add(m.key)
    return kept


def analyze_any_view(seq, skill: str = DEFAULT, frames=None, precise: bool = False, on_progress=None, world=None):
    """옆이 아닌 방향에서 찍었으면 3D 자세로 만든 가상 측면 영상으로 다시 분석한다(실패하면 원래 결과).

    world: 이미 구한 3D 좌표(풀샷 추적 등) 또는 그것을 돌려주는 함수. 없으면 선수 주변을 잘라 새로 구한다.
    """
    first = analyze(seq, skill)
    if first.view == "side" or (frames is None and world is None):
        return first
    try:
        from .view3d import align_world, virtual_side, world_landmarks

        if world is None:
            world = world_landmarks(frames, seq, precise, on_progress)
        elif callable(world):      # 저장해 둔 결과가 있으면 그걸 쓰고, 없을 때만 계산하는 함수
            world = world()
        world, _ = align_world(seq, world)    # 3D에서 좌우가 뒤바뀐 장면을 화면 기준으로 되돌린다
        vseq = virtual_side(seq, world)
    except Exception:              # 3D 추정이 실패해도 원래 결과는 보여 준다
        import traceback
        traceback.print_exc()
        return first
    if vseq is None:
        return first
    if skill == "spike" and first.phases.contact is not None and "contact" not in vseq.moments:
        # 공을 맞히는 순간(시각)은 화면에서 직접 보이는 손 움직임으로 찾은 것이 낫다. 3D는 빠르게 휘두르는
        # 팔을 더 자주 놓쳐 타점을 앞당기곤 한다(팔을 젖힌 순간을 곧게 뻗은 팔로 봄). 3D로는 각도만 잰다
        vseq = replace(vseq, moments={**vseq.moments, "contact": first.phases.contact})
    second = analyze(vseq, skill)
    kept = _keep_2d_arm(first, second, seq, world)
    low_before = {m.key for m in first.metrics if m.confidence == "low"}
    for m in second.metrics:
        if m.key in low_before and m.key not in kept and m.status != "unknown":
            m.confidence = "3d"
    second.view = first.view
    second.view3d = True
    view_words = ("측면이 아닌", "옆이 아닌", "옆에서 찍")
    second.warnings = [w for w in first.warnings if not any(v in w for v in view_words)] + \
        [w for w in second.warnings if w not in first.warnings] + [VIEW_NOTE]
    return second
