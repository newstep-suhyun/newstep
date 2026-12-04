from volleycoach.diagnosis import CAUSES, RULES
from volleycoach.template_coach import LIBRARY, template_feedback

from .test_template_coach import _report


def _m(key, value, status="improve", conf="high", name=None):
    return {"key": key, "name": name or key, "value": value, "status": status, "confidence": conf,
            "feedback": f"{key} 문제", "priority": 2, "unit": "", "reference": ""}


def test_every_metric_and_rule_has_cause_and_advice():
    assert {k for k, _ in CAUSES} == set(LIBRARY)
    for r in RULES:
        assert r.plan and r.search and r.check and "{symptoms}" in r.cause
        for t in r.needs + r.any_of:
            assert t.split(":")[0] in LIBRARY


def test_combined_symptoms_become_one_root_cause_card():
    report = {"skill": "receive", "skill_name": "리시브", "view": "side", "metrics": [
        _m("receive_contact_knee", 165, name="받는 순간 무릎"),
        _m("receive_swing", 60, name="팔 휘두름"),
        _m("receive_platform", 140, status="good"),
    ]}
    fb = template_feedback(report)
    top = fb.improvements[0]
    assert top.key == "receive_late_feet"
    assert set(top.covers) == {"receive_contact_knee", "receive_swing"}
    assert "보입니다" in top.cause and "'받는 순간 무릎'" in top.cause
    assert top.plan[0].startswith("1단계") and len(top.plan) >= 3
    kinds = {v.kind for v in top.videos}
    assert kinds == {"search", "shorts"} and all(v.url.startswith("https://www.youtube.com/") for v in top.videos)
    assert not any(i.related_metric == "receive_swing" for i in fb.improvements[1:])   # 한 번만 설명
    assert top.cause in fb.summary and top.check


def test_single_metric_card_still_has_cause_plan_videos():
    fb = template_feedback(_report(False))
    for imp in fb.improvements:
        assert imp.cause and imp.plan and imp.videos and imp.key


def test_swinging_receive_without_late_feet_gets_angle_diagnosis():
    report = {"skill": "receive", "skill_name": "리시브", "view": "side", "metrics": [
        _m("receive_swing", 70, name="팔 휘두름"), _m("receive_platform", 140, name="팔 펴짐"),
        _m("receive_contact_knee", 120, status="good")]}
    top = template_feedback(report).improvements[0]
    assert top.key == "receive_swing_control" and top.myth == "" and "각도" in top.how_to_fix
