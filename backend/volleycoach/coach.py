"""AI 코치: 측정 리포트와 핵심 장면 이미지를 Claude에 보내 한국어 코칭 피드백을 받는다.

측정은 규칙 기반 엔진(spike.py)이 하고, Claude는 그 숫자와 이미지를 근거로
선수가 이해하기 쉬운 설명·우선순위·연습 드릴을 만든다. 숫자를 지어내지 않도록
프롬프트에서 측정값과 신뢰도를 그대로 전달한다.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import anthropic
from pydantic import BaseModel, Field

MODEL = "claude-opus-5-5"
IMAGE_ORDER = ["load", "takeoff", "contact", "landing"]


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


SYSTEM_PROMPT = """당신은 경험 많은 배구 공격(스파이크) 코치입니다. 중·고등학생과 생활체육 선수에게
한국어로, 존댓말로, 짧고 구체적으로 피드백합니다.

입력으로 자세 인식 엔진이 측정한 리포트(JSON)와 동작 단계별 장면 이미지를 받습니다.
이미지에는 엔진이 그린 관절선이 있고 노란 선이 때리는 팔입니다.

원칙:
- 측정값과 이미지에서 확인되는 것만 말합니다. 리포트에 없는 숫자를 만들지 않습니다.
- confidence가 low인 측정값은 단정하지 말고 "영상상으로는 ~처럼 보입니다"처럼 말하고,
  해당 개선점의 confidence를 low로 표시합니다. status가 unknown인 항목은 평가하지 않습니다.
- 이미지에서 엔진의 관절 인식이 명백히 틀린 경우(관절선이 몸과 어긋남) 그 측정값은 무시하고
  filming_tips에 이유를 적습니다.
- 개선점은 효과가 큰 순서로 최대 3개만 고릅니다. 부상 위험(착지 등)이 확실하면 우선합니다.
- how_to_fix는 선수가 동작 중에 떠올릴 수 있는 한 줄 큐로 씁니다(예: "팔꿈치를 귀 옆으로").
- 드릴은 체육관이나 집에서 장비 없이 또는 공 하나로 할 수 있는 것을 우선합니다.
- 잘한 점이 있으면 반드시 먼저 인정합니다."""


def _image_block(path: Path) -> dict:
    data = base64.standard_b64encode(path.read_bytes()).decode("utf-8")
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def build_messages(report: dict, image_dir: Path) -> list[dict]:
    content: list[dict] = []
    images = report.get("images", {})
    labels = {"load": "도약 준비", "takeoff": "도약", "contact": "타점", "landing": "착지"}
    for phase in IMAGE_ORDER:
        name = images.get(phase)
        if name and (image_dir / name).exists():
            content.append({"type": "text", "text": f"[장면: {labels[phase]}]"})
            content.append(_image_block(image_dir / name))
    slim = {k: v for k, v in report.items() if k not in ("images", "strengths", "improvements")}
    content.append({
        "type": "text",
        "text": "측정 리포트(JSON):\n" + json.dumps(slim, ensure_ascii=False, indent=1)
                + "\n\n위 자료로 이 선수의 스파이크를 코칭해 주세요.",
    })
    return [{"role": "user", "content": content}]


class CoachError(RuntimeError):
    pass


def coach_feedback(report: dict, image_dir: str | Path, client: anthropic.Anthropic | None = None,
                   effort: str = "medium") -> CoachFeedback:
    """Claude로 코칭 피드백 생성. 자격 증명은 ANTHROPIC_API_KEY 등 환경에서 읽는다."""
    client = client or anthropic.Anthropic()
    response = client.beta.messages.parse(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        messages=build_messages(report, Path(image_dir)),
        thinking={"type": "adaptive"},
        output_config={"effort": effort},
        output_format=CoachFeedback,
        # 안전 분류기가 거절하면 서버가 다른 모델로 같은 요청을 다시 실행
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if response.stop_reason == "refusal":
        raise CoachError("AI 코치가 이 요청에 답하지 않았습니다.")
    if response.stop_reason == "max_tokens":
        raise CoachError("AI 코치 응답이 너무 길어 잘렸습니다.")
    if response.parsed_output is None:
        raise CoachError("AI 코치 응답을 해석하지 못했습니다.")
    return response.parsed_output


def save_feedback(feedback: CoachFeedback, out_dir: str | Path) -> Path:
    path = Path(out_dir) / "coach.json"
    path.write_text(feedback.model_dump_json(indent=2), encoding="utf-8")
    return path
