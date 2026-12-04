"""테스트용 가상 스파이크 동작(관절 좌표) 생성기.

측면 촬영, 오른쪽(+x)으로 도움닫기하는 오른손 공격수를 흉내 낸다.
각도 기준: 0 = 아래로 늘어뜨림, +π = 위로, 음수 = 뒤쪽으로 회전.
"""

from __future__ import annotations

import numpy as np

from volleycoach.pose import LM, PoseSequence

THIGH = SHIN = 150.0
TORSO = 200.0
UPPER = FORE = 110.0
GROUND = 650.0


def _dir(a: float) -> np.ndarray:
    return np.array([np.sin(a), np.cos(a)])


def _lerp_keys(keys: dict[int, float], n: int) -> np.ndarray:
    xs = sorted(keys)
    return np.interp(np.arange(n), xs, [keys[x] for x in xs])


def make_spike(good: bool = True, fps: float = 30.0, n: int = 66) -> PoseSequence:
    if good:
        knee = {0: 170, 20: 165, 25: 110, 28: 165, 46: 170, 50: 130, 56: 165, 65: 168}
        contact, elbow_bend = 37, 0.0
        land_bend = 130
    else:
        knee = {0: 170, 20: 168, 25: 158, 28: 168, 46: 172, 50: 172, 56: 172, 65: 172}
        contact, elbow_bend = 32, 1.0          # 이른 타점 + 굽은 팔꿈치
        land_bend = 172
    knee[50] = land_bend
    knee_a = np.radians(_lerp_keys(knee, n))
    air = np.zeros(n)
    peak_h = 120.0 if good else 60.0
    for i in range(28, 47):
        u = (i - 28) / 18
        air[i] = peak_h * 4 * u * (1 - u)
    hip_x = _lerp_keys({0: 300, 26: 620, 40: 680, 65: 690}, n)

    # 때리는 팔(오른팔) 위팔·아래팔 방향 (π보다 크면 머리 뒤쪽)
    if good:
        # 백스윙 → 두 팔 앞으로 올림 → 활 당기기(팔꿈치 위, 아래팔은 머리 뒤) → 쭉 뻗어 타격 → 팔로스루
        hit_up = {0: 0.2, 12: -0.6, 24: -1.3, 29: 2.6, 33: 3.9, contact: np.pi - 0.2, contact + 6: 0.6, 65: 0.2}
        hit_fore = {0: 0.2, 12: -0.6, 24: -1.3, 29: 2.6, 33: 5.5, contact: np.pi - 0.2, contact + 6: 0.6, 65: 0.2}
        other = {0: -0.2, 12: 0.6, 24: -1.3, 29: 2.0, contact: 2.2, contact + 6: 0.5, 65: 0.0}
    else:
        # 팔을 낮게 든 채 활 당기기 없이 굽은 팔로 이르게 타격
        hit_up = {0: 0.2, 12: -0.6, 24: -1.3, 29: 0.8, contact: 1.9, contact + 4: 0.3, 65: 0.2}
        hit_fore = {0: 0.2, 12: -0.6, 24: -1.3, 29: 0.8, contact: 1.9 - elbow_bend, contact + 4: 0.3, 65: 0.2}
        other = {0: -0.2, 12: 0.6, 24: -1.3, 29: 2.0, contact: 2.2, contact + 10: 0.5, 65: 0.0}
    hu, hf, ot = (_lerp_keys(k, n) for k in (hit_up, hit_fore, other))

    pts = np.zeros((n, 33, 2))
    for i in range(n):
        d = 2 * THIGH * np.sin(knee_a[i] / 2)
        ankle = np.array([hip_x[i], GROUND - air[i]])
        hip = ankle - [0, d]
        knee_pt = (hip + ankle) / 2 + [THIGH * np.cos(knee_a[i] / 2), 0]
        sh = hip - [0, TORSO]
        r_el = sh + UPPER * _dir(hu[i])
        r_wr = r_el + FORE * _dir(hf[i])
        l_el = sh + UPPER * _dir(ot[i])
        l_wr = l_el + FORE * _dir(ot[i])
        J = {
            "nose": sh - [0, 60],
            "l_shoulder": sh, "r_shoulder": sh,
            "l_elbow": l_el, "r_elbow": r_el, "l_wrist": l_wr, "r_wrist": r_wr,
            "l_hip": hip, "r_hip": hip, "l_knee": knee_pt, "r_knee": knee_pt,
            "l_ankle": ankle, "r_ankle": ankle,
        }
        for name, p in J.items():
            pts[i, LM[name]] = p
    return PoseSequence(points=pts, visibility=np.ones((n, 33)), detected=np.ones(n, bool),
                        fps=fps, width=1280, height=720)


def make_serve(good: bool = True, jump: bool = False, fps: float = 30.0, n: int = 60) -> PoseSequence:
    """가상 서브(오른손, +x 방향으로 서브). 프레임 12 토스, 24 타점.

    good=False: 굽은 팔로 토스, 팔꿈치 처진 백스윙, 굽은 팔로 낮게 타격, 상체 뒤로 젖힘, 체중 이동 없음, 크게 휘두름.
    jump=True: 타점 무렵 점프(도약 18, 최고점 24, 착지 31).
    """
    toss, contact = 12, 24
    air = np.zeros(n)
    knee = {0: 168, 15: 168, 17: 125, 19: 168, 31: 168, 34: 135, 40: 165, 59: 168} if jump else {0: 168, 59: 168}
    if jump:
        for i in range(18, 31):
            u = (i - 18) / 12
            air[i] = 90 * 4 * u * (1 - u)
    knee_a = np.radians(_lerp_keys(knee, n))
    hip_x = _lerp_keys({0: 400, toss: 410, contact: 470 if good else 410, 59: 480 if good else 410}, n)
    if jump:
        hip_x = _lerp_keys({0: 250, 18: 420, contact: 470, 59: 490}, n)
    lean = 0.0 if good else -0.35          # 몸통 길이 대비 어깨가 뒤로 밀린 정도
    if good:
        toss_up = {0: 0.3, toss - 6: 1.6, toss: np.pi - 0.15, contact - 2: np.pi - 0.3, contact + 4: 0.6, 59: 0.2}
        toss_fore = toss_up
        # 백스윙은 천천히(토스~타점 4프레임 전), 스윙은 빠르게(4프레임)
        hit_up = {0: 0.2, toss - 4: 0.4, contact - 4: np.pi + 0.7, contact: np.pi - 0.15, contact + 3: 2.3, 59: 1.0}
        hit_fore = {0: 0.2, toss - 4: 0.4, contact - 4: 5.6, contact: np.pi - 0.15, contact + 3: 2.3, 59: 1.0}
    else:
        toss_up = {0: 0.3, toss: 2.0, contact: 1.0, 59: 0.2}
        toss_fore = {0: 0.3, toss: 3.4, contact: 1.0, 59: 0.2}
        hit_up = {0: 0.2, toss - 4: 0.4, contact - 4: 1.3, contact: 2.2, contact + 3: 0.6, contact + 5: 0.2, 59: 0.2}
        hit_fore = {0: 0.2, toss - 4: 0.4, contact - 4: 3.1, contact: 2.9, contact + 3: 0.6, contact + 5: 0.2, 59: 0.2}
    tu, tf, hu, hf = (_lerp_keys(k, n) for k in (toss_up, toss_fore, hit_up, hit_fore))
    lean_t = _lerp_keys({0: 0, toss: lean * 0.5, contact: lean, 59: lean * 0.5}, n)

    pts = np.zeros((n, 33, 2))
    for i in range(n):
        d = 2 * THIGH * np.sin(knee_a[i] / 2)
        ankle = np.array([hip_x[i], GROUND - air[i]])
        hip = ankle - [0, d]
        knee_pt = (hip + ankle) / 2 + [THIGH * np.cos(knee_a[i] / 2), 0]
        sh = hip - [-lean_t[i] * TORSO, TORSO]
        r_el = sh + UPPER * _dir(hu[i])
        r_wr = r_el + FORE * _dir(hf[i])
        l_el = sh + UPPER * _dir(tu[i])
        l_wr = l_el + FORE * _dir(tf[i])
        J = {
            "nose": sh + [15, -60],
            "l_shoulder": sh, "r_shoulder": sh,
            "l_elbow": l_el, "r_elbow": r_el, "l_wrist": l_wr, "r_wrist": r_wr,
            "l_hip": hip, "r_hip": hip, "l_knee": knee_pt, "r_knee": knee_pt,
            "l_ankle": ankle, "r_ankle": ankle,
        }
        for name, p in J.items():
            pts[i, LM[name]] = p
        pts[i, 7] = pts[i, 8] = sh + [-12, -55]          # 귀: 코보다 뒤(서브 방향 반대쪽)
    return PoseSequence(points=pts, visibility=np.ones((n, 33)), detected=np.ones(n, bool),
                        fps=fps, width=1280, height=720)


def make_receive(good: bool = True, fps: float = 30.0, n: int = 55) -> PoseSequence:
    """가상 리시브(+x 쪽에서 오는 공을 받음). 프레임 8~16 준비 자세, 30 공 받기.

    good=False: 선 채로, 팔꿈치 굽히고 손 벌린 채, 상체를 세우고 받은 뒤 팔을 어깨 위로 휘두름.
    """
    contact = 30
    if good:
        knee = {0: 165, 8: 135, 16: 135, 26: 115, contact: 110, 40: 140, 54: 160}
        lean = {0: 0.1, 16: 0.35, contact: 0.55, 54: 0.4}        # 어깨가 엉덩이보다 앞(+x)으로 나간 정도
        arm = {0: 0.3, 16: 0.5, 24: 0.75, contact: 0.8, 38: 1.2, 54: 0.6}   # 팔 방향(0: 아래, π/2: 앞)
        bend, gap = 0.0, 0.0
    else:
        knee = {0: 172, 8: 168, 16: 168, contact: 165, 54: 170}
        lean = {0: 0.0, contact: 0.02, 54: 0.0}
        arm = {0: 0.3, 16: 0.4, 24: 0.9, contact: 1.0, 36: 2.6, 54: 0.6}
        bend, gap = 0.7, 70.0
    knee_a = np.radians(_lerp_keys(knee, n))
    ln, ar = _lerp_keys(lean, n), _lerp_keys(arm, n)
    bend_t = _lerp_keys({0: 0.3, 20: bend, contact: bend, 54: 0.3}, n)
    gap_t = _lerp_keys({0: 60, 20: gap, contact: gap, 40: gap, 54: 60}, n)
    hip_x = _lerp_keys({0: 600, 20: 620, contact: 625, 54: 625}, n)

    pts = np.zeros((n, 33, 2))
    for i in range(n):
        d = 2 * THIGH * np.sin(knee_a[i] / 2)
        ankle = np.array([hip_x[i] - 20, GROUND])
        hip = np.array([hip_x[i] - 20 - THIGH * np.cos(knee_a[i] / 2) * 0.6, GROUND - d])
        knee_pt = (hip + ankle) / 2 + [THIGH * np.cos(knee_a[i] / 2), 0]
        lean_x = ln[i] * TORSO
        sh = hip + [lean_x, -np.sqrt(max(TORSO ** 2 - lean_x ** 2, 1.0))]
        el = sh + UPPER * _dir(ar[i])
        wr = el + FORE * _dir(ar[i] + bend_t[i])
        J = {
            "nose": sh + [15, -60],
            "l_shoulder": sh, "r_shoulder": sh,
            "l_elbow": el - [0, gap_t[i] / 2], "r_elbow": el + [0, gap_t[i] / 2],
            "l_wrist": wr - [0, gap_t[i] / 2], "r_wrist": wr + [0, gap_t[i] / 2],
            "l_hip": hip, "r_hip": hip, "l_knee": knee_pt, "r_knee": knee_pt,
            "l_ankle": ankle, "r_ankle": ankle,
        }
        for name, p in J.items():
            pts[i, LM[name]] = p
        pts[i, 7] = pts[i, 8] = sh + [-12, -55]
    return PoseSequence(points=pts, visibility=np.ones((n, 33)), detected=np.ones(n, bool),
                        fps=fps, width=1280, height=720)


def _two_arm_pose(n, knee, hip_x, air, lean, upper, fore, fps, ears=True):
    """두 팔을 같이 쓰는 동작(블로킹·토스)용: 두 팔이 같은 방향으로 움직인다. 선수는 +x 쪽을 본다."""
    knee_a = np.radians(_lerp_keys(knee, n))
    hx, ln = _lerp_keys(hip_x, n), _lerp_keys(lean, n)
    up, fo = _lerp_keys(upper, n), _lerp_keys(fore, n)
    pts = np.zeros((n, 33, 2))
    for i in range(n):
        d = 2 * THIGH * np.sin(knee_a[i] / 2)
        ankle = np.array([hx[i], GROUND - air[i]])
        hip = ankle - [0, d]
        knee_pt = (hip + ankle) / 2 + [THIGH * np.cos(knee_a[i] / 2), 0]
        lx = ln[i] * TORSO
        sh = hip + [lx, -np.sqrt(max(TORSO ** 2 - lx ** 2, 1.0))]
        el = sh + UPPER * _dir(up[i])
        wr = el + FORE * _dir(fo[i])
        J = {"nose": sh + [15, -60], "l_shoulder": sh, "r_shoulder": sh, "l_elbow": el, "r_elbow": el,
             "l_wrist": wr, "r_wrist": wr, "l_hip": hip, "r_hip": hip, "l_knee": knee_pt, "r_knee": knee_pt,
             "l_ankle": ankle, "r_ankle": ankle}
        for name, p in J.items():
            pts[i, LM[name]] = p
        pts[i, 7] = pts[i, 8] = sh + [-12, -55]
    return PoseSequence(points=pts, visibility=np.ones((n, 33)), detected=np.ones(n, bool),
                        fps=fps, width=1280, height=720)


def make_block(good: bool = True, fps: float = 30.0, n: int = 50) -> PoseSequence:
    """가상 블로킹(네트는 +x 쪽). 0~12 준비, 17 앉기, 20 도약, 26 최고점, 32 착지."""
    air = np.zeros(n)
    h = 80.0 if good else 30.0
    for i in range(20, 33):
        u = (i - 20) / 12
        air[i] = h * 4 * u * (1 - u)
    if good:
        knee = {0: 160, 12: 160, 17: 120, 20: 168, 32: 168, 35: 130, 42: 160, 49: 165}
        hip_x = {0: 600, 49: 600}
        upper = {0: 2.0, 12: 2.0, 20: np.pi - 0.4, 26: np.pi - 0.35, 32: 2.0, 49: 1.0}
        fore = {0: np.pi - 0.2, 12: np.pi - 0.2, 20: np.pi - 0.35, 26: np.pi - 0.35, 32: 2.2, 49: 1.0}
    else:
        knee = {0: 168, 12: 168, 17: 160, 20: 170, 32: 170, 35: 170, 49: 170}
        hip_x = {0: 600, 20: 600, 32: 820, 49: 820}
        upper = {0: 0.3, 12: 0.3, 20: 2.6, 26: np.pi - 0.05, 32: 1.0, 49: 0.3}
        fore = {0: 0.3, 12: 0.3, 20: 3.4, 26: np.pi + 1.4, 32: 1.0, 49: 0.3}
    return _two_arm_pose(n, knee, hip_x, air, {0: 0.05, 49: 0.05}, upper, fore, fps)


def make_set(good: bool = True, fps: float = 30.0, n: int = 45) -> PoseSequence:
    """가상 토스(+x 쪽을 보고 받아 앞으로 보냄). 4~12 준비, 20 공 받기, 26 팔 다 뻗음."""
    air = np.zeros(n)
    if good:
        knee = {0: 160, 12: 150, 20: 140, 26: 168, 44: 168}
        lean = {0: 0.05, 44: 0.05}
        upper = {0: 1.0, 12: 1.4, 17: 1.7, 20: 1.75, 26: np.pi - 0.5, 34: np.pi - 0.5, 44: 1.0}
        fore = {0: 2.0, 12: 2.6, 17: np.pi - 0.15, 20: np.pi - 0.1, 26: np.pi - 0.45, 34: np.pi - 0.45, 44: 1.0}
    else:
        knee = {0: 165, 44: 165}
        lean = {0: 0.2, 20: 0.5, 44: 0.3}
        upper = {0: 1.0, 12: 1.2, 17: 2.2, 20: 2.3, 26: 2.45, 34: 2.45, 44: 1.0}
        fore = {0: 2.0, 12: 2.4, 17: 2.6, 20: 2.6, 26: 3.25, 34: 3.25, 44: 1.0}
    return _two_arm_pose(n, knee, {0: 600, 44: 600}, air, lean, upper, fore, fps)
