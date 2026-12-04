import numpy as np

from volleycoach.annotate import save_keyframes
from volleycoach.receive import analyze_receive
from volleycoach.report import build_report
from volleycoach.skills import analyze, skill_name
from volleycoach.template_coach import LIBRARY, template_feedback

from .synthetic import make_receive


def statuses(a):
    return {m.key: m.status for m in a.metrics}


def test_good_receive():
    a = analyze_receive(make_receive(good=True))
    assert a.skill == "receive"
    assert a.phases.ready < a.phases.contact < a.phases.follow
    assert abs(a.phases.contact - 30) <= 1
    assert all(st == "good" for st in statuses(a).values()), statuses(a)


def test_bad_receive_flags_problems():
    s = statuses(analyze_receive(make_receive(good=False)))
    for key in ("receive_ready_knee", "receive_contact_knee", "receive_platform", "receive_swing", "receive_lean"):
        assert s[key] == "improve", (key, s)
    assert s["receive_hands"] in ("ok", "improve")


def test_receive_report_and_feedback(tmp_path):
    seq = make_receive(good=False)
    a = analyze(seq, "receive")
    for m in a.metrics:
        assert m.key in LIBRARY, m.key
    frames = [np.full((seq.height, seq.width, 3), 90, np.uint8) for _ in range(len(seq))]
    images = save_keyframes(frames, seq, a, tmp_path)
    assert {"ready", "contact", "follow"} <= set(images)
    report = build_report(a, seq, images)
    report["skill_name"] = skill_name(a.skill, a.kind)
    assert [p["key"] for p in report["phase_order"]] == ["ready", "contact", "follow"]
    fb = template_feedback(report)
    assert fb.improvements and "스파이크" not in fb.summary + fb.focus_next_session
    assert "착지" not in " ".join(fb.filming_tips)
