"""웹 서버: 영상 업로드 → 백그라운드 분석 → 진행률·결과 제공 + 웹 화면(PWA) 제공.

실행: python -m volleycoach.server  (기본 http://0.0.0.0:8000)
같은 Wi-Fi의 휴대폰에서는 http://<PC의 IP>:8000 으로 접속.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .report import analyze_video

WEB_DIR = Path(__file__).parent / "web"
DATA_DIR = Path(os.environ.get("VOLLEYCOACH_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
MAX_UPLOAD_MB = int(os.environ.get("VOLLEYCOACH_MAX_UPLOAD_MB", "200"))
ALLOWED_EXT = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".3gp", ".mkv"}
JOB_ID = re.compile(r"^[0-9a-f]{32}$")
IMAGE_NAME = re.compile(r"^[a-z_]+\.jpg$")
KEEP_JOBS = 50          # 오래된 분석 결과는 이 개수만 남기고 삭제


class Jobs:
    """분석 작업 상태. 디스크(status.json)에도 저장해 서버를 다시 켜도 결과를 볼 수 있다."""

    def __init__(self, root: Path, coach: str = "template"):
        self.root = root
        self.coach = coach
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=1)   # 자세 인식은 무거우니 한 번에 하나씩

    def dir(self, job_id: str) -> Path:
        return self.root / job_id

    def write(self, job_id: str, **fields):
        path = self.dir(job_id) / "status.json"
        with self.lock:
            status = json.loads(path.read_text("utf-8")) if path.exists() else {}
            status.update(fields, updated=time.time())
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(status, ensure_ascii=False), "utf-8")
            tmp.replace(path)

    def read(self, job_id: str) -> dict | None:
        path = self.dir(job_id) / "status.json"
        if not path.exists():
            return None
        with self.lock:
            return json.loads(path.read_text("utf-8"))

    def queue_position(self, job_id: str) -> int:
        waiting = []
        for d in self.root.iterdir():
            st = self.read(d.name) if JOB_ID.match(d.name) else None
            if st and st.get("state") == "queued":
                waiting.append((st.get("created", 0), d.name))
        waiting.sort()
        return next((i for i, (_, j) in enumerate(waiting) if j == job_id), -1)

    def submit(self, job_id: str, video: Path):
        self.write(job_id, state="queued", stage="대기 중", progress=0.0, created=time.time())
        self.pool.submit(self._run, job_id, video)
        self.cleanup()

    def _run(self, job_id: str, video: Path):
        out = self.dir(job_id) / "out"
        try:
            self.write(job_id, state="running", stage="분석 시작", progress=0.01)
            report = analyze_video(video, out, on_progress=lambda s, f: self.write(job_id, stage=s, progress=round(f, 3)))
            self.write(job_id, stage="코치 피드백 작성 중", progress=0.97)
            coach = make_coach(report, out, self.coach)
            (out / "coach.json").write_text(json.dumps(coach, ensure_ascii=False, indent=2), "utf-8")
            self.write(job_id, state="done", stage="완료", progress=1.0)
        except ValueError as e:          # 사용자에게 보여 줄 수 있는 오류 (영상 문제 등)
            self.write(job_id, state="error", error=str(e))
        except Exception:                # 예상 못 한 오류
            traceback.print_exc()
            self.write(job_id, state="error", error="분석 중 오류가 났습니다. 다른 영상으로 다시 시도해 주세요.")
        finally:
            video.unlink(missing_ok=True)    # 원본 영상은 분석 후 바로 삭제 (개인정보·용량)

    def cleanup(self):
        jobs = sorted((d for d in self.root.iterdir() if JOB_ID.match(d.name)), key=lambda d: d.stat().st_mtime)
        for d in jobs[:-KEEP_JOBS]:
            st = self.read(d.name) or {}
            if st.get("state") in ("done", "error"):
                shutil.rmtree(d, ignore_errors=True)


def make_coach(report: dict, out_dir: Path, mode: str) -> dict:
    if mode == "claude":
        try:
            from .coach import coach_feedback

            return coach_feedback(report, out_dir).model_dump() | {"source": "claude"}
        except Exception:
            traceback.print_exc()   # AI 코치 실패 시 무료 템플릿으로 대신
    from .template_coach import template_feedback

    return template_feedback(report).model_dump() | {"source": "template"}


def create_app(data_dir: Path = DATA_DIR, coach: str = "template") -> FastAPI:
    app = FastAPI(title="newstep 배구 코치")
    jobs = Jobs(Path(data_dir) / "jobs", coach)
    app.state.jobs = jobs

    def check_id(job_id: str):
        if not JOB_ID.match(job_id):
            raise HTTPException(404, "분석 결과를 찾을 수 없습니다.")

    @app.post("/api/analyze")
    async def analyze(request: Request, video: UploadFile):
        ext = Path(video.filename or "").suffix.lower()
        if ext not in ALLOWED_EXT:
            raise HTTPException(400, "영상 파일(mp4, mov 등)만 올릴 수 있습니다.")
        job_id = uuid.uuid4().hex
        d = jobs.dir(job_id)
        d.mkdir(parents=True)
        path = d / f"input{ext}"
        size, limit = 0, MAX_UPLOAD_MB * 1024 * 1024
        with path.open("wb") as f:
            while chunk := await video.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    f.close()
                    shutil.rmtree(d, ignore_errors=True)
                    raise HTTPException(413, f"영상이 너무 큽니다. {MAX_UPLOAD_MB}MB 이하로 올려 주세요.")
                f.write(chunk)
        if size == 0:
            shutil.rmtree(d, ignore_errors=True)
            raise HTTPException(400, "빈 파일입니다.")
        jobs.submit(job_id, path)
        return {"job_id": job_id}

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str):
        check_id(job_id)
        st = jobs.read(job_id)
        if st is None:
            raise HTTPException(404, "분석 결과를 찾을 수 없습니다.")
        body = {k: st.get(k) for k in ("state", "stage", "progress", "error")}
        if st["state"] == "queued":
            body["queue_position"] = jobs.queue_position(job_id)
        if st["state"] == "done":
            out = jobs.dir(job_id) / "out"
            body["report"] = json.loads((out / "report.json").read_text("utf-8"))
            body["coach"] = json.loads((out / "coach.json").read_text("utf-8"))
        return body

    @app.get("/api/jobs/{job_id}/images/{name}")
    def image(job_id: str, name: str):
        check_id(job_id)
        if not IMAGE_NAME.match(name):
            raise HTTPException(404)
        path = jobs.dir(job_id) / "out" / name
        if not path.exists():
            raise HTTPException(404)
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.exception_handler(HTTPException)
    async def http_error(_, exc: HTTPException):
        return JSONResponse({"error": exc.detail or "요청을 처리할 수 없습니다."}, status_code=exc.status_code)

    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


def main():
    import uvicorn

    ap = argparse.ArgumentParser(description="newstep 배구 코치 웹 서버")
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0이면 같은 Wi-Fi의 휴대폰에서도 접속 가능")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--coach", choices=["template", "claude"], default="template")
    args = ap.parse_args()
    from .pose import ensure_model

    ensure_model()
    print(f"\n  브라우저에서 http://localhost:{args.port} 를 여세요.")
    print("  휴대폰: 같은 Wi-Fi에서 http://<이 PC의 IP 주소>:%d\n" % args.port)
    uvicorn.run(create_app(coach=args.coach), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
