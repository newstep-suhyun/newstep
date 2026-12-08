import cv2
import numpy as np

from volleycoach.ball import (
    assign_touches,
    ball_candidates,
    ball_flights,
    ball_touches,
    find_touches,
)

FPS = 30.0
W, H = 640, 360


def _video(n=40, start=(200, 260), v=(6.0, -14.0), g=0.8):
    """회색 바닥 위로 노랑·파랑 공이 포물선을 그리며 떠오르는 영상. 공 위치도 돌려준다."""
    rng = np.random.default_rng(1)
    base = np.full((H, W, 3), 120, np.uint8)
    frames, pos = [], []
    for i in range(n):
        f = base.copy()
        f += rng.integers(0, 4, f.shape, dtype=np.uint8)
        if i >= 5:
            t = i - 5
            x, y = start[0] + v[0] * t, start[1] + v[1] * t + 0.5 * g * t * t
            cv2.circle(f, (int(x), int(y)), 7, (0, 220, 255), -1)          # 노랑(BGR)
            cv2.ellipse(f, (int(x), int(y)), (7, 7), 0, 0, 120, (200, 60, 20), -1)  # 파랑 조각
            pos.append((i, x, y))
        frames.append(f)
    return frames, pos


def test_ball_flight_and_start_touch():
    frames, pos = _video()
    cands = ball_candidates(frames, max_area=600)
    flights = ball_flights(cands, FPS, person_h=100)
    assert len(flights) == 1
    seg = flights[0]
    assert len(seg) >= 20
    touches = ball_touches(flights, FPS, (W, H))
    start = [t for t in touches if t["kind"] == "start"]
    assert start and abs(start[0]["x"] - 200) < 20 and abs(start[0]["y"] - 260) < 25


def test_assign_touch_to_nearest_player():
    touch = {"frame": 10, "x": 200.0, "y": 250.0, "kind": "start"}
    near = {"boxes": {f: [180, 240, 40, 100] for f in range(0, 20, 3)}}
    far = {"boxes": {f: [450, 240, 40, 100] for f in range(0, 20, 3)}}
    assign_touches([touch], [far, near], FPS)
    assert near["touches"] == [10] and far["touches"] == []


def test_no_ball_no_touches():
    frames = [np.full((H, W, 3), 100, np.uint8) for _ in range(20)]
    assert find_touches(frames, FPS, 100) == []
