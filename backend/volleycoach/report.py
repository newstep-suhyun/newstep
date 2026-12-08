"""분석 결과를 JSON 리포트(잘한 점 / 개선할 점)로 정리한다."""

from __future__ import annotations

import json
import pickle
from dataclasses import replace
from pathlib import Path

import numpy as np

from .annotate import (
    save_candidate_images,
    save_keyframes,
    save_motion_video,
    save_scene_images,
)
from .ball import hand_contacts
from .pose import (
    LM,
    WINDOWS,
    action_centers,
    detect_people,
    ensure_model,
    native_step,
    rank_candidates,
    read_frames,
    read_window,
    sequence_for,
    track_from_point,
)
from .skills import DEFAULT, analyze_any_view, skill_name
from .view3d import world_landmarks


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


def find_players(video_path: str | Path, out_dir: str | Path, on_progress=None, target: str | None = None) -> dict:
    """1단계: 영상 속 사람을 모두 인식하고 스파이커 후보를 고른다.

    {"candidates": 후보 정보(사진 포함), "scenes": 직접 지정용 장면 사진}을 돌려준다.
    target: 찾는 선수의 등번호(선택). 등번호를 읽어 그 번호 선수를 맨 앞에 추천한다.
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
    touches, numbers = [], {}
    try:
        cands = rank_candidates(detections, fps, w, h)
        progress("공 따라가는 중", 0.82)
        from .ball import find_touches

        touches = find_touches(frames, fps, float(np.median([c["size"] for c in cands])), detections)
        progress("등번호 읽는 중", 0.83)
        numbers = _read_numbers(frames, rank_candidates(detections, fps, w, h, touches, limit=None), w, h)
        cands = rank_candidates(detections, fps, w, h, touches, numbers, target)
    except ValueError:            # 자동으로 못 찾아도 사용자가 직접 지정할 수 있게 계속 진행
        cands = []
    from .wide import is_wide

    wide = None
    if is_wide(detections, h):
        # 풀샷(코트 전체): 선수가 작아 일반 인식으로는 거의 안 잡힌다 → 고해상도 조각에서 사람 찾기
        from .wide import save_wide_candidates, wide_candidates

        progress("풀샷 영상: 고해상도로 선수 찾는 중", 0.83)
        wcands, hi, touches = wide_candidates(video_path, frames, fps, on_progress=lambda r: progress(
            "풀샷 영상: 고해상도로 선수 찾는 중", 0.83 + 0.1 * r), target=target)
        wide = [{"frame": c["frame"], "x": (c["box"][0] + c["box"][2] / 2) / w,
                 "y": (c["box"][1] + c["box"][3] / 2) / h, "track": c.get("track")} for c in wcands]
        info = save_wide_candidates(frames, hi, wcands, fps, out_dir)
        del hi
    with (out_dir / "detections.pkl").open("wb") as f:
        pickle.dump({"detections": detections, "fps": fps, "truncated": truncated, "size": (w, h), "wide": wide,
                     "touches": touches, "numbers": numbers, "target": target}, f)
    if wide is not None:
        return {"candidates": info, "scenes": save_scene_images(frames, fps, out_dir, touches=touches), "guess": None,
                "wide": True, "target": target}
    from .skill_guess import guess_skill

    guess = guess_skill(cands[0], fps) if cands else None    # 고른 기술과 달라 보이면 안내용
    return {"candidates": save_candidate_images(frames, cands, fps, out_dir),
            "scenes": save_scene_images(frames, fps, out_dir, touches=touches), "guess": guess, "target": target}


def _read_numbers(frames, cands: list[dict], w: int, h: int) -> dict:
    """선수 궤적마다 등번호를 읽는다. {궤적 이름: 번호}. 못 읽은 선수는 빠진다."""
    from .jersey import box_from_pose, track_number

    out = {}
    for c in cands:
        boxes = {f: box_from_pose(p, w, h) for f, (p, _) in c["track"].items()}
        num = track_number(lambda f: frames[f], boxes)
        if num:
            out[c["key"]] = num
    return out


def analyze_player(video_path: str | Path, out_dir: str | Path, choice: int = 0, chosen_by_user: bool = False,
                   on_progress=None, point: tuple[int, float, float] | None = None, precise: bool = False,
                   skill: str = DEFAULT, moments: dict | list | None = None, focus: float | None = None) -> dict:
    """2단계: 고른 선수의 동작(skill: spike/serve)을 분석해 리포트와 이미지를 만든다.

    choice: 후보 번호(0부터). point=(프레임, x비율, y비율)이면 그 위치를 누른 선수를 직접 따라가 분석한다.
    precise: 고정밀 모델로 선수 주변을 확대해 다시 인식한다(더 정확하지만 느림).
    moments: 사용자가 결과 화면에서 고친 장면 {단계: 영상 시각(초)}(여러 번 한 동작이면 동작마다 하나씩 든 목록).
      자동으로 찾은 장면 대신 쓴다.
    focus: 같은 동작을 여러 번 했을 때 자세히 볼 동작의 영상 시각(초). 없으면 선수가 가장 잘 보이는 동작.
    """
    shown = [0.0]

    def progress(stage: str, frac: float):          # 여러 동작을 차례로 분석해도 진행률은 뒤로 가지 않게
        shown[0] = max(shown[0], frac)
        if on_progress:
            on_progress(stage, shown[0])

    out_dir = Path(out_dir)
    with (out_dir / "detections.pkl").open("rb") as f:      # 이 서버가 1단계에서 직접 저장한 파일
        saved = pickle.load(f)
    fps, (w, h) = saved["fps"], saved["size"]
    cache = _Cache(out_dir)
    if saved.get("wide") is not None:          # 풀샷: 축소 프레임 없이 고해상도 구간만 읽는다(메모리 절약)
        return _wide_player(video_path, out_dir, saved, choice, point, skill, progress, cache, moments)
    lo: list = []                               # 30fps 프레임(필요할 때만 읽는다)

    def lo_frames():
        if not lo:
            lo.extend(read_frames(video_path)[0])
        return lo

    if point is not None:
        who = ("pt", int(point[0]), round(float(point[1]), 4), round(float(point[2]), 4))
        prefix = "고정밀 모드로 선택한 선수를 분석했습니다" if precise else "직접 지정한 선수를 분석했습니다"

        def track():
            stage = "선택한 선수 따라가는 중"
            progress(stage, 0.86)
            f, x, y = point
            return track_from_point(lo_frames(), fps, int(f), (x * w, y * h),
                                    on_progress=lambda r: progress(stage, 0.86 + 0.04 * r),
                                    detections=saved["detections"])
        cand = cache.get(("track30",) + who, track)
        cand = dict(cand, touches=_touches_for(cand, saved.get("touches"), fps))
    else:
        who = ("c", choice)
        cand, prefix = _candidate(saved, choice, chosen_by_user)
        if precise:
            prefix = "고정밀 모드로 선택한 선수를 분석했습니다"
        cand = _extend_track(video_path, cand, fps, (w, h), skill, cache, who, progress)
    ns = native_step(video_path)
    step = ns[1] if ns and abs(ns[0] / ns[1] - fps) < 0.5 else 1
    refine = precise or step > 1
    centers = action_centers(cand, fps, skill)
    if len(centers) > 1:
        # 자세히 보여 줄 대표 동작: 선수가 잘 보이고 구간이 잘리지 않은 것(비슷하면 원래 순서대로)
        pre, post = WINDOWS.get(skill, WINDOWS["spike"])

        def quality(c):
            q = sequence_for(cand, fps, w, h, "", skill, center=c)
            return round(float(q.detected.mean()) * min(1.0, len(q) / ((pre + post) * fps)), 1)
        centers.sort(key=lambda c: -quality(c))
        if focus is not None:                   # 사용자가 결과 화면에서 고른 동작을 자세히 본다
            centers.sort(key=lambda c: abs(c / fps - float(focus)))

    def prepare(k: int, c: int):
        """k번째 동작(기준 순간 c)의 (자세 시퀀스, 프레임 목록, 3D 좌표 함수)."""
        seq = sequence_for(cand, fps, w, h, prefix if k == 0 else "", skill, center=c)
        frames = None
        if refine:
            # 동작 구간(2~4초)만 원본 fps(60fps 영상이면 60fps)로, 고정밀이면 무거운 모델로 다시 따라간다
            lo.clear()                          # 메모리 절약: 30fps 프레임은 더 안 쓴다
            refined = _refine(video_path, cache, who, seq, fps, step, w, h, precise, skill,
                              prefix if k == 0 else "", progress, center=c * step)
            if refined is not None:
                seq, frames = refined
        if frames is None:
            frames = lo_frames()
        wkey = ("world", who, precise, round(seq.fps, 3), seq.offset, len(seq))
        progress("공 맞는 순간 찾는 중", 0.94)
        seq = replace(seq, ball_contacts=tuple(cache.get(("ball",) + wkey[1:], lambda: hand_contacts(frames, seq))))
        world = lambda: cache.get(wkey, lambda: world_landmarks(
            frames, seq, precise, lambda r: progress("3D 자세 계산 중", 0.95 + 0.01 * r)))
        return seq, frames, world

    # 같은 기술을 여러 번 했으면 나머지 동작도 수치만 분석해 비교한다(이미지·영상은 대표 동작만)
    extra = []
    for k, c in enumerate(centers[1:], 1):
        progress(f"{k + 1}번째 동작 분석 중", 0.9)
        try:
            seq_k, frames_k, world_k = prepare(k, c)
            seq_k = replace(seq_k, moments=moment_frames(moments, seq_k))
            extra.append((analyze_any_view(seq_k, skill, frames_k, precise, world=world_k), seq_k))
        except Exception:
            import traceback
            traceback.print_exc()
        frames_k = None
    seq, frames, world = prepare(0, centers[0])
    return _finish_report(seq, frames, saved["truncated"], out_dir, progress, precise, skill, world=world,
                          extra=extra, moments=moments)


def _extend_track(video_path, cand: dict, fps: float, size: tuple[int, int], skill: str, cache, who, progress) -> dict:
    """고른 선수의 기록이 동작 앞뒤에서 끊겨 있으면, 사람 상자 찾기 + 확대 자세 인식으로 앞뒤를 이어 붙인다.

    자세 인식기는 영상 모드에서 이미 따라가는 사람(보통 카메라 가까이 크게 보이는 사람)이 있으면
    멀리 있는 다른 사람을 늦게 찾는다. 그러면 토스하는 세터가 공을 받기 직전부터야 잡혀
    '준비' 장면이 빠진다. 이럴 때만 고해상도 추적으로 그 선수를 앞뒤로 더 따라간다."""
    from .pose import _center_scale
    from .wide import HiFrames, track_wide

    w, h = size
    pre, post = WINDOWS.get(skill, WINDOWS["spike"])
    try:
        center = action_centers(cand, fps, skill)[0]
    except Exception:
        return cand
    short_before = cand["s0"] > max(0, center - int(pre * fps)) + int(0.15 * fps)
    short_after = cand["s1"] < center + int(0.6 * post * fps)
    if not (short_before or short_after):
        return cand
    seed = min(cand["track"], key=lambda f: abs(f - center))
    c, _ = _center_scale(cand["track"][seed][0])
    stage = "선수를 앞뒤로 더 따라가는 중"
    progress(stage, 0.86)
    span = int((max(pre, post) + 0.5) * fps)

    def make():
        hi = HiFrames(video_path, (h, w), keep=lambda i: abs(i - seed) <= span)
        return track_wide(hi, fps, seed, (float(c[0]), float(c[1])), window=span / fps,
                          jumps=skill in ("spike", "block"),
                          on_progress=lambda r: progress(stage, 0.86 + 0.03 * r))
    try:
        more = cache.get(("extend",) + tuple(who) + (seed, skill in ("spike", "block")), make)
    except Exception:                          # 못 이으면 원래 기록 그대로
        import traceback
        traceback.print_exc()
        return cand
    track = dict(cand["track"])
    track.update(more["track"])                # 겹치는 구간은 확대 인식(더 정확)을 쓴다
    s0, s1 = min(track), max(track)
    if s0 >= cand["s0"] and s1 <= cand["s1"]:
        return cand
    return dict(cand, track=track, s0=s0, s1=s1)


def _touches_for(cand: dict, touches: list[dict], fps: float) -> list[int]:
    """직접 지정한 선수(따로 따라간 궤적)가 공을 친 순간들."""
    from .ball import toucher
    from .pose import _xywh

    boxes = {f: _xywh(p) for f, (p, _) in cand["track"].items()}
    out = []
    for t in touches or []:
        r = toucher(t, boxes, fps)
        if r and r[0] < 0.25:
            out.append(t["frame"])
    return sorted(out)


def _rep_summary(items: list) -> dict | None:
    """여러 번 한 동작의 수치 비교. items: [(분석 결과, 시퀀스, 대표 동작인지), ...]."""
    if len(items) < 2:
        return None
    pts = {"good": 1.0, "ok": 0.5, "improve": 0.0}
    reps = []
    names: dict[str, dict] = {}
    for a, seq, primary in items:
        ms = {}
        for m in a.metrics:
            if m.value is None or m.status not in pts:
                continue
            ms[m.key] = {"value": round(float(m.value), 2), "status": m.status}
            names.setdefault(m.key, {"key": m.key, "name": m.name, "unit": m.unit})
        key = a.phases.contact if a.phases.contact is not None else len(seq) // 2
        score = float(np.mean([pts[v["status"]] for v in ms.values()])) if ms else 0.0
        reps.append({"time_sec": round((seq.offset + key) / seq.fps, 2), "primary": primary,
                     "corrected": bool(getattr(seq, "moments", None)),
                     "score": round(score, 2), "ball_contact": a.ball_contact, "metrics": ms})
    reps.sort(key=lambda r: r["time_sec"])
    for i, r in enumerate(reps, 1):
        r["index"] = i
    rows = []
    for k, info in names.items():
        vals = [r["metrics"][k]["value"] for r in reps if k in r["metrics"]]
        if len(vals) >= 2:
            rows.append({**info, "avg": round(float(np.mean(vals)), 2), "min": round(min(vals), 2),
                         "max": round(max(vals), 2)})
    scores = [r["score"] for r in reps]
    best, worst = int(np.argmax(scores)), int(np.argmin(scores))
    return {"count": len(reps), "items": reps, "metrics": rows,
            "best": reps[best]["index"], "worst": reps[worst]["index"] if worst != best else None}


class _Cache:
    """오래 걸리는 계산 결과(선수 따라가기·3D 자세)를 결과 폴더에 저장해 두고, 다시 분석하거나 기술만 바꿀 때 재사용한다."""

    def __init__(self, out_dir: Path):
        self.path = out_dir / "cache.pkl"
        try:
            with self.path.open("rb") as f:     # 이 서버가 직접 저장한 파일
                self.data = pickle.load(f)
        except Exception:
            self.data = {}

    def get(self, key, make):
        if key not in self.data:
            self.put(key, make())
        return self.data[key]

    def put(self, key, value):
        self.data[key] = value
        try:
            with self.path.open("wb") as f:
                pickle.dump(self.data, f)
        except Exception:
            pass


def _refine(video_path, cache: _Cache, who, seq30, fps: float, step: int, w: int, h: int, precise: bool,
            skill: str, prefix: str, progress, center: int | None = None):
    """30fps로 찾은 동작 구간을 원본 fps·(고정밀이면) 무거운 모델로 다시 인식. (새 시퀀스, 프레임 목록) 또는 None.

    프레임 목록은 앞부분이 None으로 채워져 있어, 번호가 원본 영상의 프레임 번호와 같다."""
    fps_n = fps * step
    pad = int(0.5 * fps)
    a = max(0, seq30.offset - pad) * step
    b = (seq30.offset + len(seq30) - 1 + pad) * step + step - 1
    key = ("refine", who, precise)
    cand = next((c for a0, b0, c in cache.data.get(key, []) if a0 <= a and b <= b0), None)
    win = None
    if cand is None:
        det = np.flatnonzero(seq30.detected)
        if not len(det):
            return None
        stage = "고정밀로 동작 구간 인식 중" if precise else f"동작 구간을 원본 {fps_n:.0f}fps로 인식 중"
        progress(stage, 0.9)
        win = read_window(video_path, a, b)
        i = int(det[np.argmin(np.abs(det - len(seq30) // 2))])
        start = (seq30.offset + i) * step - a
        if not 0 <= start < len(win):
            return None
        core = [LM["l_shoulder"], LM["r_shoulder"], LM["l_hip"], LM["r_hip"]]
        xy = tuple(seq30.points[i][core].mean(0))
        try:
            c = track_from_point(win, fps_n, start, xy,
                                 model_path=ensure_model(variant="heavy") if precise else None,
                                 on_progress=lambda r: progress(stage, 0.9 + 0.05 * r))
        except ValueError:
            return None
        cand = dict(track={k + a: v for k, v in c["track"].items()}, s0=c["s0"] + a, s1=c["s1"] + a,
                    peak=c["peak"] + a, jump=c["jump"])
        cache.put(key, cache.data.get(key, []) + [(a, b, cand)])
    note = prefix
    if step > 1:
        note = f"{prefix} — 원본 {fps_n:.0f}fps" if prefix else f"원본 {fps_n:.0f}fps로 분석했습니다"
    seq = sequence_for(cand, fps_n, w, h, note, skill, center=center)
    # 원래(30fps)보다 놓친 장면이 많거나 구간이 짧아졌으면 원래 결과를 쓴다
    if (seq.detected.mean() < seq30.detected.mean() - 0.1
            or len(seq) / fps_n < 0.8 * len(seq30) / fps):
        return None
    if win is None or seq.offset < a or seq.offset + len(seq) - 1 > b:
        a = seq.offset
        win = read_window(video_path, a, seq.offset + len(seq) - 1)
    if len(win) < seq.offset + len(seq) - a:
        return None
    return seq, [None] * a + win


JUMP_AHEAD = 4.0       # 풀샷에서 누른 선수의 점프를 찾아 앞으로 더 따라가는 최대 시간(초)


def _wide_player(video_path, out_dir: Path, saved: dict, choice: int, point, skill: str, progress, cache=None,
                 moments: dict | None = None) -> dict:
    """풀샷 영상: 고른 후보(또는 누른 위치)의 선수를 고해상도로 따라가 분석한다(항상 고정밀 모델)."""
    from .wide import HiFrames, pick_guide, track_wide, world_for

    fps, (w, h) = saved["fps"], saved["size"]
    guide = None
    if point is None:
        if not 0 <= choice < len(saved["wide"]):
            raise ValueError("선택한 선수를 찾을 수 없습니다. 다시 올려 주세요.")
        c = saved["wide"][choice]
        point, guide = (c["frame"], c["x"], c["y"]), c.get("track")
    else:                                      # 직접 누른 선수: 누른 곳을 품은 사람 경로가 있으면 그걸 길잡이로
        guide = pick_guide([c.get("track") for c in saved["wide"] if c.get("track")], int(point[0]),
                           (point[1] * w, point[2] * h))
    stage = "풀샷 영상: 고해상도로 선수 따라가는 중"
    progress(stage, 0.86)
    f, x, y = point
    span = int(3.2 * fps)                      # 따라가는 범위(앞뒤 3초)만 고해상도로 들고 있는다
    # 점프하는 기술은 누른 뒤 3초 안에 점프가 없으면 더 따라간다(도움닫기 시작에서 누른 경우)
    ahead = JUMP_AHEAD if skill in ("spike", "block") else 0.0
    hi = HiFrames(video_path, (h, w), keep=lambda i: -span <= i - int(f) <= span + int(ahead * fps))
    who = ("wide5", int(f), round(float(x), 4), round(float(y), 4), ahead)
    make = lambda: track_wide(hi, fps, int(f), (x * w, y * h), precise=True, guide=guide, ahead=ahead,
                              jumps=ahead > 0,
                              on_progress=lambda r: progress(stage, 0.86 + 0.08 * r))
    cand = cache.get(who, make) if cache is not None else make()
    seq = sequence_for(cand, fps, w, h, "풀샷 영상에서 고른 선수를 확대해 분석했습니다", skill=skill)
    return _finish_report(seq, None, saved["truncated"], out_dir, progress, True, skill,
                          world=world_for(cand, seq), hi=hi, moments=moments)


def _hi_clip(hi, seq):
    """풀샷용: 분석 구간 동안 선수 주변만 고해상도에서 잘라 낸 장면들과, 그 좌표계로 옮긴 자세."""
    from dataclasses import replace

    P = seq.points * hi.scale
    # 가장 높이 뜬 순간(머리·손·공)이 잘리지 않게 거의 끝까지 담는다(점프는 전체 장면의 일부라 2%로 자르면 잘림)
    lo, top = np.nanpercentile(P, 0.5, axis=(0, 1)), np.nanpercentile(P, 99.5, axis=(0, 1))
    body = float(np.median(P[:, :, 1].max(1) - P[:, :, 1].min(1)))
    pad = 0.6 * body
    x0, y0 = int(max(0, lo[0] - pad)), int(max(0, lo[1] - pad))
    x1, y1 = int(min(hi.w, top[0] + pad)), int(min(hi.h, top[1] + pad))
    clip = [hi.get(seq.offset + i)[y0:y1, x0:x1] for i in range(len(seq))]
    return clip, replace(seq, points=P - (x0, y0), width=x1 - x0, height=y1 - y0)


def _candidate(saved: dict, choice: int, chosen_by_user: bool):
    fps, (w, h) = saved["fps"], saved["size"]
    cands = rank_candidates(saved["detections"], fps, w, h, saved.get("touches"), saved.get("numbers"),
                            saved.get("target"))
    if not 0 <= choice < len(cands):
        raise ValueError("선택한 선수를 찾을 수 없습니다. 다시 올려 주세요.")
    if chosen_by_user:
        prefix = "선택한 선수를 분석했습니다"
    elif len(cands) > 1:
        prefix = f"{len(cands)}명 중 동작이 가장 뚜렷한 선수를 자동으로 골라 분석했습니다"
    else:
        prefix = ""
    return cands[choice], prefix


def _truncated_note(skill: str) -> str:
    return f"영상이 길어 앞 15초만 분석했습니다. {skill_name(skill)} 한 번이 담긴 짧은 영상을 올려 주세요."


POSE_FILE = "pose.npz"


def save_pose(out_dir: Path, seq, world=None, truncated: bool = False) -> None:
    """분석한 뼈대 좌표(와 3D)를 결과와 함께 보관한다. 원본 영상이 지워진 뒤에도 사용자가 장면을 고치면
    이것으로 수치를 다시 계산한다(recompute_report). 실패해도 분석 결과에는 영향 없음."""
    try:
        meta = {"fps": seq.fps, "width": seq.width, "height": seq.height, "offset": seq.offset, "note": seq.note,
                "ball_contacts": [int(b) for b in seq.ball_contacts], "truncated": bool(truncated)}
        arrays = {"points": seq.points.astype(np.float32), "visibility": seq.visibility.astype(np.float32),
                  "detected": seq.detected.astype(bool)}
        if seq.raw is not None:
            arrays["raw"] = seq.raw.astype(np.float32)
        if seq.hidden is not None:
            arrays["hidden"] = seq.hidden.astype(bool)
        if world is not None:
            arrays["world"] = np.asarray(world, dtype=np.float32)
        np.savez_compressed(Path(out_dir) / POSE_FILE, meta=np.array(json.dumps(meta)), **arrays)
    except Exception:
        import traceback
        traceback.print_exc()


def load_pose(path: Path):
    """save_pose로 저장한 (자세 시퀀스, 3D 좌표 또는 None, 메타)."""
    from .pose import PoseSequence

    with np.load(path, allow_pickle=False) as z:
        meta = json.loads(str(z["meta"]))
        get = lambda k: z[k].astype(float) if k in z.files else None
        seq = PoseSequence(points=z["points"].astype(float), visibility=z["visibility"].astype(float),
                           detected=z["detected"].astype(bool), fps=meta["fps"], width=meta["width"],
                           height=meta["height"], offset=meta["offset"], note=meta.get("note", ""),
                           ball_contacts=tuple(meta.get("ball_contacts", ())), raw=get("raw"),
                           hidden=z["hidden"].astype(bool) if "hidden" in z.files else None)
        return seq, get("world"), meta


KEEP_FIELDS = ("precise", "wide", "limbs", "reps", "guess", "filming", "motion", "clip_start")


def recompute_report(out_dir: Path, moments) -> dict | None:
    """원본 영상 없이, 보관한 뼈대 좌표로 사용자가 고친 장면 기준 수치를 다시 계산해 report.json을 고쳐 쓴다.

    사진은 새로 만들 수 없어 장면(프레임)이 그대로인 것만 남긴다. 슬로우 영상은 그대로 쓴다(장면 표시만 바뀜).
    뼈대 좌표가 없으면(이 기능 전의 결과) None."""
    out_dir = Path(out_dir)
    if not (out_dir / POSE_FILE).exists():
        return None
    old = json.loads((out_dir / "report.json").read_text("utf-8"))
    seq, world, meta = load_pose(out_dir / POSE_FILE)
    fixed = moment_frames(moments, seq)
    seq = replace(seq, moments=fixed)
    analysis = analyze_any_view(seq, old.get("skill") or DEFAULT, None, bool(old.get("precise")), world=world)
    if meta.get("truncated"):
        analysis.warnings.insert(0, _truncated_note(analysis.skill))
    was = {k: (v or {}).get("frame") for k, v in (old.get("phases") or {}).items()}
    was.update({m["key"]: m.get("frame") for m in old.get("metrics") or []})
    now = {k: v for k, v in analysis.phases.to_dict().items()}
    now.update({m.key: m.frame for m in analysis.metrics})
    images = {k: f for k, f in (old.get("images") or {}).items() if k in now and now[k] == was.get(k)}
    phase_keys = [k for k, _ in analysis.phase_order]
    if "summary" in (old.get("images") or {}) and all(now.get(k) == was.get(k) for k in phase_keys):
        images["summary"] = old["images"]["summary"]
    report = build_report(analysis, seq, images)
    report.update({k: old[k] for k in KEEP_FIELDS if k in old})
    report["skill_name"] = skill_name(analysis.skill, analysis.kind)
    report["corrected"] = sorted(fixed)
    report["pick"] = _pick_point(seq, analysis)
    report["images_stale"] = sorted(k for k in (old.get("images") or {}) if k not in images)
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def _pick_point(seq, analysis) -> dict | None:
    """분석한 선수의 몸 가운데(타점, 없으면 구간 가운데): {"t": 영상 시각, "x", "y": 화면 비율}.

    정답 데이터를 샘플 점검에 쓸 때 같은 선수를 다시 고르는 데 쓴다."""
    try:
        from .pose import LM

        i = analysis.phases.contact if analysis.phases.contact is not None else len(seq) // 2
        c = seq.points[i, [LM["l_shoulder"], LM["r_shoulder"], LM["l_hip"], LM["r_hip"]]].mean(0)
        return {"t": round((i + seq.offset) / seq.fps, 3), "x": round(float(c[0]) / seq.width, 4),
                "y": round(float(c[1]) / seq.height, 4)}
    except (IndexError, TypeError, ValueError, ZeroDivisionError):
        return None


def moment_sets(moments) -> list[dict]:
    """고친 장면: 예전 형식(한 동작 {단계: 초})과 동작마다 하나씩 든 목록을 모두 목록으로."""
    if not moments:
        return []
    return [m for m in (moments if isinstance(moments, list) else [moments]) if isinstance(m, dict) and m]


def moment_frames(moments, seq) -> dict[str, int]:
    """사용자가 고친 장면 {단계: 영상 시각(초)}(또는 그 목록) → 이 시퀀스의 프레임 번호. 분석 구간 밖의 장면은 버린다."""
    out = {}
    for one in moment_sets(moments):
        for k, t in one.items():
            if t is None:
                continue
            i = round(float(t) * seq.fps) - seq.offset
            if 0 <= i < len(seq):
                out[k] = i
    return out


def _fix_limbs(seq, frames, hi, progress):
    """겹친 다른 선수에게서 온 팔다리를 바로잡는다(limbs.py). 실패하면 원래 자세 그대로."""
    try:
        from .limbs import fix_limbs

        def frame_at(i):
            f = seq.offset + i
            if hi is not None:
                return hi.get(f), hi.scale
            if frames is None or f >= len(frames) or frames[f] is None:
                return None
            return frames[f], frames[f].shape[1] / seq.width
        return fix_limbs(seq, frame_at, on_progress=lambda r: progress("겹친 선수 팔다리 확인 중", 0.945 + 0.005 * r))
    except Exception:
        import traceback
        traceback.print_exc()
        return seq, None


def _finish_report(seq, frames, truncated: bool, out_dir: Path, progress, precise: bool = False,
                   skill: str = DEFAULT, world=None, hi=None, extra=None, moments: dict | None = None) -> dict:
    seq, limb_info = _fix_limbs(seq, frames, hi, progress)
    fixed = moment_frames(moments, seq)
    if fixed:
        seq = replace(seq, moments=fixed)
    progress("동작 분석 중", 0.95)
    got = {}

    def world_once():          # 3D를 실제로 구했으면(옆이 아닌 영상) 뼈대 좌표와 함께 보관한다
        if "w" not in got:
            got["w"] = world() if callable(world) else world
        return got["w"]
    analysis = analyze_any_view(seq, skill, frames, precise,
                                lambda r: progress("3D 자세 계산 중", 0.95 + 0.01 * r),
                                world=world_once if world is not None else None)
    if truncated:
        analysis.warnings.insert(0, _truncated_note(analysis.skill))
    save_pose(out_dir, seq, got.get("w"), truncated)
    progress("결과 이미지 만드는 중", 0.96)
    clip, dseq = (frames[seq.offset:seq.offset + len(seq)] if frames is not None else None), seq
    if hi is not None:         # 풀샷: 선수 주변을 고해상도에서 잘라 선명하게 그린다
        clip, dseq = _hi_clip(hi, seq)
    images = save_keyframes(clip, dseq, analysis, out_dir)
    report = build_report(analysis, seq, images)
    report["precise"] = precise
    report["wide"] = hi is not None
    report["skill_name"] = skill_name(analysis.skill, analysis.kind)
    report["limbs"] = limb_info
    report["corrected"] = sorted(fixed)        # 사용자가 직접 고친 장면(결과 화면에 표시)
    report["pick"] = _pick_point(seq, analysis)
    if limb_info and limb_info.get("mirrored") and report.get("hitting_arm") in ("left", "right"):
        # 뒤에서 찍어 MediaPipe가 왼쪽·오른쪽 이름을 통째로 바꿔 붙였다(RTMO 기준): 보여 주는 이름만 바로잡는다
        report["hitting_arm"] = "left" if report["hitting_arm"] == "right" else "right"
    report["reps"] = _rep_summary([(analysis, seq, True)] + [(a, s, False) for a, s in extra or []])
    try:                       # 고른 기술과 동작이 달라 보이면 결과 화면에서 안내
        from .skill_guess import guess_sequence

        report["guess"] = guess_sequence(seq)
    except Exception:
        report["guess"] = None
    try:                       # 다음 촬영 때 고칠 점
        from .filming import check_filming

        report["filming"] = check_filming(seq, report.get("view"), wide=hi is not None)
    except Exception:
        report["filming"] = []
    progress("슬로우 영상 만드는 중", 0.98)
    try:
        report["motion"] = save_motion_video(clip, dseq, analysis, out_dir)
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
