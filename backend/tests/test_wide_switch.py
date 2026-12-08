import numpy as np

from volleycoach.pose import LM
from volleycoach.wide import _drop_switches


def _pose(torso, x=100.0):
    q = np.zeros((33, 2))
    q[LM["l_shoulder"]] = q[LM["r_shoulder"]] = (x, 100.0)
    q[LM["l_hip"]] = q[LM["r_hip"]] = (x, 100.0 + torso)
    return q, np.ones(33)


def _track(sizes):
    track = {i: _pose(t) for i, t in enumerate(sizes)}
    world = {i: np.zeros((33, 3)) for i in track}
    return track, world


def test_other_player_passing_in_front_is_dropped():
    # 세터(몸통 33) 앞을 공격수(몸통 42)가 지나가고 다시 세터
    sizes = [33] * 20 + [42] * 12 + [31] * 20
    track, world = _track(sizes)
    _drop_switches(track, world, start=5)
    assert all(i in track for i in range(20))
    assert not any(i in track for i in range(20, 32))
    assert all(i in track for i in range(32, 52))
    assert set(world) == set(track)


def test_gradual_size_change_is_kept():
    # 카메라 쪽으로 다가오는 선수: 몸통이 프레임마다 조금씩 커짐
    sizes = list(np.linspace(30, 55, 60))
    track, world = _track(sizes)
    _drop_switches(track, world, start=30)
    assert len(track) == 60


def test_single_frame_glitch_is_not_a_cut():
    sizes = [34] * 10 + [20] + [34] * 10
    track, world = _track(sizes)
    _drop_switches(track, world, start=0)
    assert len(track) == 21


def test_long_segment_before_short_noisy_start_is_kept():
    # 세터: 오래 서 있다가(몸통 45), 공 밑에서 팔을 들 때 몸통이 짧아 보임(38) — 그 장면을 눌렀어도 앞 구간은 남긴다
    sizes = [45] * 50 + [38] * 6 + [44] * 20 + [60] * 30
    track, world = _track(sizes)
    _drop_switches(track, world, start=52)
    assert all(i in track for i in range(76))
    assert not any(i in track for i in range(76, 106))   # 크게(35% 넘게) 바뀐 건 다른 선수


def _jump_track(n_before, rise, x_after=100.0):
    """서서 다가오다(몸통 38) 도약 직전 숙여 몸통이 짧아 보이고(30), 그다음 몸이 rise만큼 떴다 내려옴."""
    track = {}
    for i in range(n_before):
        track[i] = _pose(38)
    up = rise * np.sin(np.linspace(0, np.pi, 18))
    for k in range(6):                               # 숙임
        track[n_before + k] = _pose(30, x_after)
    for k, u in enumerate(up):                       # 점프
        q, v = _pose(33, x_after)
        q[:, 1] -= u
        track[n_before + 6 + k] = (q, v)
    for k in range(8):                               # 착지 뒤
        track[n_before + 24 + k] = _pose(34, x_after)
    world = {i: np.zeros((33, 3)) for i in track}
    return track, world


def test_crouch_before_jump_is_kept_for_jumping_skills():
    track, world = _jump_track(40, rise=70)
    n = len(track)
    _drop_switches(track, world, start=10, fps=30, jumps=True)
    assert len(track) == n                           # 숙임·점프·착지 모두 남김


def test_crouch_without_jump_is_still_dropped():
    track, world = _jump_track(40, rise=5)
    _drop_switches(track, world, start=10, fps=30, jumps=True)
    assert max(track) < 40                           # 떠오르지 않으면 예전처럼 다른 선수로 본다
    track, world = _jump_track(40, rise=70)
    _drop_switches(track, world, start=10, fps=30, jumps=False)
    assert max(track) < 40                           # 점프하지 않는 기술에선 그대로


def test_splice_keeps_approach_and_takes_the_jump_from_the_new_track():
    from volleycoach.wide import _splice

    old = {i: _pose(36, 100.0) for i in range(30)}  # 0~19 원래 선수, 20~29 옆 선수(가로 130)로 넘어감
    for i in range(20, 30):
        old[i] = _pose(36, 130.0)
    new = {i: _pose(36, 100.0) for i in range(15, 30)}
    w = {i: np.full((33, 3), 1.0) for i in old}
    nw = {i: np.full((33, 3), 2.0) for i in new}
    t, tw = _splice(old, w, new, nw, 25)
    assert sorted(t) == list(range(30))
    assert all(t[i][0][LM["l_hip"], 0] == 100.0 for i in t)
    assert tw[5][0, 0] == 1.0 and tw[25][0, 0] == 2.0


def test_path_between_sparse_points():
    from volleycoach.wide import _path_at

    path = {10: (100.0, 300.0), 12: (100.0, 260.0), 30: (0.0, 0.0)}
    assert np.allclose(_path_at(path, 11), (100, 280))
    assert _path_at(path, 20) is None                 # 너무 떨어진 점 사이는 모른다
    assert _path_at(path, 5) is None and _path_at(None, 11) is None
