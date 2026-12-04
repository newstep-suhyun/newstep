"""영상 속 동작이 어떤 기술인지 대략 추정한다. 사용자가 고른 기술과 달라 보일 때 안내하기 위한 것.

확실해 보일 때만 추정하고, 애매하면 None. 스파이크와 점프 서브는 모양이 비슷해 서로 맞는 것으로 본다.
"""

from __future__ import annotations

import numpy as np

from .geometry import angle
from .pose import LM, _track_arrays, smooth

NAMES = {"spike": "스파이크", "serve": "서브", "receive": "리시브·디그", "block": "블로킹", "toss": "토스"}


def guess_skill(cand: dict, fps: float) -> dict | None:
    """{"skill", "name", "fits": [맞는 기술들], "reason"} 또는 None."""
    pts, _, _ = _track_arrays(cand["track"], cand["s0"], cand["s1"])
    sp = smooth(pts)
    if len(sp) < max(8, int(0.4 * fps)):
        return None
    j = lambda k: sp[:, LM[k]]
    sh = (j("l_shoulder") + j("r_shoulder")) / 2
    hip = (j("l_hip") + j("r_hip")) / 2
    knee_y = np.maximum(j("l_knee")[:, 1], j("r_knee")[:, 1])
    torso = max(float(np.median(np.linalg.norm(sh - hip, axis=1))), 1.0)
    head_y = j("nose")[:, 1]
    lw, rw = j("l_wrist"), j("r_wrist")
    up_l = lw[:, 1] < head_y - 0.15 * torso
    up_r = rw[:, 1] < head_y - 0.15 * torso
    one_up, both_up = up_l ^ up_r, up_l & up_r
    one_up = one_up & (np.linalg.norm(lw - rw, axis=1) > 0.8 * torso)    # 한 팔만 높이(두 손이 떨어져 있음)
    gap = np.linalg.norm(lw - rw, axis=1) / torso
    elbows = (angle(j("l_shoulder"), j("l_elbow"), lw) + angle(j("r_shoulder"), j("r_elbow"), rw)) / 2
    low_y = np.maximum(lw[:, 1], rw[:, 1])
    high_y = np.minimum(lw[:, 1], rw[:, 1])
    hands = (lw + rw) / 2
    reach = np.abs(hands[:, 0] - hip[:, 0]) / torso       # 손이 몸 앞으로 나간 정도 (옆에서 찍으면 차렷 팔은 0 근처)
    speed = np.r_[0, np.linalg.norm(np.diff(hands, axis=0), axis=1)] / torso
    # 두 팔을 모아 몸 앞 아래로 뻗고, 그 모양을 잠시 유지(도약 때 팔을 앞으로 휘두르는 순간은 빠르게 지나감)
    platform = (gap < 0.45) & (high_y > sh[:, 1] + 0.3 * torso) & (low_y < knee_y) & (elbows > 140) \
        & (reach > 0.4) & (speed < 0.08)
    near_face = (np.abs(hands[:, 0] - j("nose")[:, 0]) < 0.6 * torso) & (high_y > head_y - 0.6 * torso)
    set_high = (gap < 0.6) & (low_y < head_y) & (elbows < 150) & near_face

    k = max(3, int(0.1 * fps))

    def longest(mask):
        best = run = 0
        for v in mask:
            run = run + 1 if v else 0
            best = max(best, run)
        return best

    jump, peak = cand["jump"], cand["peak"] - cand["s0"]

    def out(skill, fits, reason):
        return {"skill": skill, "name": NAMES[skill], "fits": fits, "reason": reason}

    if longest(platform) >= k and both_up.sum() < k:
        return out("receive", ["receive"], "두 팔을 모아 몸 앞 아래에서 공을 받는 동작이 보여요.")
    # 블로킹: 점프 최고점에서 두 손이 머리 위 높이(이마 높이보다 훨씬 위)로 함께 올라감
    a, b = max(0, peak - 5), min(len(sp), peak + 6)
    if 0.2 <= jump <= 1.5 and (both_up[a:b] & ~near_face[a:b]).mean() > 0.6:
        return out("block", ["block"], "점프하면서 두 팔을 함께 머리 위로 뻗는 동작이 보여요.")
    # 토스: 두 손을 이마 위에 모은 채(팔꿈치 굽힘) 잠시 머무름. 한 팔만 드는 동작은 거의 없음. 점프 토스도 포함
    from .geometry import local_lift
    ankle_y = np.maximum(j("l_ankle")[:, 1], j("r_ankle")[:, 1])
    grounded = local_lift(ankle_y, int(0.6 * fps)) / torso < 0.1
    # 발이 땅에 있는 동안 이미 손을 이마 위에 모으고 있어야 토스(블로킹은 뛰면서 손을 올림)
    if jump <= 1.5 and longest(set_high & grounded) >= k and one_up.sum() < max(k, longest(set_high) // 2):
        return out("toss", ["toss"], "두 손을 이마 위에 모아 공을 받아 보내는 동작이 보여요.")
    if 0.35 <= jump <= 1.5:
        if (up_l | up_r).sum() >= k:
            return out("spike", ["spike", "serve"], "점프하면서 한 팔로 때리는 동작이 보여요.")
        return None
    if jump < 0.2:
        if one_up.sum() >= k and set_high.sum() < k:
            return out("serve", ["serve"], "점프 없이 한 팔을 머리 위로 들어 때리는 동작이 보여요.")
    return None


def guess_sequence(seq) -> dict | None:
    """분석한 선수의 자세 기록(PoseSequence)으로 추정. 결과 화면에서 고른 기술과 맞는지 다시 확인할 때 쓴다."""
    from .pose import jump_score

    pts = seq.points
    if len(pts) < 8:
        return None
    jump, peak = jump_score(smooth(pts), seq.fps)
    track = {i: (pts[i], seq.visibility[i]) for i in range(len(pts)) if seq.detected[i]}
    if len(track) < 8:
        return None
    return guess_skill(dict(track=track, s0=0, s1=len(pts) - 1, jump=jump, peak=peak), seq.fps)
