"""분석 결과를 JSON 리포트(잘한 점 / 개선할 점)로 정리한다."""

from __future__ import annotations

import json
import pickle
from pathlib import Path

from .annotate import save_candidate_images, save_keyframes
from .pose import detect_people, rank_candidates, read_frames, sequence_for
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


def find_players(video_path: str | Path, out_dir: str | Path, on_progress=None) -> list[dict]:
    """1단계: 영상 속 사람을 모두 인식하고 스파이커 후보를 고른다. 후보 정보(사진 포함)를 돌려준다."""
    def progress(stage: str, frac: float):
        if on_progress:
            on_progress(stage, frac)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    progress("영상 읽는 중", 0.02)
    frames, fps, truncated = read_frames(video_path)
    progress("자세 인식 중", 0.05)
    detections = detect_people(frames, fps, on_progress=lambda f: progress("자세 인식 중", 0.05 + 0.75 * f))
    progress("선수 찾는 중", 0.82)
    h, w = frames[0].shape[:2]
    cands = rank_candidates(detections, fps, w, h)
    with (out_dir / "detections.pkl").open("wb") as f:
        pickle.dump({"detections": detections, "fps": fps, "truncated": truncated, "size": (w, h)}, f)
    return save_candidate_images(frames, cands, fps, out_dir)


def analyze_player(video_path: str | Path, out_dir: str | Path, choice: int = 0, chosen_by_user: bool = False,
                   on_progress=None) -> dict:
    """2단계: 고른 선수(후보 번호 choice, 0부터)의 스파이크를 분석해 리포트와 이미지를 만든다."""
    def progress(stage: str, frac: float):
        if on_progress:
            on_progress(stage, frac)

    out_dir = Path(out_dir)
    with (out_dir / "detections.pkl").open("rb") as f:      # 이 서버가 1단계에서 직접 저장한 파일
        saved = pickle.load(f)
    fps, (w, h) = saved["fps"], saved["size"]
    cands = rank_candidates(saved["detections"], fps, w, h)
    if not 0 <= choice < len(cands):
        raise ValueError("선택한 선수를 찾을 수 없습니다. 다시 올려 주세요.")
    if chosen_by_user:
        prefix = "선택한 선수를 분석했습니다"
    elif len(cands) > 1:
        prefix = f"{len(cands)}명 중 스파이커로 보이는 선수를 자동으로 골라 분석했습니다"
    else:
        prefix = ""
    seq = sequence_for(cands[choice], fps, w, h, prefix)
    progress("동작 분석 중", 0.88)
    analysis = analyze_spike(seq)
    if saved["truncated"]:
        analysis.warnings.insert(0, "영상이 길어 앞 15초만 분석했습니다. 스파이크 한 번이 담긴 짧은 영상을 올려 주세요.")
    progress("결과 이미지 만드는 중", 0.92)
    frames, _, _ = read_frames(video_path)
    clip = frames[seq.offset:seq.offset + len(seq)]
    images = save_keyframes(clip, seq, analysis, out_dir)
    report = build_report(analysis, seq, images)
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "detections.pkl").unlink(missing_ok=True)
    progress("완료", 1.0)
    return report


def analyze_video(video_path: str | Path, out_dir: str | Path, on_progress=None, choice: int = 0) -> dict:
    """영상 분석 전체 과정(명령줄용). 선수는 자동으로(또는 choice 번째 후보) 고른다."""
    find_players(video_path, out_dir, on_progress)
    return analyze_player(video_path, out_dir, choice, chosen_by_user=choice > 0, on_progress=on_progress)
