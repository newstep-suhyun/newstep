"""정답 데이터: 사용자가 결과 화면에서 고친 장면(도약·타점·착지 등)을 모은다.

자동으로 찾은 장면과 사람이 고친 장면의 차이가 곧 프로그램의 오차다. 이것을 모아
- 어떤 장면을 얼마나 틀리는지(평균 오차) 보고,
- 사용자가 영상 보관에 동의한 것은 샘플 점검(samples/run.py)의 정답 영상으로 써서 고칠 때마다 다시 확인한다.

보관 폴더(VOLLEYCOACH_ARCHIVE_DIR, 예: Cloud Storage)가 있으면 그곳 _labels/에, 없으면 서버 데이터 폴더에 저장한다.
  _labels/{job_id}.json         정답 한 건(영상 시각은 초, 분석한 영상 기준)
  _labels/videos/{job_id}.mp4   보관에 동의한 영상(분석에 쓴 영상 그대로)
"""

from __future__ import annotations

import json
import shutil
import threading
import time
from pathlib import Path

TOLERANCE = {"contact": 0.1, "takeoff": 0.1, "landing": 0.15}   # 샘플 점검에서 맞았다고 볼 오차(초)
DEFAULT_TOL = 0.15


class Labels:
    def __init__(self, root: Path):
        self.root = Path(root)
        (self.root / "videos").mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()

    def path(self, job_id: str) -> Path:
        return self.root / f"{job_id}.json"

    def get(self, job_id: str) -> dict | None:
        p = self.path(job_id)
        try:
            return json.loads(p.read_text("utf-8")) if p.exists() else None
        except (OSError, ValueError):
            return None

    def save(self, job_id: str, rec: dict) -> dict:
        """정답 한 건 저장(같은 분석을 다시 고치면 덮어쓴다. 처음 자동 장면은 처음 것을 남긴다)."""
        with self.lock:
            old = self.get(job_id) or {}
            rec = {**rec, "job_id": job_id, "updated": time.time(),
                   "created": old.get("created", time.time()), "auto": old.get("auto") or rec.get("auto") or {},
                   "video": old.get("video") or rec.get("video")}
            tmp = self.path(job_id).with_suffix(".tmp")
            tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), "utf-8")
            tmp.replace(self.path(job_id))
        return rec

    def keep_video(self, job_id: str, src: Path) -> str | None:
        """보관에 동의한 영상을 정답 폴더로 복사. 성공하면 파일 이름."""
        name = f"{job_id}{src.suffix.lower() or '.mp4'}"
        dest = self.root / "videos" / name
        tmp = dest.with_name(f"{job_id}.copying{dest.suffix}")
        try:
            shutil.copyfile(src, tmp)
            tmp.replace(dest)
        except OSError:
            tmp.unlink(missing_ok=True)
            return None
        with self.lock:
            rec = self.get(job_id)
            if rec is not None:
                rec["video"] = name
                self.path(job_id).write_text(json.dumps(rec, ensure_ascii=False, indent=1), "utf-8")
        return name

    def all(self) -> list[dict]:
        out = []
        for f in self.root.glob("*.json"):
            try:
                out.append(json.loads(f.read_text("utf-8")))
            except (OSError, ValueError):
                continue
        return sorted(out, key=lambda r: -r.get("updated", 0))


def errors(recs: list[dict]) -> dict:
    """단계별 자동 장면 오차(초): {단계: {"n": 건수, "mean": 평균 절대 오차, "early": 일찍 잡은 비율}}."""
    by: dict[str, list[float]] = {}
    for r in recs:
        for k, t in (r.get("moments") or {}).items():
            a = (r.get("auto") or {}).get(k)
            if t is None or a is None:
                continue
            by.setdefault(k, []).append(float(a) - float(t))
    return {k: {"n": len(v), "mean": round(sum(abs(x) for x in v) / len(v), 3),
                "early": round(sum(x < 0 for x in v) / len(v), 2)} for k, v in sorted(by.items())}


def as_sample(rec: dict) -> dict | None:
    """정답 한 건 → samples/samples.json 한 항목(영상을 보관한 것만)."""
    if not rec.get("video"):
        return None
    jid, _, rep = rec["job_id"].partition("-r")      # 여러 번 한 동작 중 하나를 고친 것: {job}-r{시각×10}
    s = {"id": f"user-{jid[:8]}" + (f"-r{rep}" if rep else ""), "file": rec["video"], "skill": rec.get("skill") or "spike",
         "desc": "앱에서 사용자가 장면을 고친 영상", "checked_by": "user"}
    if rec.get("focus") is not None:
        s["focus"] = rec["focus"]
    if rec.get("point"):
        f, x, y = rec["point"]
        s["tap"] = {"t": round(f / rec["fps"], 3), "x": x, "y": y}
        if rec.get("precise"):
            s["precise"] = True
    elif rec.get("pick"):
        s["pick"] = rec["pick"]
    else:
        return None
    s["events"] = {k: [t, TOLERANCE.get(k, DEFAULT_TOL)] for k, t in (rec.get("moments") or {}).items() if t is not None}
    return s
