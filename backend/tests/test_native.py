"""동작 구간 원본 fps 읽기와 결과 재사용(캐시)."""

import cv2
import numpy as np

from volleycoach.pose import native_step, read_frames, read_window
from volleycoach.report import _Cache


def _video(path, fps, n):
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (64, 48))
    for i in range(n):
        f = np.zeros((48, 64, 3), np.uint8)
        f[:, :, 1] = i                       # 프레임 번호를 밝기로 새겨 둔다
        out.write(f)
    out.release()


def test_window_reads_every_native_frame(tmp_path):
    v = tmp_path / "v60.mp4"
    _video(v, 60, 120)
    assert native_step(v) == (60.0, 2)
    frames, fps, _ = read_frames(v)
    assert fps == 30.0 and len(frames) == 60
    win = read_window(v, 40, 59)
    assert len(win) == 20
    got = [int(round(float(f[:, :, 1].mean()))) for f in win]
    assert abs(got[0] - 40) <= 2 and abs(got[-1] - 59) <= 2 and got == sorted(got)


def test_cache_survives_reload(tmp_path):
    calls = []
    c = _Cache(tmp_path)
    assert c.get(("k", 1), lambda: calls.append(1) or 42) == 42
    assert _Cache(tmp_path).get(("k", 1), lambda: calls.append(1) or 0) == 42
    assert calls == [1]


def test_reps_summary_and_sentence():
    from types import SimpleNamespace as NS

    from volleycoach.report import _rep_summary
    from volleycoach.spike import Metric, Phases
    from volleycoach.template_coach import _reps_sentence

    def rep(knee, status, contact):
        a = NS(metrics=[Metric("knee_load", "도약 전 무릎 굽힘", knee, "°", status, "", "")],
               phases=Phases(contact=contact), ball_contact=False)
        return a, NS(offset=contact * 10, fps=30.0, __len__=lambda: 60)

    items = [(*rep(100, "good", 3), True), (*rep(150, "improve", 9), False)]
    r = _rep_summary(items)
    assert r["count"] == 2 and r["best"] == 1 and r["worst"] == 2
    assert r["metrics"][0]["min"] == 100 and r["metrics"][0]["max"] == 150
    text = _reps_sentence(r)
    assert "2번" in text and "굽힘은 매번 100에서 150°" in text
    assert _rep_summary(items[:1]) is None


def test_action_centers_finds_each_jump():
    import numpy as np

    from volleycoach.pose import action_centers

    fps = 30.0
    track = {}
    for i in range(300):
        pts = np.zeros((33, 2))
        pts[:, 0] = 100
        pts[:, 1] = np.linspace(100, 300, 33)
        pts[11:13, 1], pts[23:25, 1] = 150, 220          # 어깨·엉덩이
        lift = sum(60 * np.exp(-((i - c) / 5) ** 2) for c in (60, 200))
        pts[27:29, 1] = 300 - lift                        # 발목이 뜨는 점프 두 번
        track[i] = (pts, np.ones(33))
    cand = dict(track=track, s0=0, s1=299, peak=60, jump=1.0)
    got = action_centers(cand, fps, "spike")
    assert len(got) == 2 and abs(got[0] - 60) <= 3 and abs(got[1] - 200) <= 3
