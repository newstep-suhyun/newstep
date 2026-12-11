import numpy as np

from volleycoach import balldet
from volleycoach.ball import LearnedStream


def test_model_ships_and_scores():
    assert balldet.available()
    X = np.zeros((3, 20 * 20 * 4 + 2), np.float32)
    p = balldet.score(X)
    assert p.shape == (3,) and np.all((p >= 0) & (p <= 1))


def test_learned_stream_adds_score_column():
    """예전 규칙 후보는 그대로 두고 판별기 점수 칸 하나만 붙인다."""
    rng = np.random.default_rng(0)
    frames = []
    for i in range(5):
        f = np.full((720, 1280, 3), 120, np.uint8) + rng.integers(0, 3, (720, 1280, 3), dtype=np.uint8)
        x = 300 + 12 * i
        yy, xx = np.ogrid[:720, :1280]
        f[(yy - 400) ** 2 + (xx - x) ** 2 <= 36] = (30, 200, 230)        # 노란 공(BGR)
        frames.append(f)
    s = LearnedStream(max_area=2000, fps=30, scale=0.75, person_h=80)
    for i, f in enumerate(frames):
        s.add(i, f[::4, ::4].copy(), f)
    out = s.out
    assert all(v.shape[1] == 5 for v in out.values())


def test_learned_ball_is_opt_in(monkeypatch):
    from volleycoach import match as M
    monkeypatch.delenv("VC_BALL", raising=False)
    assert not M._learned_ball()
    monkeypatch.setenv("VC_BALL", "learned")
    assert M._learned_ball()
