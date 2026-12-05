"""유니폼 등번호 읽기. '검정 1번'처럼 번호로 선수를 찾을 수 있게 한다.

글자 인식은 PP-OCR 글자 인식 모델(rapidocr-onnxruntime에 들어 있음)을 쓰되, 숫자만 읽도록 결과를 제한한다.
경기 영상의 등번호는 작고 흐려서 한 번에 잘라 읽으면 잘 안 된다. 그래서 사람 상자 안에서 번호가 있을 만한
여러 범위를 잘라 모두 읽어 보고 가장 확신하는 답을 쓴다. 한 선수를 여러 장면에서 읽어 투표로 정한다.
"""

from __future__ import annotations

import itertools
import logging
import re

import cv2
import numpy as np

log = logging.getLogger(__name__)

_REC = None
# 사람 상자(머리~발) 안에서 등번호를 찾아볼 범위: (위, 아래, 왼쪽, 오른쪽) 비율
WINDOWS = [w for w in itertools.product((0.12, 0.16, 0.2), (0.35, 0.42), (0.2, 0.3), (0.8, 0.9))]
MIN_CONF = 0.8


def _recognizer():
    """(인식기, 숫자 클래스 번호들). 처음 한 번만 불러온다. 설치가 안 돼 있으면 None."""
    global _REC
    if _REC is None:
        try:
            import rapidocr_onnxruntime  # noqa: F401  (아래 모듈 경로를 등록한다)
            from pathlib import Path

            from rapidocr_onnxruntime.ch_ppocr_v3_rec import TextRecognizer
            from rapidocr_onnxruntime.utils import concat_model_path, read_yaml

            root = Path(rapidocr_onnxruntime.__file__).parent
            rec = TextRecognizer(concat_model_path(read_yaml(str(root / "config.yaml")))["Rec"])
            chars = rec.postprocess_op.character
            _REC = (rec, [0] + [chars.index(d) for d in "0123456789"])
        except Exception:
            log.exception("jersey number reader unavailable")
            _REC = False
    return _REC or None


def _decode(p: np.ndarray, idx: list[int]) -> tuple[str, float]:
    """CTC 결과에서 숫자만 남겨 읽기. (글자, 평균 확신도)."""
    q = p[:, idx]
    a = q.argmax(1)
    out, probs, prev = [], [], 0
    for t, k in enumerate(a):
        if k != 0 and k != prev:
            out.append(str(k - 1))
            probs.append(q[t, k])
        prev = k
    return "".join(out), float(np.mean(probs)) if probs else 0.0


def read_number(img: np.ndarray, box) -> tuple[str | None, float]:
    """한 장면에서 사람 상자(x, y, w, h) 속 등번호. 못 읽으면 (None, 0)."""
    r = _recognizer()
    if r is None:
        return None, 0.0
    rec, idx = r
    x, y, w, h = [float(v) for v in box[:4]]
    H, W = img.shape[:2]
    crops = []
    for a0, a1, b0, b1 in WINDOWS:
        y0, y1 = int(max(0, y + a0 * h)), int(min(H, y + a1 * h))
        x0, x1 = int(max(0, x + b0 * w)), int(min(W, x + b1 * w))
        if y1 - y0 < 6 or x1 - x0 < 4:
            continue
        c = img[y0:y1, x0:x1]
        crops.append(cv2.resize(c, (max(8, int(48 * c.shape[1] / c.shape[0])), 48), interpolation=cv2.INTER_CUBIC))
    if not crops:
        return None, 0.0
    ratio = max(c.shape[1] / c.shape[0] for c in crops)
    batch = np.concatenate([rec.resize_norm_img(c, ratio)[None] for c in crops]).astype(np.float32)
    preds = rec.session(batch)[0]
    best = (None, 0.0)
    for p in preds:
        text, conf = _decode(p, idx)
        if re.fullmatch(r"[0-9]{1,2}", text) and conf > best[1]:
            best = (text.lstrip("0") or "0", conf)
    return best if best[1] >= MIN_CONF else (None, best[1])


def track_number(get_frame, boxes: dict[int, list], samples: int = 8) -> str | None:
    """한 선수(프레임 → 상자)의 등번호를 여러 장면에서 읽어 투표로 정한다. 확실하지 않으면 None.

    get_frame(f): 그 프레임 이미지. boxes의 좌표는 그 이미지 기준.
    """
    if _recognizer() is None or not boxes:
        return None
    frames = sorted(boxes)
    pick = [frames[int(i)] for i in np.linspace(0, len(frames) - 1, min(samples, len(frames)))]
    votes: dict[str, float] = {}
    for f in pick:
        img = get_frame(f)
        if img is None:
            continue
        num, conf = read_number(img, boxes[f])
        if num:
            votes[num] = votes.get(num, 0.0) + conf
    if not votes:
        return None
    num, score = max(votes.items(), key=lambda kv: kv[1])
    # 한 번만 읽힌 번호는 우연일 수 있다: 두 번 이상이거나, 다른 번호보다 확실히 많을 때만
    if score < 1.6 or score < 0.6 * sum(votes.values()):
        return None
    return num


def box_from_pose(pts: np.ndarray, width: int, height: int) -> list[float]:
    """자세 좌표로 사람 검출 상자와 비슷한 상자(머리 위 여유 포함)를 만든다."""
    lo, hi = pts.min(0), pts.max(0)
    hh = hi[1] - lo[1]
    y0 = max(0.0, lo[1] - 0.1 * hh)
    x0, x1 = max(0.0, lo[0] - 0.05 * hh), min(float(width), hi[0] + 0.05 * hh)
    return [float(x0), float(y0), float(x1 - x0), float(min(float(height), hi[1]) - y0)]
