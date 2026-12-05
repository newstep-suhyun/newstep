"""분석 결과를 JSON 리포트(잘한 점 / 개선할 점)로 정리한다."""

from __future__ import annotations

import json
import pickle
from pathlib import Path

from .annotate import save_candidate_images, save_keyframes, save_motion_video, save_scene_images
from .pose import _center_scale, arm_action_frame, detect_people, platform_frame, ensure_model, rank_candidates, read_frames, sequence_for, track_from_point
from .skills import DEFAULT, analyze, analyze_any_view, skill_name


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


def find_players(video_path: str | Path, out_dir: str | Path, on_progress=None) -> dict:
    """1단계: 영상 속 사람을 모두 인식하고 스파이커 후보를 고른다.

    {"candidates": 후보 정보(사진 포함), "scenes": 직접 지정용 장면 사진}을 돌려준다.
    """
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
    try:
        cands = rank_candidates(detections, fps, w, h)
    except ValueError:            # 자동으로 못 찾아도 사용자가 직접 지정할 수 있게 계속 진행
        cands = []
    with (out_dir / "detections.pkl").open("wb") as f:
        pickle.dump({"detections": detections, "fps": fps, "truncated": truncated, "size": (w, h)}, f)
    from .skill_guess import guess_skill

    guess = guess_skill(cands[0], fps) if cands else None    # 고른 기술과 달라 보이면 안내용
    return {"candidates": save_candidate_images(frames, cands, fps, out_dir),
            "scenes": save_scene_images(frames, fps, out_dir), "guess": guess}


def analyze_player(video_path: str | Path, out_dir: str | Path, choice: int = 0, chosen_by_user: bool = False,
                   on_progress=None, point: tuple[int, float, float] | None = None, precise: bool = False,
                   skill: str = DEFAULT) -> dict:
    """2단계: 고른 선수의 동작(skill: spike/serve)을 분석해 리포트와 이미지를 만든다.

    choice: 후보 번호(0부터). point=(프레임, x비율, y비율)이면 그 위치를 누른 선수를 직접 따라가 분석한다.
    precise: 고정밀 모델로 선수 주변을 확대해 다시 인식한다(더 정확하지만 느림).
    """
    def progress(stage: str, frac: float):
        if on_progress:
            on_progress(stage, frac)

    out_dir = Path(out_dir)
    with (out_dir / "detections.pkl").open("rb") as f:      # 이 서버가 1단계에서 직접 저장한 파일
        saved = pickle.load(f)
    fps, (w, h) = saved["fps"], saved["size"]
    frames, _, _ = read_frames(video_path)
    if precise and point is None:
        # 후보 선수: 점프 최고점 근처에서 그 선수 위치를 시작점으로 삼아 고정밀로 다시 따라간다
        cand = rank_candidates(saved["detections"], fps, w, h)[choice]
        key = {"serve": arm_action_frame, "toss": arm_action_frame, "receive": platform_frame}.get(skill, lambda c: c["peak"])(cand)
        f = min(cand["track"], key=lambda k: abs(k - key))
        cx, cy = _center_scale(cand["track"][f][0])[0]
        point = (f, cx / w, cy / h)
    if point is not None:
        stage = "고정밀로 선수 인식 중" if precise else "선택한 선수 따라가는 중"
        progress(stage, 0.86)
        f, x, y = point
        model = ensure_model(variant="heavy") if precise else None
        cand = track_from_point(frames, fps, int(f), (x * w, y * h), model_path=model,
                                on_progress=lambda r: progress(stage, 0.86 + 0.08 * r),
                                detections=saved["detections"])
        seq = sequence_for(cand, fps, w, h, "고정밀 모드로 선택한 선수를 분석했습니다" if precise
                           else "직접 지정한 선수를 분석했습니다", skill=skill)
    else:
        seq = _candidate_sequence(saved, choice, chosen_by_user, skill)
    return _finish_report(seq, frames, saved["truncated"], out_dir, progress, precise, skill)


def _candidate_sequence(saved: dict, choice: int, chosen_by_user: bool, skill: str = DEFAULT):
    fps, (w, h) = saved["fps"], saved["size"]
    cands = rank_candidates(saved["detections"], fps, w, h)
    if not 0 <= choice < len(cands):
        raise ValueError("선택한 선수를 찾을 수 없습니다. 다시 올려 주세요.")
    if chosen_by_user:
        prefix = "선택한 선수를 분석했습니다"
    elif len(cands) > 1:
        prefix = f"{len(cands)}명 중 동작이 가장 뚜렷한 선수를 자동으로 골라 분석했습니다"
    else:
        prefix = ""
    return sequence_for(cands[choice], fps, w, h, prefix, skill)


def _finish_report(seq, frames, truncated: bool, out_dir: Path, progress, precise: bool = False,
                   skill: str = DEFAULT) -> dict:
    progress("동작 분석 중", 0.95)
    analysis = analyze_any_view(seq, skill, frames, precise,
                                lambda r: progress("3D 자세 계산 중", 0.95 + 0.01 * r))
    name = skill_name(analysis.skill)
    if truncated:
        analysis.warnings.insert(0, f"영상이 길어 앞 15초만 분석했습니다. {name} 한 번이 담긴 짧은 영상을 올려 주세요.")
    progress("결과 이미지 만드는 중", 0.96)
    clip = frames[seq.offset:seq.offset + len(seq)]
    images = save_keyframes(clip, seq, analysis, out_dir)
    report = build_report(analysis, seq, images)
    report["precise"] = precise
    report["skill_name"] = skill_name(analysis.skill, analysis.kind)
    try:                       # 고른 기술과 동작이 달라 보이면 결과 화면에서 안내
        from .skill_guess import guess_sequence

        report["guess"] = guess_sequence(seq)
    except Exception:
        report["guess"] = None
    try:                       # 다음 촬영 때 고칠 점
        from .filming import check_filming

        report["filming"] = check_filming(seq, report.get("view"))
    except Exception:
        report["filming"] = []
    progress("슬로우 영상 만드는 중", 0.98)
    try:
        report["motion"] = save_motion_video(clip, seq, analysis, out_dir)
    except Exception:          # 영상 만들기에 실패해도 분석 결과는 보여 준다
        import traceback
        traceback.print_exc()
        report["motion"] = None
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    progress("완료", 1.0)
    return report


def analyze_video(video_path: str | Path, out_dir: str | Path, on_progress=None, choice: int = 0,
                  skill: str = DEFAULT) -> dict:
    """영상 분석 전체 과정(명령줄용). 선수는 자동으로(또는 choice 번째 후보) 고른다."""
    find_players(video_path, out_dir, on_progress)
    return analyze_player(video_path, out_dir, choice, chosen_by_user=choice > 0, on_progress=on_progress, skill=skill)
