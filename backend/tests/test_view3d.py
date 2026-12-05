import numpy as np

from volleycoach.geometry import angle
from volleycoach.pose import LM, PoseSequence
from volleycoach.view3d import virtual_side


def back_view_person(knee_deg: float, n: int = 20):
    """뒤에서 본 선수: 무릎은 앞뒤(깊이) 방향으로 굽어 화면에서는 거의 펴진 것처럼 보인다."""
    W = np.zeros((n, 33, 3))
    bend = np.radians(180 - knee_deg)
    for side, x in (("l", -0.12), ("r", 0.12)):
        W[:, LM[f"{side}_hip"]] = (x, 0, 0)
        W[:, LM[f"{side}_shoulder"]] = (x * 1.5, -0.5, 0)
        W[:, LM[f"{side}_knee"]] = (x, 0.45, -0.1)
        # 정강이를 깊이 방향으로 bend만큼 꺾는다
        thigh = np.array([0, 0.45, -0.1]) / np.linalg.norm([0, 0.45, -0.1])
        rot = np.array([[1, 0, 0], [0, np.cos(bend), -np.sin(bend)], [0, np.sin(bend), np.cos(bend)]])
        W[:, LM[f"{side}_ankle"]] = W[0, LM[f"{side}_knee"]] + rot @ thigh * 0.45
        W[:, LM[f"{side}_elbow"]] = (x * 1.6, -0.2, 0)
        W[:, LM[f"{side}_wrist"]] = (x * 1.6, 0.05, 0)
    W[:, LM["nose"]] = (0, -0.7, 0)
    # 화면(뒤에서 본 모습) = x, y만, 픽셀
    pts = 500 + W[..., :2] * 300
    seq = PoseSequence(points=pts, visibility=np.ones((n, 33)), detected=np.ones(n, bool), fps=30.0, width=1000, height=1000)
    return seq, W


def knee(P):
    return angle(P[:, LM["l_hip"]], P[:, LM["l_knee"]], P[:, LM["l_ankle"]])


def test_virtual_side_recovers_knee_bend_hidden_from_back():
    seq, W = back_view_person(110)
    true = 110
    assert knee(seq.points)[0] > true + 25                 # 뒤에서 보면 실제보다 훨씬 펴져 보임
    v = virtual_side(seq, W)
    assert abs(knee(v.points)[0] - true) < 3               # 가상 측면에서는 실제 굽힘
    hip = (v.points[:, LM["l_hip"]] + v.points[:, LM["r_hip"]]) / 2
    assert np.allclose(hip, (seq.points[:, LM["l_hip"]] + seq.points[:, LM["r_hip"]]) / 2)   # 위치는 화면 그대로


def test_virtual_side_needs_enough_3d():
    seq, W = back_view_person(120)
    W[:15] = np.nan
    assert virtual_side(seq, W) is None
