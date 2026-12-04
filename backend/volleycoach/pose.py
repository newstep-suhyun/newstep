"""영상에서 프레임별 관절 좌표를 추출한다 (MediaPipe Pose Landmarker)."""

from __future__ import annotations

import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_full/float16/latest/pose_landmarker_full.task"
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

    def __len__(self) -> int:
        return len(self.points)

    def joint(self, name: str) -> np.ndarray:
        """(프레임 수, 2) 픽셀 좌표."""
        return self.points[:, LM[name]]

    @property
    def detection_rate(self) -> float:
        return float(self.detected.mean()) if len(self.detected) else 0.0


def ensure_model(model_dir: Path = DEFAULT_MODEL_DIR) -> Path:
    path = Path(model_dir) / "pose_landmarker_full.task"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(MODEL_URL, tmp)
        tmp.rename(path)
    return path


def read_frames(video_path: str | Path, max_side: int = 960):
    """영상 프레임을 (BGR 이미지 리스트, fps)로 읽는다. 큰 영상은 축소."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"영상을 열 수 없습니다: {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frames = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        h, w = frame.shape[:2]
        scale = max_side / max(h, w)
        if scale < 1:
            frame = cv2.resize(frame, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        frames.append(frame)
    cap.release()
    if not frames:
        raise ValueError("영상에서 프레임을 읽지 못했습니다.")
    return frames, float(fps)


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


def extract_pose(frames: list[np.ndarray], fps: float, model_path: Path | None = None) -> PoseSequence:
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    model_path = model_path or ensure_model()
    options = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.VIDEO,
        num_poses=1,
        min_pose_detection_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    h, w = frames[0].shape[:2]
    n = len(frames)
    points = np.zeros((n, 33, 2))
    vis = np.zeros((n, 33))
    detected = np.zeros(n, dtype=bool)
    with vision.PoseLandmarker.create_from_options(options) as landmarker:
        for i, frame in enumerate(frames):
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            result = landmarker.detect_for_video(image, int(i * 1000 / fps))
            if result.pose_landmarks:
                lms = result.pose_landmarks[0]
                points[i] = [(lm.x * w, lm.y * h) for lm in lms]
                vis[i] = [lm.visibility or 0.0 for lm in lms]
                detected[i] = True
    points = smooth(_interpolate_missing(points, detected))
    return PoseSequence(points=points, visibility=vis, detected=detected, fps=fps, width=w, height=h)
