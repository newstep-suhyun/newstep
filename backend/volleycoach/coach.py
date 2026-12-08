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

from .feedback import CoachFeedback

MODEL = "claude-opus-5-5"
IMAGE_ORDER = ["load", "takeoff", "contact", "landing"]


SYSTEM_PROMPT = """당신은 경험 많은 배구 기술(스파이크·서브 등) 코치입니다. 중·고등학생과 생활체육 선수에게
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
- 잘한 점이 있으면 반드시 먼저 인정합니다.
- 지난 기록이 함께 오면, 좋아진 항목은 구체적으로 칭찬하고(예: "3주 전보다 점프가 9cm 높아졌어요"),
  여러 번 계속 나온 과제는 "꾸준히 남아 있는 과제"라고 짚어 우선순위를 높입니다. 촬영 각도가 다르면
  값이 달라질 수 있으니 작은 차이는 단정하지 않습니다.
- reps(같은 영상 속 여러 번의 같은 동작 비교)가 있으면, 측정값은 ★ 대표 동작(primary) 기준이지만
  동작마다 크게 달라지는 항목(min과 max 차이가 큰 것)은 "매번 일정하지 않은 점"으로 짚고,
  가장 좋았던 동작(best)과 아쉬웠던 동작(worst)을 시각으로 알려 줍니다. 한 번만 나온 실수는 단정하지 않습니다.
- summary와 focus_next_session은 소리 내어 읽어 줄 수 있게, 기호나 괄호 없이 자연스러운 말투로 씁니다."""


def _image_block(path: Path) -> dict:
    data = base64.standard_b64encode(path.read_bytes()).decode("utf-8")
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def build_messages(report: dict, image_dir: Path, past: list | None = None) -> list[dict]:
    content: list[dict] = []
    images = report.get("images", {})
    order = [(p["key"], p["label"]) for p in report.get("phase_order") or []] or \
        list(zip(IMAGE_ORDER, ["도약 준비", "도약", "타점", "착지"]))
    for phase, label in order:
        name = images.get(phase)
        if name and (image_dir / name).exists():
            content.append({"type": "text", "text": f"[장면: {label}]"})
            content.append(_image_block(image_dir / name))
    slim = {k: v for k, v in report.items() if k not in ("images", "strengths", "improvements")}
    if past:
        content.append({"type": "text", "text": "같은 선수·같은 기술의 지난 기록(최근 것부터, 선수 기기에 저장된 요약):\n"
                        + json.dumps(past, ensure_ascii=False, indent=1)})
    content.append({
        "type": "text",
        "text": "측정 리포트(JSON):\n" + json.dumps(slim, ensure_ascii=False, indent=1)
                + f"\n\n위 자료로 이 선수의 {report.get('skill_name') or '스파이크'}를 코칭해 주세요.",
    })
    return [{"role": "user", "content": content}]


class CoachError(RuntimeError):
    pass


def coach_feedback(report: dict, image_dir: str | Path, client: anthropic.Anthropic | None = None,
                   effort: str = "medium", past: list | None = None) -> CoachFeedback:
    """Claude로 코칭 피드백 생성. 자격 증명은 ANTHROPIC_API_KEY 등 환경에서 읽는다."""
    client = client or anthropic.Anthropic()
    response = client.beta.messages.parse(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        messages=build_messages(report, Path(image_dir), past),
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
