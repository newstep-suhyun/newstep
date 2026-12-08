"""영상에서 프레임별 관절 좌표를 추출한다 (MediaPipe Pose Landmarker)."""

from __future__ import annotations

import os
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_{v}/float16/latest/pose_landmarker_{v}.task"
)
DEFAULT_MODEL_DIR = Path(
    os.environ.get("VOLLEYCOACH_MODEL_DIR", Path(__file__).resolve().parent.parent / "models")
)

# MediaPipe Pose 33개 관절 중 사용하는 것들의 인덱스
LM = {
    "nose": 0,
    "l_shoulder": 11, "r_shoulder": 12,
    "l_elbow": 13, "r_elbow": 14,
    "l_wrist": 15, "r_wrist": 16,
    "l_hip": 23, "r_hip": 24,
    "l_knee": 25, "r_knee": 26,
    "l_ankle": 27, "r_ankle": 28,
}

# 그림 그릴 때 연결할 뼈대
SKELETON = [
    ("l_shoulder", "r_shoulder"), ("l_hip", "r_hip"),
    ("l_shoulder", "l_hip"), ("r_shoulder", "r_hip"),
    ("l_shoulder", "l_elbow"), ("l_elbow", "l_wrist"),
    ("r_shoulder", "r_elbow"), ("r_elbow", "r_wrist"),
    ("l_hip", "l_knee"), ("l_knee", "l_ankle"),
    ("r_hip", "r_knee"), ("r_knee", "r_ankle"),
]


# MediaPipe 33점의 좌우 짝을 맞바꾸는 순서(코 0은 그대로)
MP_FLIP = np.array([0, 4, 5, 6, 1, 2, 3, 8, 7, 10, 9, 12, 11, 14, 13, 16, 15, 18, 17, 20, 19, 22, 21,
                    24, 23, 26, 25, 28, 27, 30, 29, 32, 31])


@dataclass
class PoseSequence:
    """프레임별 관절 좌표.

    points: (프레임 수, 33, 2) 픽셀 좌표. 인식 실패 구간은 보간으로 채움.
    visibility: (프레임 수, 33) 0~1.
    detected: (프레임 수,) 해당 프레임에서 사람이 인식됐는지.
    """

    points: np.ndarray
    visibility: np.ndarray
    detected: np.ndarray
    fps: float
    width: int
    height: int
    offset: int = 0      # 원본 영상에서 이 구간이 시작하는 프레임
    note: str = ""       # 선수 선택 관련 설명
    ball_contacts: tuple = ()   # 공 추적으로 찾은, 공이 손에 맞은 프레임들(이 구간 기준)
    raw: np.ndarray | None = field(default=None, repr=False, compare=False)     # 부드럽게 하기 전 좌표
    hidden: np.ndarray | None = field(default=None, repr=False, compare=False)  # (프레임, 33) 그리지 않을 관절
    moments: dict = field(default_factory=dict, repr=False, compare=False)       # 사용자가 고친 장면 {단계: 프레임}

    def __len__(self) -> int:
        return len(self.points)

    def joint(self, name: str) -> np.ndarray:
        """(프레임 수, 2) 픽셀 좌표."""
        return self.points[:, LM[name]]

    @property
    def detection_rate(self) -> float:
        return float(self.detected.mean()) if len(self.detected) else 0.0


def ensure_model(model_dir: Path = DEFAULT_MODEL_DIR, variant: str = "full") -> Path:
    """자세 인식 모델 파일. variant: full(일반) 또는 heavy(고정밀: 더 정확하지만 느림)."""
    assert variant in ("full", "heavy")
    path = Path(model_dir) / f"pose_landmarker_{variant}.task"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(MODEL_URL.format(v=variant), tmp)
        tmp.rename(path)
    return path


MAX_SECONDS = 15.0     # 이보다 긴 영상은 앞부분만 분석 (메모리 보호)
TARGET_FPS = 30.0      # 60fps 영상 등은 30fps 정도로 솎아서 분석


def read_frames(video_path: str | Path, max_side: int = 960, max_seconds: float = MAX_SECONDS, jpeg: bool = False,
                keep=None):
    """영상 프레임을 (BGR 이미지 리스트, fps, 잘림 여부)로 읽는다. 큰 영상은 축소, 고프레임은 솎음.

    jpeg=True면 메모리를 아끼려고 프레임을 JPEG 바이트로 압축해 돌려준다(풀샷 고해상도용).
    keep(i)가 False인 프레임은 None으로 둔다(번호는 그대로, 필요한 구간만 메모리에 올릴 때).
    """
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError("영상을 열 수 없습니다. mp4/mov 형식인지 확인해 주세요.")
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    if not (5 <= src_fps <= 240) or Path(video_path).suffix.lower() == ".webm":
        # 브라우저에서 잘라 만든 영상(webm 등)은 fps 정보가 없거나 틀리다 → 프레임 시각으로 30fps에 맞춰 뽑는다
        cap.release()
        return _read_by_time(video_path, max_side, max_seconds, jpeg, keep)
    step = max(1, round(src_fps / TARGET_FPS))
    fps = src_fps / step
    max_frames = int(max_seconds * fps)
    frames = []
    i = 0
    truncated = False
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        i += 1
        if (i - 1) % step:
            continue
        if len(frames) >= max_frames:
            truncated = True
            break
        frames.append(_pack(_fit(frame, max_side), jpeg) if keep is None or keep(len(frames)) else None)
    cap.release()
    if not frames:
        raise ValueError("영상에서 프레임을 읽지 못했습니다. 다른 영상으로 시도해 주세요.")
    return frames, float(fps), truncated


def snap_contact(seq: PoseSequence, guess: int, tol: float = 0.25, lo: int = 0, hi: int | None = None) -> int:
    """자세로 추정한 타점(guess) 근처(tol초 안)에 공 추적으로 찾은 '공이 손에 맞은 순간'이 있으면 그 프레임으로 바꾼다."""
    hi = len(seq) - 1 if hi is None else hi
    near = [c for c in seq.ball_contacts if lo <= c <= hi and abs(c - guess) <= tol * seq.fps]
    return int(min(near, key=lambda c: abs(c - guess))) if near else guess


def native_step(video_path: str | Path) -> tuple[float, int] | None:
    """(원본 fps, read_frames가 솎는 간격). fps 정보가 없는 영상(webm 등)은 None."""
    if Path(video_path).suffix.lower() == ".webm":
        return None
    cap = cv2.VideoCapture(str(video_path))
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    cap.release()
    if not (5 <= src_fps <= 240):
        return None
    return float(src_fps), max(1, round(src_fps / TARGET_FPS))


def read_window(video_path: str | Path, first: int, last: int, max_side: int = 960) -> list[np.ndarray]:
    """원본 프레임 번호 first~last(포함)를 솎지 않고 읽는다. 동작 구간만 원본 fps(60fps 등)로 분석할 때 쓴다.

    탐색(seek)은 코덱에 따라 어긋날 수 있어 앞부분은 디코딩만 하고(grab) 넘긴다."""
    cap = cv2.VideoCapture(str(video_path))
    out = []
    i = 0
    while i <= last:
        if i < first:
            if not cap.grab():
                break
        else:
            ok, frame = cap.read()
            if not ok:
                break
            out.append(_fit(frame, max_side))
        i += 1
    cap.release()
    return out


def _fit(frame: np.ndarray, max_side: int) -> np.ndarray:
    h, w = frame.shape[:2]
    scale = max_side / max(h, w)
    if scale < 1:
        frame = cv2.resize(frame, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    return frame


def _pack(frame: np.ndarray, jpeg: bool):
    return cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes() if jpeg else frame


def _read_by_time(video_path, max_side: int, max_seconds: float, jpeg: bool = False, keep=None):
    """프레임마다 재생 시각을 보고 TARGET_FPS 간격으로 고른다(가변 프레임·fps 정보 없는 영상용)."""
    cap = cv2.VideoCapture(str(video_path))
    frames, times = [], []
    first = None
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
        first = t if first is None else first
        times.append(t - first)
        k = int(round(times[-1] * TARGET_FPS))      # 시각으로 고르는 영상: 30fps 기준 번호로 판단
        frames.append(_pack(_fit(frame, max_side), jpeg) if keep is None or keep(k) else None)
        if times[-1] > max_seconds + 1:
            break
    cap.release()
    if not frames:
        raise ValueError("영상에서 프레임을 읽지 못했습니다. 다른 영상으로 시도해 주세요.")
    times = np.array(times)
    if len(frames) < 2 or not np.all(np.diff(times) >= 0) or times[-1] <= 0:
        return frames[:int(max_seconds * TARGET_FPS)], TARGET_FPS, len(frames) > max_seconds * TARGET_FPS
    span = times[-1]
    if span / len(frames) > 1 / 20:          # 원래 프레임이 듬성하면(20fps 미만) 그 간격 그대로
        fps = len(frames) / span
        n = min(len(frames), int(max_seconds * fps))
        return frames[:n], float(fps), n < len(frames)
    grid = np.arange(0, min(span, max_seconds), 1 / TARGET_FPS)
    idx = np.clip(np.searchsorted(times, grid), 0, len(frames) - 1)
    return [frames[i] for i in idx], TARGET_FPS, span > max_seconds + 0.5


def cut_clip(src: str | Path, dst: str | Path, start_sec: float, seconds: float = MAX_SECONDS,
             max_side: int = 1920) -> Path:
    """긴 영상에서 start_sec부터 seconds초만 잘라 mp4로 저장한다(경기 영상의 한 장면 분석용)."""
    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        raise ValueError("영상을 열 수 없습니다. mp4/mov 형식인지 확인해 주세요.")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    if not (5 <= fps <= 240):
        fps = 30.0
    total = cap.get(cv2.CAP_PROP_FRAME_COUNT) / fps if cap.get(cv2.CAP_PROP_FRAME_COUNT) > 0 else None
    if total is not None and start_sec >= total:
        cap.release()
        raise ValueError(f"고른 시작 시각({start_sec:.0f}초)이 영상 길이({total:.0f}초)보다 뒤입니다.")
    cap.set(cv2.CAP_PROP_POS_MSEC, start_sec * 1000)
    out, n = None, 0
    while n < seconds * fps:
        ok, frame = cap.read()
        if not ok:
            break
        if cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0 < start_sec - 0.05:   # 키프레임 탐색이 앞에서 멈춘 경우
            continue
        frame = _fit(frame, max_side)
        if out is None:
            h, w = frame.shape[:2]
            out = cv2.VideoWriter(str(dst), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
        out.write(frame)
        n += 1
    cap.release()
    if out is None:
        raise ValueError("고른 구간에서 영상을 읽지 못했습니다. 다른 시작 시각을 골라 주세요.")
    out.release()
    return Path(dst)


def _interpolate_missing(arr: np.ndarray, detected: np.ndarray) -> np.ndarray:
    """인식 실패 프레임을 앞뒤 값으로 선형 보간."""
    out = arr.copy()
    idx = np.arange(len(arr))
    good = np.where(detected)[0]
    if len(good) == 0:
        return out
    flat = out.reshape(len(arr), -1)
    for c in range(flat.shape[1]):
        flat[:, c] = np.interp(idx, good, flat[good, c])
    return flat.reshape(arr.shape)


def smooth(arr: np.ndarray, window: int = 5) -> np.ndarray:
    """시간축 이동평균(가장자리는 반사 패딩)."""
    if window <= 1 or len(arr) < window:
        return arr
    pad = window // 2
    padded = np.concatenate([arr[pad:0:-1], arr, arr[-2:-pad - 2:-1]], axis=0)
    kernel = np.ones(window) / window
    flat = padded.reshape(len(padded), -1)
    res = np.stack([np.convolve(flat[:, c], kernel, mode="valid") for c in range(flat.shape[1])], axis=1)
    return res.reshape(arr.shape)


def detect_people(frames: list[np.ndarray], fps: float, model_path: Path | None = None, max_people: int = 6,
                  on_progress=None):
    """프레임마다 인식된 사람들의 (좌표 33x2, visibility 33) 목록."""
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    model_path = model_path or ensure_model()
    options = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.VIDEO,
        num_poses=max_people,
        min_pose_detection_confidence=0.5,
        min_pose_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    h, w = frames[0].shape[:2]
    out: list[list[tuple[np.ndarray, np.ndarray]]] = []
    with vision.PoseLandmarker.create_from_options(options) as landmarker:
        for i, frame in enumerate(frames):
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            result = landmarker.detect_for_video(image, int(i * 1000 / fps))
            people = []
            for lms in result.pose_landmarks or []:
                pts = np.array([(lm.x * w, lm.y * h) for lm in lms])
                vis = np.array([lm.visibility or 0.0 for lm in lms])
                people.append((pts, vis))
            out.append(people)
            if on_progress and (i % 10 == 0 or i == len(frames) - 1):
                on_progress((i + 1) / len(frames))
    return out


def _center_scale(pts: np.ndarray) -> tuple[np.ndarray, float]:
    """(몸 중심, 전신 키). 몸통 길이는 공중 동작에서 짧아 보이므로 전신 범위를 쓴다."""
    body = pts[[LM[k] for k in LM]]
    lo, hi = body.min(0), body.max(0)
    return (lo + hi) / 2, max(float(hi[1] - lo[1]), float(hi[0] - lo[0]), 20.0)


_CORE = [LM[k] for k in ("nose", "l_shoulder", "r_shoulder", "l_hip", "r_hip")]


def same_pose(a, b, tol: float = 0.2) -> bool:
    """같은 사람을 두 번 인식한 것인지: 둘 다 잘 보이는 관절들이 거의 같은 자리에 있으면 같은 사람.

    상체만 잡힌 '반쪽' 인식도 같은 사람으로 본다. 겹쳐 선 다른 두 사람은 관절 위치가 달라 구분된다.
    """
    (pa, va), (pb, vb) = a, b
    ids = np.where((va > 0.4) & (vb > 0.4))[0]
    if len(ids) < 5:
        ids = np.array(_CORE)
    d = float(np.median(np.linalg.norm(pa[ids] - pb[ids], axis=1)))
    return d / max(_center_scale(pa)[1], _center_scale(pb)[1]) < tol


def dedupe_people(people: list) -> list:
    """한 프레임에서 같은 사람을 여러 번 인식한 것을 하나로(가장 잘 보이는 것만 남김)."""
    kept = []
    for p in sorted(people, key=lambda p: -float(p[1].mean())):
        if not any(same_pose(p, k) for k in kept):
            kept.append(p)
    return kept


def _end_motion(t: dict, last: bool = True):
    """조각의 끝(또는 시작) 위치·크기·속도(프레임당)."""
    fs = sorted(t)
    fs = fs[-6:] if last else fs[:6]
    cs = [_center_scale(t[f][0]) for f in fs]
    vel = (cs[-1][0] - cs[0][0]) / max(fs[-1] - fs[0], 1) if len(fs) > 1 else np.zeros(2)
    c, sc = cs[-1] if last else cs[0]
    return c, sc, vel


def stitch_tracks(tracks: list[dict], fps: float = 30.0, max_gap_sec: float = 1.0) -> list[dict]:
    """한 사람이 여러 조각으로 끊긴 것을 다시 잇는다.

    - 시간이 겹치는 두 조각: 겹친 프레임 대부분에서 같은 자세면 같은 사람(중복 인식)
    - 앞 조각이 끝난 뒤 1초 안에 시작한 조각: 끝 위치에서 움직임을 이어 예측한 곳·비슷한 크기에서 시작하면 같은 사람
    가장 확실한 짝부터 하나씩 합친다.
    """
    tracks = [dict(t) for t in tracks if t]
    max_gap = int(max_gap_sec * fps)
    while True:
        best = None
        for i, a in enumerate(tracks):
            for j, b in enumerate(tracks):
                if i == j or min(a) > min(b) or (min(a) == min(b) and i > j):
                    continue
                overlap = set(a) & set(b)
                if overlap:
                    fs = sorted(overlap)[:: max(1, len(overlap) // 15)]
                    share = sum(same_pose(a[f], b[f], 0.25) for f in fs) / len(fs)
                    if share >= 0.6:
                        cost = 1 - share
                    else:
                        continue
                else:
                    gap = min(b) - max(a)
                    if gap > max_gap:
                        continue
                    ca, sa, va = _end_motion(a, last=True)
                    cb, sb, _ = _end_motion(b, last=False)
                    if abs(np.log(sb / sa)) > 0.5:
                        continue
                    pred = ca + va * min(gap, int(0.3 * fps))
                    dist = min(np.linalg.norm(cb - pred), np.linalg.norm(cb - ca)) / max(sa, sb)
                    limit = min(0.5 + 0.03 * gap, 1.2)
                    if dist > limit:
                        continue
                    cost = 0.5 + dist / limit
                if best is None or cost < best[0]:
                    best = (cost, i, j)
        if best is None:
            return tracks
        _, i, j = best
        a, b = tracks[i], tracks[j]
        for f, p in b.items():
            if f not in a or float(p[1].mean()) > float(a[f][1].mean()):
                a[f] = p
        tracks.pop(j)


def track_people(detections, max_gap: int = 8, gate: float = 0.8,
                 fps: float = 30.0) -> list[dict[int, tuple[np.ndarray, np.ndarray]]]:
    """프레임 간 같은 사람을 이어 붙인다.

    직전 두 위치로 이동 속도를 예측하고, 예측 위치와 가까운(전신 키 대비) 사람부터 탐욕 매칭한다.
    같은 사람 중복 인식은 먼저 지우고, 끝에 끊긴 조각들을 다시 잇는다.
    """
    tracks: list[dict] = []           # {frame: (pts, vis)}
    for i, people in enumerate(detections):
        people = dedupe_people(list(people))
        active = [t for t in tracks if i - max(t) <= max_gap]
        info = [_center_scale(p) for p, _ in people]
        pairs = []
        for ti, t in enumerate(active):
            frames = sorted(t)[-2:]
            c0, s0 = _center_scale(t[frames[-1]][0])
            if len(frames) == 2:
                c_prev, _ = _center_scale(t[frames[0]][0])
                vel = (c0 - c_prev) / (frames[1] - frames[0])
                c0 = c0 + vel * (i - frames[-1])
            for pi, (c1, s1) in enumerate(info):
                size_change = abs(np.log(s1 / s0))
                cost = np.linalg.norm(c1 - c0) / max(s0, s1) + 0.5 * size_change
                if cost < gate:
                    pairs.append((cost, ti, pi))
        used_t, used_p = set(), set()
        for cost, ti, pi in sorted(pairs):
            if ti in used_t or pi in used_p:
                continue
            active[ti][i] = people[pi]
            used_t.add(ti)
            used_p.add(pi)
        for pi, person in enumerate(people):
            if pi not in used_p:
                tracks.append({i: person})
    return stitch_tracks(tracks, fps)


def _track_arrays(track: dict, start: int, end: int):
    n = end - start + 1
    pts = np.zeros((n, 33, 2))
    vis = np.zeros((n, 33))
    det = np.zeros(n, dtype=bool)
    for f, (p, v) in track.items():
        if start <= f <= end:
            pts[f - start], vis[f - start], det[f - start] = p, v, True
    det = _drop_glitches(pts, det)
    _steady_sides(pts, vis, det)
    return _interpolate_missing(pts, det), vis, det


# 좌우 짝(MediaPipe 번호): 팔(어깨~손가락), 다리(엉덩이~발끝)
SIDE_GROUPS = [[(11, 12), (13, 14), (15, 16), (17, 18), (19, 20), (21, 22)],
               [(23, 24), (25, 26), (27, 28), (29, 30), (31, 32)]]


def _steady_sides(pts: np.ndarray, vis: np.ndarray, det: np.ndarray, max_gap: int = 5) -> None:
    """왼쪽·오른쪽 이름이 장면마다 뒤바뀌는 것을 바로잡는다(제자리 수정).

    뒤에서 찍은 영상 등에서 자세 인식기가 왼발·오른발 이름을 장면마다 바꿔 붙이곤 한다.
    그대로 시간축으로 부드럽게 하면 두 다리 평균이 되어, 벌린 다리가 가운데 한 줄로 겹쳐 그려진다.
    팔·다리 묶음마다 바로 앞 장면과 비교해 바꿔 붙인 쪽이 훨씬 가까우면 이름을 맞바꾼다.
    두 쪽이 거의 겹쳐 있을 때(서로 교차하는 순간)는 건드리지 않는다."""
    idx = np.flatnonzero(det)
    for group in SIDE_GROUPS:
        prev = None
        for i in idx:
            if prev is not None and i - prev <= max_gap:
                sh = (pts[i, 11] + pts[i, 12]) / 2
                hp = (pts[i, 23] + pts[i, 24]) / 2
                T = max(float(np.linalg.norm(sh - hp)), 1.0)
                same = sum(np.linalg.norm(pts[i, a] - pts[prev, a]) + np.linalg.norm(pts[i, b] - pts[prev, b])
                           for a, b in group)
                cross = sum(np.linalg.norm(pts[i, a] - pts[prev, b]) + np.linalg.norm(pts[i, b] - pts[prev, a])
                            for a, b in group)
                apart = np.mean([np.linalg.norm(pts[i, a] - pts[i, b]) for a, b in group[:3]])
                if cross < 0.6 * same and apart > 0.25 * T:
                    for a, b in group:
                        pts[i, [a, b]] = pts[i, [b, a]]
                        vis[i, [a, b]] = vis[i, [b, a]]
            prev = i


def _drop_glitches(pts: np.ndarray, det: np.ndarray, win: int = 7) -> np.ndarray:
    """자세 인식이 몇 프레임 튄 것은 못 찾은 프레임으로 돌린다.
    - 몸통 길이가 앞뒤보다 갑자기 훨씬 짧거나 긺
    - 두 발목이 엉덩이 높이 가까이나 그 위에 있음(몸을 접어 뛰어도 발목은 엉덩이보다 한참 아래)

    이런 프레임 하나가 발목을 위로 튀게 만들어, 착지 뒤 걸어가는 장면을 '가장 높이 뜬 순간'으로 잡곤 했다.
    빈 프레임은 앞뒤로 메워진다."""
    sh = (pts[:, LM["l_shoulder"]] + pts[:, LM["r_shoulder"]]) / 2
    hip = (pts[:, LM["l_hip"]] + pts[:, LM["r_hip"]]) / 2
    torso = np.linalg.norm(sh - hip, axis=1)
    idx = np.flatnonzero(det)
    out = det.copy()
    for k, i in enumerate(idx):
        near = idx[max(0, k - win):k + win + 1]
        near = near[near != i]
        if len(near) < 4:
            continue
        ref = float(np.median(torso[near]))
        if ref > 0 and not 0.65 <= torso[i] / ref <= 1.5:
            out[i] = False
        elif ref > 0 and max(pts[i, LM["l_ankle"], 1], pts[i, LM["r_ankle"], 1]) - hip[i, 1] < 0.4 * ref:
            out[i] = False
    return out


def jump_score(pts: np.ndarray, fps: float) -> tuple[float, int]:
    """(점프 크기[몸통 길이 비율], 최고점 프레임). 걸어가는 움직임은 낮게 나오도록 지역 지면 기준 사용."""
    robust = lift_series(pts, fps)
    i = int(np.argmax(robust))
    return float(robust[i]), i


def lift_series(pts: np.ndarray, fps: float) -> np.ndarray:
    """프레임별 몸이 뜬 정도(몸통 길이 비율). 점프마다 봉우리가 생긴다.

    발 높이와 엉덩이 높이 중 큰 쪽. 네트 앞에서 다른 선수와 겹치면 자세 인식기가 옆 선수(서 있는) 다리를
    붙여 발이 안 뜬 것처럼 나오는데, 엉덩이는 그 선수 것이라 점프가 그대로 보인다. 그러지 않으면
    점프 대신 도움닫기 발걸음을 점프로 잡아, 분석 구간이 점프 전에서 끝나 버린다.
    엉덩이는 점프 때 발보다 조금 더 크게 움직여서 0.8을 곱해 발 기준과 비슷하게 맞춘다."""
    from .geometry import local_lift, rolling_median

    ankle_y = np.maximum(pts[:, LM["l_ankle"], 1], pts[:, LM["r_ankle"], 1])
    sh = (pts[:, LM["l_shoulder"]] + pts[:, LM["r_shoulder"]]) / 2
    hip = (pts[:, LM["l_hip"]] + pts[:, LM["r_hip"]]) / 2
    torso = np.maximum(rolling_median(np.linalg.norm(sh - hip, axis=1), int(fps * 0.5)), 1.0)
    k = int(0.6 * fps)
    lift = np.maximum(local_lift(ankle_y, k), 0.8 * local_lift(hip[:, 1], k)) / torso
    # 1~2프레임짜리 튐 제거: 3프레임 최솟값
    return np.array([lift[max(0, i - 1):i + 2].min() for i in range(len(lift))])


MAX_CANDIDATES = 6


def track_key(t: dict) -> str:
    """선수 궤적을 다시 계산해도 같게 나오는 이름(첫 프레임과 그때 위치)."""
    s0 = min(t)
    return f"{s0}:{int(round(float(t[s0][0][0][0])))}"


def rank_candidates(detections, fps: float, width: int, height: int, touches: list[dict] | None = None,
                    numbers: dict | None = None, target: str | None = None,
                    limit: int | None = MAX_CANDIDATES) -> list[dict]:
    """화면 속 선수 후보를 '스파이커일 가능성' 순으로 정렬.

    점프 높이 + 팔을 머리 위로 올린 정도 + 사람 크기(가까움) + 화면 중앙 + 등장 시간을 함께 본다.
    touches(공을 친 순간들, ball.find_touches)가 있으면 공을 친 선수를 앞으로 올린다(c["touch"] = 프레임).
    numbers(궤적 이름 → 등번호)와 target(찾는 등번호)이 있으면 그 번호 선수를 맨 앞으로 올린다.
    """
    n = len(detections)
    tracks = [t for t in track_people(detections, fps=fps) if len(t) >= max(8, int(0.4 * fps))]
    if not tracks:
        raise ValueError("영상에서 사람을 충분히 인식하지 못했습니다. 선수 전신이 보이게 찍어 주세요.")
    cands = []
    for t in tracks:
        s0, s1 = min(t), max(t)
        pts, _, _ = _track_arrays(t, s0, s1)
        sp = smooth(pts)
        jump, peak = jump_score(sp, fps)
        sh = (sp[:, LM["l_shoulder"]] + sp[:, LM["r_shoulder"]]) / 2
        hip = (sp[:, LM["l_hip"]] + sp[:, LM["r_hip"]]) / 2
        torso = max(float(np.median(np.linalg.norm(sh - hip, axis=1))), 1.0)
        wrist_y = np.minimum(sp[:, LM["l_wrist"], 1], sp[:, LM["r_wrist"], 1])
        arm = float(np.clip(np.max(sh[:, 1] - wrist_y) / torso, 0, 1.5))   # 손이 어깨 위로 올라간 정도
        boxes = [_center_scale(p) for p, _ in t.values()]
        feet = float(np.mean([max(v[LM["l_ankle"]], v[LM["r_ankle"]]) for _, v in t.values()]))
        cands.append(dict(track=t, s0=s0, s1=s1, peak=s0 + peak, jump=jump, arm=arm,
                          size=float(np.median([b[1] for b in boxes])),
                          cx=float(np.median([b[0][0] for b in boxes])), frames=len(t), feet=feet))
    max_size = max(c["size"] for c in cands)
    cands = [c for c in cands if c["size"] >= 0.3 * max_size]       # 멀리 있는 관중·선수 제외
    full_body = [c for c in cands if c["feet"] >= 0.3]                # 화면에 잘려 발이 안 보이는 사람 제외
    cands = full_body or cands
    if touches:
        from .ball import assign_touches

        players = [{"boxes": {f: _xywh(p) for f, (p, _) in c["track"].items()}} for c in cands]
        assign_touches(touches, players, fps)
        for c, p in zip(cands, players):
            c["touches"] = sorted(p["touches"])
            if p["touches"]:
                c["touch"] = min(p["touches"], key=lambda f: abs(f - c["peak"]))
    for c in cands:
        c["key"] = track_key(c["track"])
        c["number"] = (numbers or {}).get(c["key"])
    for c in cands:
        central = 1 - min(abs(c["cx"] - width / 2) / (width / 2), 1.0)
        c["rank"] = (min(c["jump"], 1.5) + 0.4 * c["arm"] + 0.4 * c["size"] / max_size
                     + 0.2 * central + 0.3 * c["frames"] / n + (0.5 if c.get("touch") is not None else 0)
                     + (5 if target and c["number"] == target else 0))
    cands.sort(key=lambda c: -c["rank"])
    return cands[:limit] if limit else cands


def _xywh(pts: np.ndarray) -> list[float]:
    lo, hi = pts.min(0), pts.max(0)
    return [float(lo[0]), float(lo[1]), float(hi[0] - lo[0]), float(hi[1] - lo[1])]


def torso_hist(frame: np.ndarray, pts: np.ndarray):
    """몸통(어깨~엉덩이) 색 분포. 옷 색으로 같은 사람인지 확인하는 데 쓴다. 너무 작으면 None."""
    quad = pts[[LM["l_shoulder"], LM["r_shoulder"], LM["l_hip"], LM["r_hip"]]]
    lo, hi = quad.min(0), quad.max(0)
    pad = (hi - lo) * 0.15
    x0, y0 = (lo + pad).astype(int)
    x1, y1 = (hi - pad).astype(int)
    h, w = frame.shape[:2]
    x0, x1, y0, y1 = max(0, x0), min(w, x1), max(0, y0), min(h, y1)
    if x1 - x0 < 4 or y1 - y0 < 6:
        return None
    hsv = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], None, [8, 4, 4], [0, 180, 0, 256, 0, 256])
    return cv2.normalize(hist, hist).flatten()


def _color_dist(a, b) -> float:
    if a is None or b is None:
        return 0.3
    return float(cv2.compareHist(a, b, cv2.HISTCMP_BHATTACHARYYA))


def _seen_scale(pts: np.ndarray, vis: np.ndarray) -> tuple[np.ndarray, float]:
    """잘 보이는 관절만으로 (몸 중심, 전신 키). 가려지거나 흐린 관절이 엉뚱한 곳에 찍혀도 크기가 튀지 않게."""
    ok = vis >= 0.3
    if ok.sum() >= 6:
        lo, hi = pts[ok].min(0), pts[ok].max(0)
        return (lo + hi) / 2, max(float(hi[1] - lo[1]), float(hi[0] - lo[0]), 20.0)
    return _center_scale(pts)


# 같은 사람으로 볼 기준: (크기 변화 한도, 옷 색 차이 한도, 총비용 한도, 놓쳐도 되는 시간(초))
_STRICT = (0.45, 0.6, 1.2, 0.7)
_LOOSE = (0.8, 0.85, 2.0, 1.2)       # 처음 기준으로 금방 놓치면 한 번 더: 흐림·가림·팔 동작에 너그럽게


def track_from_point(frames: list[np.ndarray], fps: float, start: int, xy: tuple[float, float],
                     model_path: Path | None = None, on_progress=None, detections=None) -> dict:
    """사용자가 누른 위치(start 프레임의 xy 픽셀)의 선수를 앞뒤로 따라가며 자세를 인식한다.

    선수 주변만 잘라 크게 인식하므로, 멀리 있거나 작게 찍힌 선수도 잡을 수 있다. 잘라서 못 찾은 프레임은
    처음 전체 화면 인식 결과(detections)에서 가까운 사람을 보충한다. 결과는 후보(dict) 형식.
    """
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    options = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(model_path or ensure_model())),
        running_mode=vision.RunningMode.IMAGE, num_poses=3,
        min_pose_detection_confidence=0.25, min_pose_presence_confidence=0.25,
    )
    n = len(frames)
    h, w = frames[0].shape[:2]
    short = min(h, w)
    need = max(8, int(0.4 * fps))
    cache: dict[tuple, list] = {}

    def detect(lm, i, center, side):
        side = int(np.clip(side, 0.3 * short, short))
        x0 = int(np.clip(center[0] - side / 2, 0, w - side))
        y0 = int(np.clip(center[1] - side / 2, 0, h - side))
        key = (i, x0 // 8, y0 // 8, side // 8)
        if key not in cache:
            crop = np.ascontiguousarray(cv2.cvtColor(frames[i][y0:y0 + side, x0:x0 + side], cv2.COLOR_BGR2RGB))
            result = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=crop))
            cache[key] = [(np.array([(p.x * side + x0, p.y * side + y0) for p in lms]),
                           np.array([p.visibility or 0.0 for p in lms])) for lms in result.pose_landmarks or []]
        return cache[key]

    def follow(lm, first, gates):
        max_grow, max_color, max_cost, max_miss = gates
        track = {start: first}
        ref0 = torso_hist(frames[start], first[0])
        for step in (1, -1):
            center, scale = _seen_scale(*first)
            ref = ref0
            vel, misses = np.zeros(2), 0
            i = start + step
            while 0 <= i < n and misses <= int(max_miss * fps):
                pred = center + vel
                best = None
                found = detect(lm, i, pred, 2.6 * scale)
                if detections is not None and i < len(detections):
                    found = found + list(detections[i])
                for p in found:
                    c, sz = _seen_scale(*p)
                    grow = abs(np.log(sz / scale))
                    hist = torso_hist(frames[i], p[0])
                    color = _color_dist(ref, hist)
                    if grow > max_grow or color > max_color:     # 크기가 확 바뀌거나 옷 색이 다르면 다른 사람
                        continue
                    cost = np.linalg.norm(c - pred) / max(scale, sz) + 0.8 * grow + 1.2 * color
                    if cost < max_cost and (best is None or cost < best[0]):
                        best = (cost, p, c, sz, hist)
                if best:
                    _, p, c, sz, hist = best
                    if ref is not None and hist is not None:
                        ref = cv2.normalize(0.9 * ref + 0.1 * hist, None).flatten()
                    elif ref is None:
                        ref = hist
                    vel = 0.6 * vel + 0.4 * (c - center)
                    center, scale, misses = c, 0.7 * scale + 0.3 * sz, 0
                    track[i] = p
                else:
                    center, misses = pred, misses + 1
                    vel *= 0.8
                i += step
        return track

    tap = np.array(xy, dtype=float)
    with vision.PoseLandmarker.create_from_options(options) as lm:
        # 누른 곳 주변에서 시작: 누른 점을 품은(또는 가장 가까운) 사람. 여러 크기로 잘라 보고 가장 잘 맞는 사람
        def miss(p):
            lo, hi = p[0].min(0), p[0].max(0)
            inside = np.all(tap >= lo - 10) and np.all(tap <= hi + 10)
            return (0 if inside else 1, np.linalg.norm(_seen_scale(*p)[0] - tap) / _seen_scale(*p)[1])
        people = []
        for side in (0.35 * short, 0.5 * short, 0.75 * short, short):
            people += detect(lm, start, tap, side)
        if detections is not None and start < len(detections):
            people += list(detections[start])
        people = [p for p in people if miss(p)[1] < 1.5]
        if not people:
            raise ValueError("누른 곳에서 선수를 찾지 못했습니다. 선수가 잘 보이는 장면에서 몸 가운데를 눌러 주세요.")
        # 누른 사람으로 보이는 후보들(가장 잘 맞는 순) 중 가장 오래 따라가지는 것을 쓴다
        people.sort(key=lambda p: (miss(p)[0], miss(p)[1], -float(p[1].mean())))
        best = {}
        for k, first in enumerate(people[:3]):
            for gates in (_STRICT, _LOOSE):
                t = follow(lm, first, gates)
                if len(t) > len(best):
                    best = t
                if len(best) >= max(need, int(1.5 * fps)):
                    break
            if on_progress:
                on_progress(min((k + 1) / 3, 1.0))
            if len(best) >= max(need, int(1.5 * fps)):
                break
    track = best
    if len(track) < need:
        raise ValueError("선수를 충분히 따라가지 못했습니다. 다른 장면에서 선수 몸 가운데를 눌러 보세요.")
    s0, s1 = min(track), max(track)
    pts, _, _ = _track_arrays(track, s0, s1)
    jump, peak = jump_score(smooth(pts), fps)
    return dict(track=track, s0=s0, s1=s1, peak=s0 + peak, jump=jump)


def arm_action_frame(cand: dict) -> int:
    """손이 머리 위로 가장 높이 올라간 프레임(토스·타점 무렵). 점프 없는 서브의 구간을 잡는 기준."""
    t = cand["track"]
    pts, _, _ = _track_arrays(t, cand["s0"], cand["s1"])
    sp = smooth(pts)
    sh = (sp[:, LM["l_shoulder"]] + sp[:, LM["r_shoulder"]]) / 2
    hip = (sp[:, LM["l_hip"]] + sp[:, LM["r_hip"]]) / 2
    torso = np.maximum(np.linalg.norm(sh - hip, axis=1), 1.0)
    wrist_y = np.minimum(sp[:, LM["l_wrist"], 1], sp[:, LM["r_wrist"], 1])
    return cand["s0"] + int(np.argmax((sh[:, 1] - wrist_y) / torso))


def platform_frame(cand: dict) -> int:
    """두 손을 모으고 팔을 아래로 뻗은(리시브 플랫폼) 자세가 가장 뚜렷한 프레임. 리시브 구간을 잡는 기준."""
    pts, _, _ = _track_arrays(cand["track"], cand["s0"], cand["s1"])
    sp = smooth(pts)
    sh = (sp[:, LM["l_shoulder"]] + sp[:, LM["r_shoulder"]]) / 2
    hip = (sp[:, LM["l_hip"]] + sp[:, LM["r_hip"]]) / 2
    torso = np.maximum(np.linalg.norm(sh - hip, axis=1), 1.0)
    lw, rw = sp[:, LM["l_wrist"]], sp[:, LM["r_wrist"]]
    joined = np.linalg.norm(lw - rw, axis=1) / torso                 # 두 손 사이 거리
    reach = np.linalg.norm((lw + rw) / 2 - sh, axis=1) / torso       # 어깨에서 손까지(팔을 뻗을수록 큼)
    # 손이 어깨 높이 근처 아래(앞으로 쭉 뻗어 어깨 높이로 받는 경우 포함)
    below = ((lw[:, 1] + rw[:, 1]) / 2 > sh[:, 1] - 0.3 * torso).astype(float)
    score = below * (reach - joined - 2 * np.maximum(joined - 0.4, 0))     # 두 손이 벌어져 있으면 크게 감점
    return cand["s0"] + int(np.argmax(score))


# 기술별 분석 구간: 기준 순간(center) 몇 초 전 ~ 몇 초 후
WINDOWS = {"serve": (2.2, 1.6), "toss": (1.6, 1.0), "receive": (1.6, 1.2), "spike": (1.5, 1.2), "block": (1.5, 1.2)}
# 공을 친 순간(공 추적)이 자세로 찾은 기준 순간에서 이만큼(초) 안에 있으면 그 순간을 기준으로 삼는다
TOUCH_TOL = {"serve": 1.0, "toss": 2.0, "receive": 2.0}


def action_center(cand: dict, fps: float, skill: str) -> int:
    """기술의 기준 순간(구간의 중심). 스파이크·블로킹: 점프 최고점, 서브·토스: 손이 가장 높이 올라간 순간,
    리시브: 플랫폼 자세가 가장 뚜렷한 순간. 그 근처에 공이 손에 맞은 순간이 있으면 그걸 쓴다."""
    if skill in ("serve", "toss"):
        center = arm_action_frame(cand)
    elif skill == "receive":
        center = platform_frame(cand)
    else:
        return cand["peak"]
    near = [t for t in cand.get("touches") or [] if cand["s0"] <= t <= cand["s1"]
            and abs(t - center) <= TOUCH_TOL[skill] * fps]
    return min(near, key=lambda t: abs(t - center)) if near else center


def action_centers(cand: dict, fps: float, skill: str, limit: int = 3) -> list[int]:
    """한 영상 안에서 같은 기술을 여러 번 했으면 각각의 기준 순간. 첫 번째가 가장 뚜렷한(기존과 같은) 동작.

    스파이크·블로킹은 점프마다(가장 높은 점프의 절반 이상), 나머지는 공을 친 순간마다 하나씩.
    서로 1.5초 이상 떨어진 것만 따로 센다."""
    first = action_center(cand, fps, skill)
    found = [first]
    gap = int(1.5 * fps)
    if skill in ("spike", "block"):
        pts, _, _ = _track_arrays(cand["track"], cand["s0"], cand["s1"])
        lift = lift_series(smooth(pts), fps)
        top = float(lift.max()) if len(lift) else 0.0
        order = np.argsort(-lift)
        more = [cand["s0"] + int(i) for i in order if lift[i] >= max(0.15, 0.5 * top)]
    else:
        more = [t for t in cand.get("touches") or [] if cand["s0"] <= t <= cand["s1"]]
    pre, post = WINDOWS.get(skill, WINDOWS["spike"])
    for c in more:
        if len(found) >= limit:
            break
        # 구간이 영상(선수 추적) 안에 대부분 들어와야 한다
        if c - cand["s0"] < 0.6 * pre * fps or cand["s1"] - c < 0.6 * post * fps:
            continue
        if all(abs(c - f) >= gap for f in found):
            found.append(c)
    return found


def sequence_for(cand: dict, fps: float, width: int, height: int, prefix: str = "", skill: str = "spike",
                 center: int | None = None) -> PoseSequence:
    """후보 선수의 동작 구간만 잘라 자세 시퀀스로 만든다.

    스파이크: 점프 최고점 1.5초 전 ~ 1.2초 후. 서브: 손이 가장 높이 올라간 순간 2.2초 전 ~ 1.6초 후(토스~팔로스루).
    center를 주면 그 프레임을 기준 순간으로 쓴다(한 영상의 여러 동작 분석).
    """
    t = cand["track"]
    if center is None:
        center = action_center(cand, fps, skill)
    pre, post = WINDOWS.get(skill, WINDOWS["spike"])
    start, end = max(cand["s0"], center - int(pre * fps)), min(cand["s1"], center + int(post * fps))
    pts, vis, det = _track_arrays(t, start, end)
    note = f"{prefix} ({start / fps:.1f}~{end / fps:.1f}초 구간)." if prefix else ""
    if cand["jump"] < 0.15 and skill in ("spike", "block"):
        note = (note + " 뚜렷한 점프를 찾지 못했습니다.").strip()
    return PoseSequence(points=smooth(pts), visibility=vis, detected=det, fps=fps,
                        width=width, height=height, offset=start, note=note, raw=pts)


def select_spiker(detections, fps: float, width: int, height: int) -> PoseSequence:
    """여러 사람 중 스파이커로 가장 그럴듯한 선수를 자동으로 고른다."""
    cands = rank_candidates(detections, fps, width, height)
    prefix = f"{len(cands)}명 중 스파이커로 보이는 선수를 자동으로 골라 분석했습니다" if len(cands) > 1 else ""
    return sequence_for(cands[0], fps, width, height, prefix)


def extract_pose(frames: list[np.ndarray], fps: float, model_path: Path | None = None,
                 on_progress=None) -> PoseSequence:
    h, w = frames[0].shape[:2]
    return select_spiker(detect_people(frames, fps, model_path, on_progress=on_progress), fps, w, h)
