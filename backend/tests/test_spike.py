import numpy as np

from volleycoach.annotate import save_keyframes
from volleycoach.geometry import angle, angle_from_vertical_up
from volleycoach.report import build_report
from volleycoach.spike import analyze_spike

from .synthetic import make_spike


def statuses(analysis):
    return {m.key: m.status for m in analysis.metrics}


def test_geometry():
    assert np.isclose(angle(np.array([1.0, 0]), np.array([0.0, 0]), np.array([0.0, 1])), 90)
    assert np.isclose(angle_from_vertical_up(np.array([0.0, 0]), np.array([0.0, -5])), 0)


def test_phases_good_spike():
    a = analyze_spike(make_spike(good=True))
    ph = a.phases
    assert a.hitting_arm == "right"
    assert ph.load < ph.takeoff < ph.peak < ph.landing
    assert abs(ph.contact - ph.peak) <= 2
    assert 23 <= ph.load <= 27


def test_good_spike_is_mostly_good():
    s = statuses(analyze_spike(make_spike(good=True)))
    for key in ("knee_load", "elbow_contact", "arm_reach", "contact_timing", "landing_knee",
                "elbow_cocking", "jump_height", "arm_backswing"):
        assert s[key] == "good", (key, s)


def test_bad_spike_flags_problems():
    a = analyze_spike(make_spike(good=False))
    assert a.hitting_arm == "right"
    s = statuses(a)
    for key in ("knee_load", "elbow_contact", "arm_reach", "contact_timing", "landing_knee"):
        assert s[key] == "improve", (key, s)
    assert s["elbow_cocking"] != "good"
    assert s["jump_height"] != "good"


def test_report_and_images(tmp_path):
    seq = make_spike(good=False)
    a = analyze_spike(seq)
    frames = [np.full((seq.height, seq.width, 3), 90, np.uint8) for _ in range(len(seq))]
    images = save_keyframes(frames, seq, a, tmp_path)
    assert {"load", "takeoff", "contact", "landing", "summary"} <= set(images)
    r = build_report(a, seq, images)
    assert r["improvements"] and r["improvements"][0]["how"]
    assert r["phases"]["contact"]["time_sec"] is not None


def test_local_lift_ignores_walking_away():
    from volleycoach.geometry import local_lift
    walking = np.linspace(600, 400, 60)          # 화면 안쪽으로 걸어가며 발이 서서히 올라감
    assert local_lift(walking, 18).max() < 1e-6
    jump = np.full(60, 600.0)
    jump[25:35] = 600 - 80 * np.sin(np.linspace(0, np.pi, 10))
    assert local_lift(jump, 18).max() > 70


def test_tracker_keeps_identity_when_two_people():
    from volleycoach.pose import track_people
    a = make_spike(good=True)
    b = make_spike(good=False)
    b.points[:, :, 0] += 500                     # 옆에 다른 사람
    dets = [[(b.points[i], b.visibility[i]), (a.points[i], a.visibility[i])] for i in range(len(a))]
    long = [t for t in track_people(dets) if len(t) > 30]
    assert len(long) == 2


def test_one_server_split_and_duplicated_is_one_candidate():
    """서브 한 명이 인식 끊김·중복 인식·상체만 잡힌 인식으로 여러 조각이 나도 후보 하나로 합친다."""
    from volleycoach.pose import rank_candidates, track_people

    from .synthetic import make_serve
    a = make_serve(good=True, jump=True)
    n = len(a)
    dets = []
    for i in range(n):
        people = []
        if not (18 <= i < 30):                     # 스윙 중 12프레임 인식 실패 → 두 조각
            people.append((a.points[i], a.visibility[i]))
        if i % 3 == 0:                             # 같은 사람을 한 번 더(조금 어긋나게) 인식
            people.append((a.points[i] + 4, a.visibility[i] * 0.8))
        if 35 <= i < 50:                           # 상체만 잡힌 반쪽 인식
            v = a.visibility[i].copy(); v[23:] = 0.05
            people.append((a.points[i] + 2, v))
        dets.append(people)
    long = [t for t in track_people(dets, fps=a.fps) if len(t) >= 12]
    assert len(long) == 1 and len(long[0]) >= n - 12
    assert len(rank_candidates(dets, a.fps, a.width, a.height)) == 1


def test_two_people_side_by_side_stay_separate_after_stitching():
    from volleycoach.pose import track_people
    a = make_spike(good=True)
    b = make_spike(good=False)
    b.points[:, :, 0] += 300
    dets = [[(b.points[i], b.visibility[i])] + ([(a.points[i], a.visibility[i])] if not 20 <= i < 26 else [])
            for i in range(len(a))]
    long = [t for t in track_people(dets) if len(t) > 30]
    assert len(long) == 2


def test_skill_guess_is_right_or_silent():
    from volleycoach.pose import rank_candidates
    from volleycoach.skill_guess import guess_skill

    from .synthetic import make_block, make_receive, make_serve, make_set
    cases = {"spike": make_spike(True), "serve": make_serve(True), "receive": make_receive(True),
             "block": make_block(True), "toss": make_set(True)}
    for want, s in cases.items():
        dets = [[(s.points[i], s.visibility[i])] for i in range(len(s))]
        g = guess_skill(rank_candidates(dets, s.fps, s.width, s.height)[0], s.fps)
        assert g and want in g["fits"], (want, g)
    for s in (make_spike(False), make_receive(False), make_block(False), make_set(False)):   # 애매하면 틀리게 말하지 않기
        dets = [[(s.points[i], s.visibility[i])] for i in range(len(s))]
        g = guess_skill(rank_candidates(dets, s.fps, s.width, s.height)[0], s.fps)
        assert g is None or s is None


def test_toss_with_small_jump_and_result_sequence_guess():
    """점프하며 토스해도(손은 뛰기 전부터 이마 위) 토스로 본다. 분석한 자세 기록으로도 추정한다."""
    from volleycoach.pose import rank_candidates
    from volleycoach.skill_guess import guess_sequence, guess_skill

    from .synthetic import make_set
    s = make_set(True)
    n = len(s)
    lift = np.zeros(n)
    from volleycoach.setting import find_set_phases
    c = find_set_phases(s)[0].contact
    lift[c - 4:c + 5] = 70 * np.sin(np.linspace(0, np.pi, 9))      # 공 받는 순간 앞뒤로 살짝 점프
    s.points[:, :, 1] -= lift[:, None]
    dets = [[(s.points[i], s.visibility[i])] for i in range(n)]
    cand = rank_candidates(dets, s.fps, s.width, s.height)[0]
    assert guess_skill(cand, s.fps)["skill"] == "toss"
    assert guess_sequence(s)["skill"] == "toss"


def test_long_airtime_takeoff_and_landing():
    """높이 뛰어 체공이 0.9초쯤 되면, 지면 기준을 0.6초 안에서만 찾을 때 공중 가운데쯤에서야
    '떴다'고 봐 도약은 늦게, 착지는 이르게 잡혔다. 발이 실제로 떨어지고 닿는 순간을 잡아야 한다."""
    from volleycoach.pose import LM, PoseSequence
    from volleycoach.spike import find_phases

    fps, n, up, down = 30.0, 100, 35, 62           # 35~61프레임 공중(0.9초)
    base = np.zeros((33, 2))
    put = {"l_shoulder": (90, 100), "r_shoulder": (110, 100), "l_hip": (94, 150), "r_hip": (106, 150),
           "l_elbow": (85, 125), "r_elbow": (115, 125), "l_wrist": (84, 148), "r_wrist": (116, 148),
           "l_knee": (93, 180), "r_knee": (107, 180), "l_ankle": (92, 210), "r_ankle": (108, 210)}
    for k, v in put.items():
        base[LM[k]] = v
    pts = np.repeat(base[None], n, axis=0)
    h = 90 * np.sin(np.linspace(0, np.pi, down - up + 2))[1:-1]
    pts[up:down, :, 1] -= h[:, None]
    pts[44:52, LM["r_wrist"], 1] -= 120              # 때리는 팔: 들었다가
    pts[52:55, LM["r_wrist"], 1] += 40                # 빠르게 내려침
    seq = PoseSequence(points=pts, visibility=np.ones((n, 33)), detected=np.ones(n, dtype=bool), fps=fps,
                       width=300, height=300)
    ph, side, _ = find_phases(seq)
    assert abs(ph.takeoff - up) <= 2 and abs(ph.landing - down) <= 2, (ph.takeoff, ph.landing)
    assert up < ph.contact < down
