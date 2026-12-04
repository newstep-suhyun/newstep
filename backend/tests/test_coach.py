"""AI 코치 모듈 테스트: 실제 API 대신 가짜 클라이언트로 요청 형태와 응답 처리를 확인."""

from types import SimpleNamespace

import numpy as np
import pytest

from volleycoach.annotate import save_keyframes
from volleycoach.coach import CoachError, CoachFeedback, coach_feedback
from volleycoach.report import build_report
from volleycoach.spike import analyze_spike

from .synthetic import make_spike

SAMPLE = {
    "summary": "도약은 좋지만 타점이 낮습니다.",
    "strengths": [{"title": "도약 준비", "detail": "무릎을 110°까지 굽혔습니다."}],
    "improvements": [{
        "title": "팔 쭉 펴서 치기", "problem": "타점 팔꿈치 123°", "why_it_matters": "타점이 낮아집니다.",
        "how_to_fix": "팔꿈치를 귀 옆으로", "related_metric": "elbow_contact", "confidence": "high",
        "drill": {"name": "벽 때리기", "steps": ["벽 앞에 선다", "팔을 편 채 스냅"], "dose": "3세트 x 20회",
                  "youtube_search": "배구 스파이크 벽 때리기"},
    }],
    "focus_next_session": "팔을 끝까지 펴서 치기",
    "filming_tips": [],
}


class FakeMessages:
    def __init__(self, stop_reason="end_turn", parsed=True):
        self.stop_reason, self.parsed, self.kwargs = stop_reason, parsed, None

    def parse(self, **kwargs):
        self.kwargs = kwargs
        out = CoachFeedback.model_validate(SAMPLE) if self.parsed else None
        return SimpleNamespace(stop_reason=self.stop_reason, parsed_output=out)


def fake_client(**kw):
    m = FakeMessages(**kw)
    return SimpleNamespace(beta=SimpleNamespace(messages=m)), m


@pytest.fixture
def report_dir(tmp_path):
    seq = make_spike(good=False)
    a = analyze_spike(seq)
    frames = [np.full((seq.height, seq.width, 3), 90, np.uint8) for _ in range(len(seq))]
    images = save_keyframes(frames, seq, a, tmp_path)
    return build_report(a, seq, images), tmp_path


def test_request_contains_images_and_metrics(report_dir):
    report, d = report_dir
    client, m = fake_client()
    fb = coach_feedback(report, d, client=client)
    assert fb.improvements[0].drill.name == "벽 때리기"
    content = m.kwargs["messages"][0]["content"]
    assert sum(b["type"] == "image" for b in content) == 4
    assert "elbow_contact" in content[-1]["text"]
    assert m.kwargs["output_format"] is CoachFeedback
    assert m.kwargs["thinking"] == {"type": "adaptive"}


@pytest.mark.parametrize("kw", [{"stop_reason": "refusal"}, {"stop_reason": "max_tokens"}, {"parsed": False}])
def test_bad_responses_raise(report_dir, kw):
    report, d = report_dir
    client, _ = fake_client(**kw)
    with pytest.raises(CoachError):
        coach_feedback(report, d, client=client)
