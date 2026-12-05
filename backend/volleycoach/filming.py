"""올린 영상이 분석하기 좋게 찍혔는지 점검한다. 결과 화면의 '촬영 점검' 카드에 쓴다.

각 항목: {"key", "label", "ok": True/False, "text"}. ok=False면 다음 촬영 때 고칠 점.
"""

from __future__ import annotations

import numpy as np

from .pose import LM

VIEW_TEXT = {
    "side": (True, "옆에서 찍혀 관절 각도를 정확하게 잴 수 있어요."),
    "oblique": (False, "비스듬히 찍혔어요. 선수의 옆모습이 보이도록 카메라를 옆으로 더 돌아가서 찍어 주세요. "
                       "지금은 각도 결과가 참고용이에요."),
    "front_back": (False, "정면이나 뒤에서 찍혔어요. 무릎·팔꿈치가 굽는 모습이 보이지 않아 각도를 정확히 잴 수 없어요. "
                          "선수 옆쪽에서 찍어 주세요."),
}


def check_filming(seq, view: str | None, wide: bool = False) -> list[dict]:
    items = []
    if view in VIEW_TEXT:
        ok, text = VIEW_TEXT[view]
        items.append({"key": "view", "label": "촬영 방향", "ok": ok, "text": text})

    det = seq.detected.astype(bool)
    if det.sum() >= 3:
        pts, vis = seq.points[det], seq.visibility[det]
        h = max(seq.height, 1)
        # 전신: 발목·손목이 보이고 화면 안에 있는지
        feet = [LM["l_ankle"], LM["r_ankle"]]
        hands = [LM["l_wrist"], LM["r_wrist"]]
        feet_seen = float(np.mean(vis[:, feet] > 0.5))
        feet_in = float(np.mean(pts[:, feet, 1] < h * 0.99))
        hands_in = float(np.mean(pts[:, hands, 1] > h * 0.01))
        if feet_seen < 0.7 or feet_in < 0.9:
            items.append({"key": "body", "label": "전신", "ok": False,
                          "text": "발이 화면 밖으로 나가거나 잘 안 보였어요. 발끝까지 화면에 들어오게 조금 더 뒤에서 찍어 주세요."})
        elif hands_in < 0.95:
            items.append({"key": "body", "label": "전신", "ok": False,
                          "text": "손이 화면 위로 나갔어요. 점프·팔을 뻗은 손끝까지 들어오게 위쪽에 여유를 두고 찍어 주세요."})
        else:
            items.append({"key": "body", "label": "전신", "ok": True, "text": "발끝부터 손끝까지 화면에 잘 들어왔어요."})

        # 크기: 선수 키(머리~발목)가 화면 높이에서 차지하는 비율
        tall = np.median(pts[:, [LM["l_ankle"], LM["r_ankle"]], 1].max(axis=1) - pts[:, LM["nose"], 1]) / h
        body_ok = items[-1]["ok"]
        if not body_ok:
            pass                # 몸이 잘렸으면 크기는 따로 말하지 않는다
        elif wide and tall < 0.2:
            items.append({"key": "size", "label": "선수 크기", "ok": False,
                          "text": f"풀샷이라 선수가 작게 찍혔어요(화면 높이의 {tall:.0%}). 고해상도로 확대해 분석했지만, "
                                  "4K로 찍거나 코트 절반만 담으면 관절을 더 정확하게 잡아요."})
        elif tall < 0.2:
            items.append({"key": "size", "label": "선수 크기", "ok": False,
                          "text": f"선수가 화면에서 작게 보였어요(화면 높이의 {tall:.0%}). "
                                  "조금 더 가까이(5~8m) 가거나, 선수가 화면 높이의 1/3 이상이 되게 찍어 주세요."})
        elif tall <= 0.8:
            items.append({"key": "size", "label": "선수 크기", "ok": True, "text": "선수가 알맞은 크기로 찍혔어요."})

    rate = seq.detection_rate
    if rate < 0.8:
        items.append({"key": "detect", "label": "인식", "ok": False,
                      "text": f"선수가 일부 장면({1 - rate:.0%})에서 인식되지 않았어요. 다른 사람이 가리지 않게, "
                              "밝은 곳에서, 창문(역광)을 등지지 않게 찍어 주세요."})

    if seq.fps < 40:
        items.append({"key": "fps", "label": "프레임", "ok": False,
                      "text": f"{seq.fps:.0f}fps 영상이에요. 휴대폰 카메라 설정에서 60fps로 찍으면 타점·도약 순간을 더 정확하게 잡아요."})
    else:
        items.append({"key": "fps", "label": "프레임", "ok": True, "text": f"{seq.fps:.0f}fps로 빠른 동작도 잘 잡혀요."})
    return items
