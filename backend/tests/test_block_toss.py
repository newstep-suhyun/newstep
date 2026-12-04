import numpy as np
import pytest

from volleycoach.annotate import save_keyframes
from volleycoach.block import analyze_block
from volleycoach.report import build_report
from volleycoach.setting import analyze_set
from volleycoach.skills import SKILLS, analyze, skill_name
from volleycoach.template_coach import LIBRARY, template_feedback

from .synthetic import make_block, make_set


def statuses(a):
    return {m.key: m.status for m in a.metrics}


def test_good_block():
    a = analyze_block(make_block(good=True))
    assert a.skill == "block"
    ph = a.phases
    assert ph.ready < ph.takeoff < ph.contact < ph.landing
    assert all(st == "good" for st in statuses(a).values()), statuses(a)


def test_bad_block_flags_problems():
    s = statuses(analyze_block(make_block(good=False)))
    for key in ("block_ready_hands", "block_knee", "block_jump", "block_arms", "block_drift", "block_landing"):
        assert s[key] == "improve", (key, s)


def test_good_set():
    a = analyze_set(make_set(good=True))
    assert a.skill == "toss"
    assert a.phases.ready < a.phases.contact < a.phases.follow
    assert all(st == "good" for st in statuses(a).values()), statuses(a)


def test_bad_set_flags_problems():
    s = statuses(analyze_set(make_set(good=False)))
    assert s["set_hand_height"] == "improve" and s["set_legs"] == "improve"
    assert s["set_posture"] != "good"


@pytest.mark.parametrize("skill,make", [("block", make_block), ("toss", make_set)])
def test_report_and_feedback(tmp_path, skill, make):
    seq = make(good=False)
    a = analyze(seq, skill)
    for m in a.metrics:
        assert m.key in LIBRARY, m.key
    frames = [np.full((seq.height, seq.width, 3), 90, np.uint8) for _ in range(len(seq))]
    images = save_keyframes(frames, seq, a, tmp_path)
    keys = [k for k, _ in a.phase_order]
    assert set(keys) <= set(images) | {k for k in keys if getattr(a.phases, k) is None}
    report = build_report(a, seq, images)
    report["skill_name"] = skill_name(a.skill, a.kind)
    fb = template_feedback(report)
    assert fb.improvements and "스파이크" not in fb.summary + fb.focus_next_session


def test_all_skills_registered():
    assert set(SKILLS) == {"spike", "serve", "receive", "block", "toss"}
