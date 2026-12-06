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
