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


def analyze_video(video_path: str | Path, out_dir: str | Path, on_progress=None) -> dict:
    """영상 분석 전체 과정. on_progress(단계, 0~1 진행률)로 진행 상황을 알린다."""
    def progress(stage: str, frac: float):
        if on_progress:
            on_progress(stage, frac)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    progress("영상 읽는 중", 0.02)
    frames, fps, truncated = read_frames(video_path)
    progress("자세 인식 중", 0.05)
    seq = extract_pose(frames, fps, on_progress=lambda f: progress("자세 인식 중", 0.05 + 0.8 * f))
    progress("동작 분석 중", 0.88)
    analysis = analyze_spike(seq)
    if truncated:
        analysis.warnings.insert(0, "영상이 길어 앞 15초만 분석했습니다. 스파이크 한 번이 담긴 짧은 영상을 올려 주세요.")
    progress("결과 이미지 만드는 중", 0.92)
    clip = frames[seq.offset:seq.offset + len(seq)]
    images = save_keyframes(clip, seq, analysis, out_dir)
    report = build_report(analysis, seq, images)
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    progress("완료", 1.0)
    return report
