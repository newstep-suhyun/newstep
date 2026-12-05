import cv2
import numpy as np

from volleycoach.pose import read_frames
from volleycoach.wide import HiFrames, _link, _nms, _tiles, is_wide


def test_tiles_cover_whole_frame():
    w, h, side = 2560, 1100, 770
    ts = _tiles(w, h, side)
    covered = np.zeros((h, w), bool)
    for x, y in ts:
        covered[y:y + side, x:x + side] = True
    assert covered.all() and len(ts) <= 12


def test_nms_keeps_one_of_overlapping_boxes():
    boxes = [[100, 100, 40, 100, 0.9], [104, 102, 40, 98, 0.6], [300, 100, 40, 100, 0.8]]
    kept = _nms(boxes)
    assert len(kept) == 2 and kept[0][4] == 0.9


def test_link_follows_two_people_separately():
    scans = {}
    for i in range(0, 30, 3):                       # 두 사람이 나란히 오른쪽으로 걷는다
        scans[i] = [[100 + 2 * i, 200, 30, 90, 0.9], [400 - 2 * i, 205, 32, 95, 0.8]]
    tracks = _link(scans, gap=9)
    assert len(tracks) == 2 and all(len(t) == 10 for t in tracks)
    xs = sorted(t[27][0] for t in tracks)
    assert xs == [400 - 54, 100 + 54] or xs == sorted([154, 346])


def test_is_wide():
    person = lambda tall: (np.c_[np.zeros(33), np.linspace(0, tall, 33)], np.ones(33))
    assert is_wide([[] for _ in range(10)], 540)                       # 사람을 못 찾음
    assert is_wide([[person(60)] for _ in range(10)], 540)             # 아주 작게만 찾음
    assert not is_wide([[person(300)] for _ in range(10)], 540)        # 크게 찍힌 선수


def test_hi_frames_keep_full_resolution(tmp_path):
    src = tmp_path / "v.mp4"
    w = cv2.VideoWriter(str(src), cv2.VideoWriter_fourcc(*"mp4v"), 30, (1920, 1080))
    for i in range(20):
        w.write(np.full((1080, 1920, 3), i * 10, np.uint8))
    w.release()
    lo, fps, _ = read_frames(src)
    hi = HiFrames(src, lo[0].shape)
    assert len(hi) == len(lo) and hi.w == 1920 and abs(hi.scale - 2.0) < 1e-6
    assert hi.get(5).shape == (1080, 1920, 3)
    assert isinstance(hi.data[0], bytes) and len(hi.data[0]) < 1920 * 1080       # JPEG로 압축해 보관


def test_guide_box_interpolates_and_picks_tapped_track():
    from volleycoach.wide import guide_box, pick_guide

    a = {0: [0, 0, 10, 20], 6: [6, 0, 10, 20]}
    b = {0: [50, 0, 10, 20], 6: [50, 0, 10, 20]}
    assert list(guide_box(a, 3, 2.0)) == [6, 0, 20, 40]
    assert guide_box(a, 7, 1.0) is None
    assert pick_guide([a, b], 3, (8, 10)) is a and pick_guide([a, b], 3, (55, 10)) is b
    assert pick_guide([a, b], 3, (30, 10)) is None
