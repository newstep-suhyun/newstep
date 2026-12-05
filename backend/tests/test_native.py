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
