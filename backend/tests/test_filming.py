import numpy as np

from volleycoach.filming import check_filming
from volleycoach.pose import LM, PoseSequence


def make_seq(fps=60.0, height=1000, feet_y=800, head_y=300, vis=1.0, detected=1.0):
    n = 30
    pts = np.zeros((n, 33, 2))
    pts[:, :, 0] = 500
    pts[:, :, 1] = (head_y + feet_y) / 2
    pts[:, LM["nose"], 1] = head_y
    for k in ("l_ankle", "r_ankle"):
        pts[:, LM[k], 1] = feet_y
    for k in ("l_wrist", "r_wrist"):
        pts[:, LM[k], 1] = head_y + 50
    v = np.ones((n, 33))
    v[:, [LM["l_ankle"], LM["r_ankle"]]] = vis
    det = np.arange(n) < int(n * detected)
    return PoseSequence(points=pts, visibility=v, detected=det, fps=fps, width=1000, height=height)


def by_key(items):
    return {x["key"]: x for x in items}


def test_good_video_passes_everything():
    items = by_key(check_filming(make_seq(), "side"))
    assert all(x["ok"] for x in items.values())
    assert set(items) == {"view", "body", "size", "fps"}


def test_problems_are_reported():
    items = by_key(check_filming(make_seq(fps=30, vis=0.1, detected=0.5), "oblique"))
    assert not items["view"]["ok"] and "옆모습" in items["view"]["text"]
    assert not items["body"]["ok"] and "size" not in items       # 발이 잘리면 크기는 말하지 않음
    assert not items["fps"]["ok"] and not items["detect"]["ok"]


def test_small_player():
    items = by_key(check_filming(make_seq(head_y=450, feet_y=560), "side"))
    assert not items["size"]["ok"] and "가까이" in items["size"]["text"]
