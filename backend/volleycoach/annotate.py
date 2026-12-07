"""핵심 장면 이미지에 뼈대·각도·평가를 그려 넣는다."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .pose import LM, SKELETON, PoseSequence
from .spike import SpikeAnalysis

COLORS = {"good": (80, 175, 76), "ok": (0, 170, 255), "improve": (60, 60, 230), "unknown": (160, 160, 160)}
PHASE_EN = {"load": "LOAD", "takeoff": "TAKEOFF", "contact": "CONTACT", "landing": "LANDING",
            "toss": "TOSS", "follow": "FOLLOW", "ready": "READY"}


def phase_labels(analysis: SpikeAnalysis) -> dict[str, str]:
    """이미지에 쓸 단계 이름(영문, 한글 글꼴이 없어도 보이게). 기술마다 단계가 다르다."""
    return {k: f"{n} {PHASE_EN.get(k, k.upper())}" for n, (k, _) in enumerate(analysis.phase_order, 1)}

# 지표별로 이미지에 표시할 관절(각도 꼭짓점)과 짧은 영문 라벨
METRIC_DRAW = {
    "knee_load": ("knee", "Knee"),
    "elbow_contact": ("elbow", "Elbow"),
    "arm_reach": ("shoulder", "Arm"),
    "landing_knee": ("knee", "Knee"),
    "elbow_cocking": ("elbow", "Elbow lift"),
    "serve_elbow_contact": ("elbow", "Elbow"),
    "serve_arm_reach": ("shoulder", "Arm"),
    "serve_elbow_cocking": ("elbow", "Elbow lift"),
    "serve_landing_knee": ("knee", "Knee"),
    "receive_ready_knee": ("knee", "Knee"),
    "receive_contact_knee": ("knee", "Knee"),
    "receive_platform": ("elbow", "Elbow"),
    "block_knee": ("knee", "Knee"),
    "block_arms": ("elbow", "Elbow"),
    "block_landing": ("knee", "Knee"),
    "set_elbow": ("elbow", "Elbow"),
    "set_extension": ("elbow", "Elbow"),
}


def highlight_bones(analysis: SpikeAnalysis) -> set[tuple[str, str]]:
    """노란색으로 강조할 뼈: 때리는 팔. 리시브는 두 팔(플랫폼)."""
    sides = ["l", "r"] if analysis.skill in ("receive", "block", "toss") else [analysis.hitting_arm[0]]
    return {b for q in sides for b in ((f"{q}_shoulder", f"{q}_elbow"), (f"{q}_elbow", f"{q}_wrist"))}


def _pt(seq: PoseSequence, name: str, i: int) -> tuple[int, int]:
    x, y = seq.points[i, LM[name]]
    return int(x), int(y)


def _label(img, text, org, color, scale=0.6):
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, 2, cv2.LINE_AA)


def _zoom_box(seq: PoseSequence, i: int, w: int, h: int) -> tuple[int, int, int, int]:
    """선수가 작게 찍혔으면 선수 주변(4:3)을 잘라 크게 보여 준다. 충분히 크면 전체 화면."""
    pts = seq.points[i]
    lo, hi = np.percentile(pts, 3, axis=0), np.percentile(pts, 97, axis=0)
    body = max(hi[1] - lo[1], (hi[0] - lo[0]) * 0.75, 20.0)
    ch = max(body * 1.9, 0.38 * h)
    if ch >= 0.8 * h:
        return 0, 0, w, h
    cw = min(ch * 4 / 3, w)
    cx, cy = (lo + hi) / 2
    x0 = int(np.clip(cx - cw / 2, 0, w - cw))
    y0 = int(np.clip(cy - ch / 2, 0, h - ch))
    return x0, y0, int(x0 + cw), int(y0 + ch)


def shown(seq: PoseSequence, i: int, name: str) -> bool:
    """i번째 장면에서 이 관절을 그려도 되나(겹친 선수에게서 온 것으로 보여 숨긴 관절이 아니면)."""
    return seq.hidden is None or not seq.hidden[i, LM[name]]


def draw_frame(frame: np.ndarray, seq: PoseSequence, i: int, analysis: SpikeAnalysis, title: str) -> np.ndarray:
    fh, fw = frame.shape[:2]
    x0, y0, x1, y1 = _zoom_box(seq, i, fw, fh)
    scale = max(1.0, 600 / (y1 - y0))
    img = cv2.resize(frame[y0:y1, x0:x1], (int((x1 - x0) * scale), int((y1 - y0) * scale)), interpolation=cv2.INTER_CUBIC)

    def P(name: str) -> tuple[int, int]:
        x, y = seq.points[i, LM[name]]
        return int((x - x0) * scale), int((y - y0) * scale)

    p = analysis.hitting_arm[0]
    hit_bones = highlight_bones(analysis)
    for a, b in SKELETON:
        if not (shown(seq, i, a) and shown(seq, i, b)):
            continue
        hit = (a, b) in hit_bones
        cv2.line(img, P(a), P(b), (0, 220, 255) if hit else (255, 255, 255), 5 if hit else 3, cv2.LINE_AA)
    for name in LM:
        if name != "nose" and shown(seq, i, name):
            cv2.circle(img, P(name), 4, (40, 40, 40), -1, cv2.LINE_AA)

    # 이 프레임에 해당하는 지표 표시
    y = 60
    k = 0
    for m in analysis.metrics:
        if m.frame != i or m.value is None:
            continue
        color = COLORS[m.status]
        joint, short = METRIC_DRAW.get(m.key, ("", ""))
        jname = f"{p}_{joint}" if joint in ("elbow", "shoulder") else f"{p}_knee"
        if m.key in METRIC_DRAW and shown(seq, i, jname):
            cx, cy = P(jname)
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
    labels = phase_labels(analysis)
    for phase, label in labels.items():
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
        if m.frame is not None and m.frame not in [getattr(analysis.phases, p) for p in labels]:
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


def _box(pts: np.ndarray, w: int, h: int, pad: float = 0.18) -> tuple[int, int, int, int]:
    lo, hi = pts.min(0), pts.max(0)
    size = max(hi[1] - lo[1], hi[0] - lo[0], 40)
    x0, y0 = lo - size * pad
    x1, y1 = hi + size * pad
    return int(max(0, x0)), int(max(0, y0)), int(min(w, x1)), int(min(h, y1))


def save_candidate_images(frames: list[np.ndarray], cands: list[dict], fps: float, out_dir: Path) -> list[dict]:
    """선수 고르기 화면용 이미지: 후보별 확대 사진(cand_1.jpg …)과 번호가 붙은 전체 장면(people.jpg)."""
    h, w = frames[0].shape[:2]
    info = []
    if not cands:
        return info
    for n, c in enumerate(cands, 1):
        t = c["track"]
        f = min(t, key=lambda k: abs(k - c["peak"]))          # 점프 최고점에 가장 가까운 인식 프레임
        x0, y0, x1, y1 = _box(t[f][0], w, h)
        crop = frames[f][y0:y1, x0:x1]
        scale = 280 / max(crop.shape[0], 1)
        crop = cv2.resize(crop, (max(1, int(crop.shape[1] * scale)), 280), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(out_dir / f"cand_{n}.jpg"), crop, [cv2.IMWRITE_JPEG_QUALITY, 85])
        touched = c.get("touch") is not None
        info.append({"n": n, "image": f"cand_{n}.jpg",
                     "time_sec": round((c["peak"] if not touched or c["jump"] > 0.15 else c["touch"]) / fps, 2),
                     "recommended": n == 1, "jump": round(float(c["jump"]), 2), "touch": touched,
                     "number": c.get("number")})

    # 후보가 가장 많이 함께 보이는 프레임에 번호 상자를 그린다
    best = max(range(len(frames)), key=lambda i: (sum(i in c["track"] for c in cands), -abs(i - cands[0]["peak"])))
    img = frames[best].copy()
    for n, c in reversed(list(enumerate(cands, 1))):
        if best not in c["track"]:
            continue
        x0, y0, x1, y1 = _box(c["track"][best][0], w, h, pad=0.08)
        color = (73, 191, 252) if n == 1 else (255, 255, 255)
        cv2.rectangle(img, (x0, y0), (x1, y1), (0, 0, 0), 5)
        cv2.rectangle(img, (x0, y0), (x1, y1), color, 2)
        cv2.circle(img, (x0 + 14, max(16, y0 - 2)), 15, color, -1)
        cv2.putText(img, str(n), (x0 + 7, max(16, y0 - 2) + 7), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 0), 2, cv2.LINE_AA)
    cv2.imwrite(str(out_dir / "people.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return info


def save_scene_images(frames: list[np.ndarray], fps: float, out_dir: Path, count: int = 10,
                      touches: list[dict] | None = None) -> list[dict]:
    """'직접 지정하기'용 장면 사진(scene_1.jpg …). 공을 친 순간(touches)이 있으면 그 장면을 먼저(공에 빨간 원),
    나머지는 영상 전체에서 고르게 count장."""
    h, w = frames[0].shape[:2]
    scale = min(1.0, 720 / max(h, w))
    picks = [(t["frame"], t) for t in sorted(touches or [], key=lambda t: t["frame"])[:8]]
    even = np.linspace(0, len(frames) - 1, min(count, len(frames))).astype(int).tolist()
    picks += [(i, None) for i in even if all(abs(i - f) > 0.3 * fps for f, _ in picks)]
    picks.sort(key=lambda p: p[0])
    scenes = []
    for n, (i, t) in enumerate(picks, 1):
        img = frames[i].copy() if t else frames[i]
        if t:
            r = max(10, int(0.012 * max(h, w)))
            cv2.circle(img, (int(t["x"]), int(t["y"])), r, (0, 0, 0), 4)
            cv2.circle(img, (int(t["x"]), int(t["y"])), r, (40, 40, 255), 2)
        if scale < 1:
            img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(out_dir / f"scene_{n}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 78])
        scenes.append({"image": f"scene_{n}.jpg", "frame": int(i), "time_sec": round(i / fps, 1), "touch": t is not None})
    return scenes


def save_motion_video(clip: list[np.ndarray], seq: PoseSequence, analysis: SpikeAnalysis, out_dir: Path,
                      name: str = "motion.mp4") -> dict | None:
    """분석 구간(도움닫기~착지)을 선수 중심으로 확대하고 뼈대를 그린 영상(H.264 mp4).

    느리게 보기·코멘트는 브라우저가 재생 속도와 자막으로 처리한다(한글 글꼴 문제 없음).
    """
    try:
        import imageio_ffmpeg
    except ImportError:
        return None
    n = min(len(clip), len(seq))
    if n < 2:
        return None
    fh, fw = clip[0].shape[:2]
    pts = seq.points[:n]
    lo = np.percentile(pts, 3, axis=1).min(0)
    hi = np.percentile(pts, 97, axis=1).max(0)
    body = max(hi[1] - lo[1], 20.0)
    ch = max(body * 1.35, 0.45 * fh)
    if ch >= 0.85 * fh:
        x0, y0, x1, y1 = 0, 0, fw, fh
    else:
        cw = min(max(ch * 16 / 9, (hi[0] - lo[0]) * 1.2), fw)
        cx, cy = (lo + hi) / 2
        x0 = int(np.clip(cx - cw / 2, 0, fw - cw))
        y0 = int(np.clip(cy - ch / 2, 0, fh - ch))
        x1, y1 = int(x0 + cw), int(y0 + ch)
    scale = 540 / (y1 - y0)
    W, H = int((x1 - x0) * scale) // 2 * 2, 540
    hit = highlight_bones(analysis)
    path = out_dir / name
    writer = imageio_ffmpeg.write_frames(
        str(path), (W, H), fps=seq.fps, codec="libx264", pix_fmt_out="yuv420p", macro_block_size=2,
        output_params=["-crf", "24", "-preset", "veryfast", "-movflags", "+faststart"])
    writer.send(None)
    try:
        for i in range(n):
            img = cv2.resize(clip[i][y0:y1, x0:x1], (W, H), interpolation=cv2.INTER_CUBIC)

            def P(k):
                x, y = seq.points[i, LM[k]]
                return int((x - x0) * scale), int((y - y0) * scale)

            for a, b in SKELETON:
                if not (shown(seq, i, a) and shown(seq, i, b)):
                    continue        # 겹친 다른 선수 것으로 보이는 관절은 그리지 않는다
                h_ = (a, b) in hit
                cv2.line(img, P(a), P(b), (0, 220, 255) if h_ else (255, 255, 255), 4 if h_ else 2, cv2.LINE_AA)
            for k in LM:
                if k != "nose" and shown(seq, i, k):
                    cv2.circle(img, P(k), 3, (40, 40, 40), -1, cv2.LINE_AA)
            writer.send(np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
    finally:
        writer.close()
    return {"file": name, "fps": round(float(seq.fps), 3), "frames": n, "duration": round(n / seq.fps, 2)}
