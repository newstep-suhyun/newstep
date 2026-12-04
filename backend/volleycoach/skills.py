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


def analyze(seq, skill: str = DEFAULT):
    return SKILLS.get(skill, SKILLS[DEFAULT])["analyze"](seq)
