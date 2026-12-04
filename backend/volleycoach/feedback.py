"""코칭 피드백 공통 형식. 템플릿 코치(무료)와 AI 코치(Claude)가 같은 형식을 반환한다."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Strength(BaseModel):
    title: str = Field(description="짧은 제목")
    detail: str = Field(description="무엇이 좋은지, 근거가 된 측정값이나 장면")


class Drill(BaseModel):
    name: str
    steps: list[str] = Field(description="따라 하기 쉬운 단계별 설명")
    dose: str = Field(description="세트·횟수 또는 시간")
    youtube_search: str = Field(description="이 드릴 영상을 찾을 유튜브 검색어(한국어)")


class Improvement(BaseModel):
    title: str
    problem: str = Field(description="무엇이 문제인지와 그 근거")
    why_it_matters: str
    how_to_fix: str = Field(description="동작에서 바로 고칠 수 있는 구체적 큐(cue)")
    drill: Drill
    related_metric: str = Field(description="관련 측정 항목 key, 없으면 빈 문자열")
    confidence: str = Field(description="high 또는 low (촬영 각도 등으로 불확실하면 low)")


class CoachFeedback(BaseModel):
    summary: str = Field(description="2~3문장 총평")
    strengths: list[Strength]
    improvements: list[Improvement] = Field(description="중요한 순서, 최대 3개")
    focus_next_session: str = Field(description="다음 연습에서 한 가지만 집중할 것")
    filming_tips: list[str] = Field(description="다음 촬영 때 분석 정확도를 높이는 팁, 필요 없으면 빈 목록")


def save_feedback(feedback: CoachFeedback, out_dir) -> "Path":
    from pathlib import Path

    path = Path(out_dir) / "coach.json"
    path.write_text(feedback.model_dump_json(indent=2), encoding="utf-8")
    return path
