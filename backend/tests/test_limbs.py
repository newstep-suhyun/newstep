"""겹친 선수 팔다리 바로잡기(limbs.py)와 좌우 이름 맞추기(pose._steady_sides)."""
import numpy as np

from volleycoach.limbs import COCO, check_frame, fix_limbs
from volleycoach.pose import LM, PoseSequence, _steady_sides


def body(x: float, y: float = 100.0) -> np.ndarray:
    """서 있는 사람 MediaPipe 관절 (33, 2): 몸통 길이 50, 다리 벌림."""
    p = np.zeros((33, 2))
    put = {"l_shoulder": (x - 12, y), "r_shoulder": (x + 12, y), "l_hip": (x - 8, y + 50), "r_hip": (x + 8, y + 50),
           "l_elbow": (x - 20, y + 25), "r_elbow": (x + 20, y + 25), "l_wrist": (x - 22, y + 48),
           "r_wrist": (x + 22, y + 48), "l_knee": (x - 15, y + 80), "r_knee": (x + 15, y + 80),
           "l_ankle": (x - 18, y + 110), "r_ankle": (x + 18, y + 110)}
    for k, v in put.items():
        p[LM[k]] = v
    p[0] = (x, y - 20)
    return p


def coco(p: np.ndarray, score: float = 0.9) -> np.ndarray:
    q = np.zeros((17, 3))
    for c, n in COCO.items():
        q[c] = (*p[LM[n]], score)
    return q


def test_stolen_leg_goes_back_to_the_player():
    me, other = body(100), body(135, 120)
    mp = me.copy()
    mp[LM["r_knee"]] = other[LM["l_knee"]]          # 겹친 옆 선수 무릎·발목을 이어 붙인 '합쳐진 사람'
    mp[LM["r_ankle"]] = other[LM["l_ankle"]]
    move, hide = check_frame(mp, np.stack([coco(me), coco(other)]))
    assert set(move) == {"r_knee", "r_ankle"} and not hide
    assert np.allclose(move["r_knee"], me[LM["r_knee"]])


def test_unsure_stolen_arm_is_hidden_and_sure_parts_kept():
    me, other = body(100), body(130, 100)
    mp = me.copy()
    mp[LM["r_wrist"]] = other[LM["r_wrist"]]
    q = coco(me)
    q[10, 2] = 0.35                                 # RTMO도 그 손목은 흐릿하게만 봄 → 바꾸지 말고 숨김
    move, hide = check_frame(mp, np.stack([q, coco(other)]))
    assert hide == {"r_wrist"} and not move
    move, hide = check_frame(me, np.stack([coco(me), coco(other)]))    # 맞게 찍힌 사람은 그대로
    assert not move and not hide


def test_fix_limbs_hides_drawing_and_fills_missed_frames():
    n = 9
    pts = np.stack([body(100 + i) for i in range(n)])
    other = np.stack([body(135 + i, 120) for i in range(n)])
    mp = pts.copy()
    mp[4, LM["l_wrist"]] = other[4, LM["l_wrist"]]
    det = np.ones(n, dtype=bool)
    det[6] = False                                  # MediaPipe가 놓친 장면(앞뒤로 메운 값)
    mp[6] = (mp[5] + mp[7]) / 2 + (0, 15)
    seq = PoseSequence(points=mp.copy(), visibility=np.ones((n, 33)), detected=det, fps=30, width=400, height=300,
                       raw=mp.copy())
    sure = [np.stack([coco(pts[i]) if i != 4 else _blur_wrist(coco(pts[i])), coco(other[i])]) for i in range(n)]
    img = np.zeros((300, 400, 3), np.uint8)
    calls = iter(range(n))
    out, info = fix_limbs(seq, lambda i: (img, 1.0), detect=lambda im, box: sure[next(calls)])
    assert info["hidden"] == 1 and info["filled"] > 0
    assert out.hidden[4, LM["l_wrist"]] and not out.hidden[3, LM["l_wrist"]]
    assert abs(out.raw[6, LM["l_hip"], 1] - pts[6, LM["l_hip"], 1]) < 1    # 놓친 장면은 RTMO 값으로


def _blur_wrist(q):
    q = q.copy()
    q[9, 2] = 0.35                                  # RTMO도 그 손목은 흐릿하게만 봄
    return q


def test_left_right_names_kept_steady_between_frames():
    n = 6
    pts = np.stack([body(100 + 2 * i) for i in range(n)])
    flipped = pts.copy()
    for a, b in [(25, 26), (27, 28), (23, 24)]:     # 3번 장면만 다리 이름이 뒤바뀜
        flipped[3, [a, b]] = flipped[3, [b, a]]
    vis = np.ones((n, 33))
    _steady_sides(flipped, vis, np.ones(n, dtype=bool))
    assert np.allclose(flipped, pts)


def test_jump_found_from_hips_when_legs_are_stolen():
    """네트 앞에서 옆 선수 다리가 붙어 발이 안 뜬 것처럼 보여도, 엉덩이가 뜨면 그 순간을 점프로 잡는다."""
    from volleycoach.pose import jump_score

    fps, n = 30, 90
    pts = np.stack([body(100, 100) for _ in range(n)])
    for i in range(10, 30, 6):                       # 도움닫기: 발걸음마다 발이 살짝 뜸
        pts[i:i + 2, [LM["l_ankle"], LM["r_ankle"]], 1] -= 6
    up = 40 * np.sin(np.linspace(0, np.pi, 16))      # 점프: 몸은 뜨는데 발목은 서 있는 옆 선수 것
    for k, i in enumerate(range(60, 76)):
        for name in ("nose", "l_shoulder", "r_shoulder", "l_elbow", "r_elbow", "l_wrist", "r_wrist", "l_hip", "r_hip"):
            pts[i, LM[name], 1] -= up[k]
    jump, peak = jump_score(pts, fps)
    assert 64 <= peak <= 72 and jump > 0.5


def test_frames_where_mediapipe_flips_front_and_back_are_turned_back():
    """뒤에서 찍은 점프 중 몇 장면만 MediaPipe가 왼쪽·오른쪽을 통째로 바꿔 붙이면, RTMO와 영상 대부분에 맞춰 되돌린다."""
    from volleycoach.limbs import MP_FLIP

    n = 10
    pts = np.stack([body(100 + i) for i in range(n)])
    pts[:, LM["r_wrist"]] = pts[:, LM["r_shoulder"]] + (0, -45)   # 오른팔을 머리 위로
    pts[:, LM["r_elbow"]] = pts[:, LM["r_shoulder"]] + (0, -22)
    mp = pts.copy()
    for i in (7, 8):
        mp[i] = mp[i][MP_FLIP]
    seq = PoseSequence(points=mp.copy(), visibility=np.ones((n, 33)), detected=np.ones(n, dtype=bool), fps=30,
                       width=400, height=300, raw=mp.copy())
    img = np.zeros((300, 400, 3), np.uint8)
    calls = iter(range(n))
    out, info = fix_limbs(seq, lambda i: (img, 1.0), detect=lambda im, box: coco(pts[next(calls)])[None])
    assert info["flipped"] == 2 and not info["mirrored"]
    assert np.allclose(out.raw, pts)


def test_contact_elbow_uses_unsmoothed_highest_arm():
    """빠르게 휘두르는 팔은 평균을 내면 굽어 보인다: 타점 앞뒤 원래 좌표로 잰다."""
    from volleycoach.spike import contact_elbow

    n = 9
    pts = np.stack([body(100) for _ in range(n)])
    raw = pts.copy()
    raw[4, LM["r_elbow"]] = raw[4, LM["r_shoulder"]] + (0, -24)       # 타점 한 장면에서만 오른팔을 곧게
    raw[4, LM["r_wrist"]] = raw[4, LM["r_shoulder"]] + (0, -48)
    seq = PoseSequence(points=pts, visibility=np.ones((n, 33)), detected=np.ones(n, dtype=bool), fps=30,
                       width=400, height=300, raw=raw)
    assert contact_elbow(seq, 5, "right") > 175


def test_collapsed_3d_arm_is_not_trusted_when_2d_arm_is_straight():
    """빠르게 휘두른 팔을 MediaPipe 3D가 접힌 모양으로 내놓으면, 화면에서 곧은 팔은 3D 값을 쓰지 않는다."""
    from volleycoach.view3d import arm_collapsed

    n = 7
    pts = np.stack([body(100) for _ in range(n)])
    pts[:, LM["r_elbow"]] = pts[:, LM["r_shoulder"]] + (0, -24)       # 화면: 오른팔을 머리 위로 곧게
    pts[:, LM["r_wrist"]] = pts[:, LM["r_shoulder"]] + (0, -48)
    seq = PoseSequence(points=pts, visibility=np.ones((n, 33)), detected=np.ones(n, dtype=bool), fps=30,
                       width=400, height=300, raw=pts.copy())
    world = np.zeros((n, 33, 3))
    world[:, :, :2] = pts / 100
    assert not arm_collapsed(seq, world, 3, "right", "right")
    world[3, LM["r_wrist"]] = world[3, LM["r_shoulder"]] + (0.02, 0.0, 0.0)   # 3D: 손목이 어깨로 접힘
    assert arm_collapsed(seq, world, 3, "right", "right")
    bent = pts.copy()
    bent[:, LM["r_wrist"]] = bent[:, LM["r_shoulder"]] + (5, -10)           # 화면에서도 굽었으면 3D를 믿는다
    assert not arm_collapsed(PoseSequence(points=bent, visibility=np.ones((n, 33)), detected=np.ones(n, dtype=bool),
                                          fps=30, width=400, height=300, raw=bent), world, 3, "right", "right")


def test_world_frames_with_swapped_sides_follow_the_2d_body():
    """MediaPipe 3D가 몇 장면만 좌우 이름을 바꿔 붙이면, 좌우가 분명한 2D 몸 기준으로 되돌린다."""
    from volleycoach.pose import MP_FLIP
    from volleycoach.view3d import align_world, world_missing

    n = 6
    pts = np.stack([body(100) for _ in range(n)])
    seq = PoseSequence(points=pts, visibility=np.ones((n, 33)), detected=np.ones(n, dtype=bool), fps=30,
                       width=400, height=300, raw=pts.copy())
    world = np.zeros((n, 33, 3))
    world[:, :, :2] = (pts - pts[:, [LM["l_hip"]]]) / 100          # 화면과 같은 방향의 3D(미터)
    bad = world.copy()
    bad[2] = bad[2][MP_FLIP]
    bad[4] = np.nan                                                   # 못 구한 장면은 그대로 둔다
    fixed, flipped = align_world(seq, bad)
    assert flipped == 1 and np.allclose(fixed[2], world[2]) and np.isnan(fixed[4]).all()
    assert world_missing(bad, 3, 5) and not world_missing(bad, 0, 3)
