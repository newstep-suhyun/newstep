"""분석 결과를 JSON 리포트(잘한 점 / 개선할 점)로 정리한다."""

from __future__ import annotations

import json
from pathlib import Path

from .annotate import save_keyframes
from .pose import extract_pose, read_frames
from .spike import analyze_spike


def build_report(analysis, seq, images: dict[str, str]) -> dict:
    data = analysis.to_dict(seq.fps, seq.offset)
    ms = analysis.metrics
    data["video"] = {
        "fps": round(seq.fps, 2),
        "frames": len(seq),
        "duration_sec": round(len(seq) / seq.fps, 2),
        "detection_rate": round(seq.detection_rate, 2),
    }
    def text(m):
        return m.feedback + (" (촬영 각도 때문에 참고용)" if m.confidence == "low" else "")

    data["strengths"] = [text(m) for m in ms if m.status == "good"]
    data["improvements"] = [
        {"issue": text(m), "how": m.tip, "metric": m.key, "confidence": m.confidence}
        for m in sorted((m for m in ms if m.status in ("improve", "ok")),
                        key=lambda m: (m.confidence == "low", m.status != "improve", m.priority))
    ]
    data["images"] = images
    return data


def analyze_video(video_path: str | Path, out_dir: str | Path) -> dict:
    out_dir = Path(out_dir)
    frames, fps = read_frames(video_path)
    seq = extract_pose(frames, fps)
    analysis = analyze_spike(seq)
    clip = frames[seq.offset:seq.offset + len(seq)]
    images = save_keyframes(clip, seq, analysis, out_dir)
    report = build_report(analysis, seq, images)
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
