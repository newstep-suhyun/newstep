import json

import numpy as np

from volleycoach.report import build_report
from volleycoach.spike import analyze_spike
from volleycoach.template_coach import LIBRARY, template_feedback

from .synthetic import make_spike


def _report(good):
    seq = make_spike(good=good)
    return json.loads(json.dumps(build_report(analyze_spike(seq), seq, {}), ensure_ascii=False))


def test_every_metric_has_advice():
    keys = {m["key"] for m in _report(True)["metrics"]} | {m["key"] for m in _report(False)["metrics"]}
    assert keys <= set(LIBRARY)


def test_bad_spike_gets_prioritised_fixes_with_drills():
    fb = template_feedback(_report(False))
    assert 1 <= len(fb.improvements) <= 3
    assert fb.improvements[0].related_metric == "landing_knee"      # 부상 위험 우선
    for imp in fb.improvements:
        assert imp.how_to_fix and imp.drill.steps and imp.drill.youtube_search
    assert fb.improvements[0].how_to_fix in fb.focus_next_session
    assert fb.improvements[0].title in fb.summary


def test_good_spike_is_praised():
    fb = template_feedback(_report(True))
    assert not fb.improvements
    assert len(fb.strengths) >= 6


def test_same_input_same_text_and_low_confidence_hedged():
    r = _report(False)
    assert template_feedback(r) == template_feedback(r)
    r["view"] = "oblique"
    for m in r["metrics"]:
        m["confidence"] = "low"
    fb = template_feedback(r)
    assert all(i.confidence == "low" and "참고" in i.problem for i in fb.improvements)
    assert fb.filming_tips
    assert "다시" in fb.focus_next_session
