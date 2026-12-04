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
