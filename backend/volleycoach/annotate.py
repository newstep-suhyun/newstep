"""핵심 장면 이미지에 뼈대·각도·평가를 그려 넣는다."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .pose import LM, SKELETON, PoseSequence
from .spike import SpikeAnalysis

COLORS = {"good": (80, 175, 76), "ok": (0, 170, 255), "improve": (60, 60, 230), "unknown": (160, 160, 160)}
PHASE_LABEL = {"load": "1 LOAD", "takeoff": "2 TAKEOFF", "contact": "3 CONTACT", "landing": "4 LANDING"}

# 지표별로 이미지에 표시할 관절(각도 꼭짓점)과 짧은 영문 라벨
METRIC_DRAW = {
    "knee_load": ("knee", "Knee"),
    "elbow_contact": ("elbow", "Elbow"),
    "arm_reach": ("shoulder", "Arm"),
    "landing_knee": ("knee", "Knee"),
    "elbow_cocking": ("elbow", "Elbow lift"),
}


def _pt(seq: PoseSequence, name: str, i: int) -> tuple[int, int]:
    x, y = seq.points[i, LM[name]]
    return int(x), int(y)


def _label(img, text, org, color, scale=0.6):
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, 2, cv2.LINE_AA)


def draw_frame(frame: np.ndarray, seq: PoseSequence, i: int, analysis: SpikeAnalysis, title: str) -> np.ndarray:
    img = frame.copy()
    p = analysis.hitting_arm[0]
    hit_bones = {(f"{p}_shoulder", f"{p}_elbow"), (f"{p}_elbow", f"{p}_wrist")}
    for a, b in SKELETON:
        color = (0, 220, 255) if (a, b) in hit_bones else (255, 255, 255)
        cv2.line(img, _pt(seq, a, i), _pt(seq, b, i), color, 3, cv2.LINE_AA)
    for name in LM:
        if name != "nose":
            cv2.circle(img, _pt(seq, name, i), 4, (40, 40, 40), -1, cv2.LINE_AA)

    # 이 프레임에 해당하는 지표 표시
    y = 60
    k = 0
    for m in analysis.metrics:
        if m.frame != i or m.value is None:
            continue
        color = COLORS[m.status]
        if m.key in METRIC_DRAW:
            joint, short = METRIC_DRAW[m.key]
            jname = f"{p}_{joint}" if joint in ("elbow", "shoulder") else f"{p}_knee"
            cx, cy = _pt(seq, jname, i)
            cv2.circle(img, (cx, cy), 14, color, 3, cv2.LINE_AA)
            unit = "deg" if "°" in m.unit else ""
            text = f"{short} {m.value:.0f}{unit}" if unit else f"{short} {m.value:.2f}"
            _label(img, text, (cx + 18, cy - 10 + 24 * k), color)
            k += 1
        mark = {"good": "GOOD", "ok": "OK", "improve": "FIX", "unknown": "?"}[m.status]
        if m.confidence == "low":
            mark += "?"
        _label(img, f"[{mark}] {m.key}", (12, y), color, 0.55)
        y += 24

    cv2.rectangle(img, (0, 0), (img.shape[1], 34), (30, 30, 30), -1)
    _label(img, title, (12, 24), (255, 255, 255), 0.7)
    return img


def save_keyframes(frames: list[np.ndarray], seq: PoseSequence, analysis: SpikeAnalysis, out_dir: Path) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: dict[str, str] = {}
    tiles = []
    for phase, label in PHASE_LABEL.items():
        i = getattr(analysis.phases, phase)
        if i is None:
            continue
        # 지표가 다른 프레임(예: 활 당기기 최대 순간)에 기록된 경우도 해당 장면에 표시되도록
        img = draw_frame(frames[i], seq, i, analysis, f"{label}  t={(i + seq.offset) / seq.fps:.2f}s")
        path = out_dir / f"{phase}.jpg"
        cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 90])
        saved[phase] = path.name
        tiles.append(img)
    for m in analysis.metrics:
        if m.frame is not None and m.frame not in [getattr(analysis.phases, p) for p in PHASE_LABEL]:
            img = draw_frame(frames[m.frame], seq, m.frame, analysis, f"{m.key}  t={(m.frame + seq.offset) / seq.fps:.2f}s")
            path = out_dir / f"{m.key}.jpg"
            cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 90])
            saved[m.key] = path.name
    if tiles:
        h = 360
        resized = [cv2.resize(t, (int(t.shape[1] * h / t.shape[0]), h)) for t in tiles]
        sheet = np.hstack(resized)
        cv2.imwrite(str(out_dir / "summary.jpg"), sheet, [cv2.IMWRITE_JPEG_QUALITY, 88])
        saved["summary"] = "summary.jpg"
    return saved
