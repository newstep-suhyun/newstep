"""분석할 수 있는 기술 목록. 기술마다 분석 함수와 영상 구간 잡는 법이 다르다."""

from __future__ import annotations

from .block import analyze_block
from .receive import analyze_receive
from .setting import analyze_set
from .serve import KIND_NAME, analyze_serve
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
    return _hide_unseen_legs(SKILLS.get(skill, SKILLS[DEFAULT])["analyze"](seq), seq)
