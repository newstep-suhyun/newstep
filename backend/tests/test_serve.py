from volleycoach.annotate import save_keyframes
from volleycoach.report import build_report
from volleycoach.serve import analyze_serve
from volleycoach.skills import analyze, skill_name
from volleycoach.template_coach import LIBRARY, template_feedback

from .synthetic import make_serve


def statuses(a):
    return {m.key: m.status for m in a.metrics}


def test_good_float_serve():
    a = analyze_serve(make_serve(good=True))
    assert a.skill == "serve" and a.kind == "float" and a.hitting_arm == "right"
    assert a.phases.toss < a.phases.contact < a.phases.follow
    assert abs(a.phases.contact - 24) <= 1
    assert all(st == "good" for st in statuses(a).values()), statuses(a)


def test_bad_float_serve_flags_problems():
    s = statuses(analyze_serve(make_serve(good=False)))
    for key in ("serve_toss_arm", "serve_elbow_cocking", "serve_elbow_contact", "serve_body_lean",
                "serve_weight_shift", "serve_float_stop"):
        assert s[key] == "improve", (key, s)


def test_jump_serve_detected():
    a = analyze_serve(make_serve(good=True, jump=True))
    assert a.kind == "jump"
    assert [k for k, _ in a.phase_order] == ["toss", "takeoff", "contact", "landing"]
    s = statuses(a)
    assert "serve_weight_shift" not in s and s["serve_jump_height"] == "good" and s["serve_contact_timing"] == "good"


def test_every_serve_metric_has_coaching():
    for good, jump in ((True, False), (False, False), (True, True)):
        for m in analyze_serve(make_serve(good=good, jump=jump)).metrics:
            assert m.key in LIBRARY, m.key


def test_serve_report_and_feedback(tmp_path):
    seq = make_serve(good=False)
    a = analyze(seq, "serve")
    import numpy as np
    frames = [np.full((seq.height, seq.width, 3), 90, np.uint8) for _ in range(len(seq))]
    images = save_keyframes(frames, seq, a, tmp_path)
    assert {"toss", "contact", "follow"} <= set(images)
    report = build_report(a, seq, images)
    report["skill_name"] = skill_name(a.skill, a.kind)
    assert report["skill"] == "serve" and report["kind"] == "float"
    assert [p["key"] for p in report["phase_order"]] == ["toss", "contact", "follow"]
    fb = template_feedback(report)
    assert fb.improvements and "스파이크" not in fb.summary
    assert "착지" not in " ".join(fb.filming_tips)        # 플로터 서브에는 착지 장면이 없다
