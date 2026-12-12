"""웹 서버: 영상 업로드 → 백그라운드 분석 → 진행률·결과 제공 + 웹 화면(PWA) 제공.

실행: python -m volleycoach.server  (기본 http://0.0.0.0:8000)
같은 Wi-Fi의 휴대폰에서는 http://<PC의 IP>:8000 으로 접속.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
import traceback
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import gcs
from .board import clean_boxes
from .knowledge import REASONS, Knowledge, catalog
from .labels import Labels, as_sample
from .labels import errors as label_errors
from .match import (
    align_points,
    analyze_match,
    fit_finals,
    layout_groups,
    score_match,
    shrink_source,
    split_rally,
    thumb_at,
    frame_at,
    clip_between,
    with_layout,
)
from .match import rerender as match_rerender
from .receivepick import pick_receivers
from .match_eval import as_match_sample, auto_snapshot, label_summary, truth_from_result
from .pose import cut_clip
from .referee import find_no_games
from .report import (
    POSE_FILE,
    analyze_player,
    find_players,
    moment_sets,
    recompute_report,
)
from .skills import DEFAULT as DEFAULT_SKILL
from .skills import SKILLS

WEB_DIR = Path(__file__).parent / "web"
DATA_DIR = Path(os.environ.get("VOLLEYCOACH_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
MAX_UPLOAD_MB = int(os.environ.get("VOLLEYCOACH_MAX_UPLOAD_MB", "200"))
ALLOWED_EXT = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".3gp", ".mkv"}
JOB_ID = re.compile(r"^[0-9a-f]{32}$")
IMAGE_NAME = re.compile(r"^[a-z]+(_[a-z0-9]+)*\.jpg$")
MEDIA_NAME = re.compile(r"^[a-z]+\.mp4$")
CLIP_KEEP = 200          # 리시브 장면 작은 영상(장면당 1MB 안팎)은 서버에 최근 이만큼만 둔다
SOURCE_NAME = "source.mp4"      # 원본 영상을 가리키는 이름(파일은 input.*)
SHARE_TOKEN = re.compile(r"^[A-Za-z0-9_-]{20,40}$")
KEEP_JOBS = 50          # 오래된 분석 결과는 이 개수만 남기고 삭제
CHUNK_MAX = 10 * 1024 * 1024   # 나눠 올리기 한 조각 최대 크기 (Cloud Run 요청 한도 32MB 아래)
UPLOAD_TTL = 3600       # 끝내지 않은 업로드는 1시간 뒤 정리
BOARD_TTL = 6 * 3600    # 올려 두고 경기 영상과 묶지 않은 점수판 영상은 6시간 뒤 정리
BOARD_MAX_MB = int(os.environ.get("VOLLEYCOACH_BOARD_MAX_MB", "1500"))   # 두 번째 영상(반대편 경기 영상도 됨)
CHOOSE_TTL = 86400      # 선수를 고르지 않고 둔 작업은 하루 뒤 정리
REANALYZE_TTL = 3600    # 분석이 끝난 원본 영상은 '고정밀로 다시 분석'용으로 1시간만 보관
MATCH_MAX_MB = int(os.environ.get("VOLLEYCOACH_MATCH_MAX_MB", "1500"))   # 세트 영상(15~25분)
# 큰 원본은 Cloud Storage로 바로 올린다(서버 메모리를 거치지 않음). 버킷 이름을 넣으면 켜진다.
UPLOAD_BUCKET = os.environ.get("VOLLEYCOACH_UPLOAD_BUCKET", "").strip()
DIRECT_MAX_MB = int(os.environ.get("VOLLEYCOACH_DIRECT_MAX_MB", "20000"))
DIRECT_TTL = 6 * 3600          # 바로 올리기는 서버를 거치지 않아 중간 소식이 없다 → 넉넉히 기다린다
MATCH_TTL = 6 * 3600    # 세트 영상 원본은 점수 고친 뒤 모음 영상을 다시 만들 수 있게 6시간 보관
SHRINK_OVER_MB = int(os.environ.get("VOLLEYCOACH_SHRINK_OVER_MB", "700"))   # 이보다 큰 원본은 서버에서 먼저 줄인다
MATCH_KEEP_INPUTS = 2   # 서버 메모리(임시 폴더)를 아끼려고 세트 영상 원본은 최근 2개만 남긴다
MEDIA_CHUNK = 8 * 1024 * 1024   # 영상 한 번에 보내는 최대 크기(호스팅 응답 크기 제한보다 작게)
COOKIE = "__session"   # Firebase Hosting을 거칠 때 전달되는 유일한 쿠키 이름
log = logging.getLogger(__name__)
RESULT_FILES = ("coach.json", "report.json")   # report.json을 마지막에 복사: 있으면 보관 완료
MATCH_GONE = "경기 분석 결과를 불러오지 못했어요. 서버가 방금 다시 시작됐을 수 있어요. 화면을 새로고침한 뒤 다시 해 주세요."


class Jobs:
    """분석 작업 상태. 디스크(status.json)에도 저장해 서버를 다시 켜도 결과를 볼 수 있다."""

    def __init__(self, root: Path, coach: str = "template", archive: Path | None = None):
        self.root = root
        self.coach = coach
        self.archive = archive     # 영구 보관 폴더 (예: Cloud Storage를 연결한 폴더). 없으면 보관 안 함
        self.root.mkdir(parents=True, exist_ok=True)
        if self.archive:
            self.archive.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=1)   # 자세 인식은 무거우니 한 번에 하나씩
        self.match_pool = ThreadPoolExecutor(max_workers=1)   # 세트 영상은 오래 걸려 따로 줄 세운다
        self.pick_pool = ThreadPoolExecutor(max_workers=1)    # 이미 분석한 경기에 앱의 픽 만들기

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
            if self.archive and (self.archive / job_id / "report.json").exists():
                return {"state": "done", "stage": "완료", "progress": 1.0}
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

    def submit(self, job_id: str, video: Path, skill: str = DEFAULT_SKILL):
        self.write(job_id, state="queued", stage="대기 중", progress=0.0, skill=skill, created=time.time())
        self.pool.submit(self._run, job_id, video)
        self.cleanup()

    def progress(self, job_id: str):
        return lambda stage, frac: self.write(job_id, stage=stage, progress=round(frac, 3))

    def _safe(self, job_id: str, video: Path, step, back: dict | None = None):
        """step()이 True를 돌려주면(선수 선택 대기·다시 분석 대기) 영상을 남기고, 실패하면 지운다.

        back: 선수를 못 따라가는 등 다시 시도할 수 있는 실패면, 이 상태로 되돌리고 영상을 남긴다.
        """
        keep = False
        try:
            keep = bool(step())
        except ValueError as e:          # 사용자에게 보여 줄 수 있는 오류 (영상 문제 등)
            if back is not None:
                self.write(job_id, **back, error=str(e))
                keep = True
            else:
                self.write(job_id, state="error", error=str(e))
        except Exception:                # 예상 못 한 오류
            traceback.print_exc()
            self.write(job_id, state="error", error="분석 중 오류가 났습니다. 다른 영상으로 다시 시도해 주세요.")
        finally:
            if not keep:                 # 실패하면 원본 영상 바로 삭제 (개인정보·용량)
                video.unlink(missing_ok=True)
                for f in [*self.dir(job_id).glob("input.*"), *self.dir(job_id).glob("board.*"), self.dir(job_id) / "clip.mp4"]:
                    f.unlink(missing_ok=True)
                (self.dir(job_id) / "out" / "detections.pkl").unlink(missing_ok=True)
                (self.dir(job_id) / "out" / "cache.pkl").unlink(missing_ok=True)

    def _run(self, job_id: str, video: Path):
        st0 = self.read(job_id) or {}
        start = float(st0.get("start_sec") or 0)

        def step():
            self.write(job_id, state="running", stage="분석 시작", progress=0.01)
            src = video
            if start > 0:                # 긴 영상: 고른 구간만 잘라 두고 원본은 바로 지운다
                self.write(job_id, stage="고른 구간 자르는 중", progress=0.01)
                tmp = cut_clip(video, self.dir(job_id) / "clip.mp4", start)
                video.unlink(missing_ok=True)
                src = tmp.replace(self.dir(job_id) / "input.mp4")
            found = find_players(src, self.dir(job_id) / "out", on_progress=self.progress(job_id),
                                 target=st0.get("target"))
            # 후보가 한 명이어도 엉뚱한 사람일 수 있으니 항상 확인받는다(추천 선수는 미리 표시)
            self.write(job_id, state="choose", stage="선수 선택", progress=0.85, **found)
            return True
        self._safe(job_id, video, step)

    def _finish(self, job_id: str, video: Path, choice: int, chosen_by_user: bool, point=None, precise=False):
        out = self.dir(job_id) / "out"
        self.write(job_id, state="running", stage="동작 분석 중", progress=0.86)
        st = self.read(job_id) or {}
        report = analyze_player(video, out, choice, chosen_by_user, on_progress=self.progress(job_id),
                                point=point, precise=precise, skill=st.get("skill") or DEFAULT_SKILL,
                                moments=st.get("moments"), focus=st.get("focus"))
        start = (self.read(job_id) or {}).get("clip_start")
        if start:                        # 긴 영상에서 고른 구간: 결과에 원래 영상 기준 시작 시각 표시
            report["clip_start"] = start
            (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        self.write(job_id, stage="코치 피드백 작성 중", progress=0.97)
        coach = make_coach(report, out, self.coach, past=(self.read(job_id) or {}).get("past"))
        (out / "coach.json").write_text(json.dumps(coach, ensure_ascii=False, indent=2), encoding="utf-8")
        self.save_to_archive(job_id, out)
        self.write(job_id, state="done", stage="완료", progress=1.0, precise=precise, finished=time.time())
        return True                      # 영상은 '고정밀로 다시 분석'용으로 잠시 보관 (cleanup이 정리)

    # --- 세트(경기) 영상 ---
    def submit_match(self, job_id: str, video: Path):
        self.write(job_id, state="queued", stage="대기 중", progress=0.0, created=time.time())
        self.match_pool.submit(self._run_match, job_id, video)
        self.cleanup()

    def _run_match(self, job_id: str, video: Path):
        def step():
            nonlocal video
            st0 = self.read(job_id) or {}
            settings = st0.get("match") or {}
            self.write(job_id, state="running", stage="분석 시작", progress=0.01)
            out = self.dir(job_id) / "out"
            prog = self.progress(job_id)
            lo, span = 0.0, 1.0
            # 고른 구간: 폰에서 줄이며 올린 영상은 이미 잘려 있고, 원본을 올렸으면 서버가 자른다
            cut = (settings.get("trim") or {}) if not st0.get("stream") else {}
            cut = {"start": cut["start"], "end": cut["end"]} if cut else {}
            if st0.get("gcs_name"):          # Cloud Storage에 올린 원본 → 분석·모음 영상용으로 줄여서 가져온다
                try:
                    prog("원본 영상 줄이는 중", 0.01)
                    url, auth = gcs.media(UPLOAD_BUCKET, st0["gcs_name"])
                    shrink_source(url, video, auth, lambda r: prog("원본 영상 줄이는 중", 0.01 + 0.34 * r), **cut)
                finally:
                    gcs.delete(UPLOAD_BUCKET, st0["gcs_name"])
                lo, span = 0.35, 0.65
            elif video.stat().st_size > SHRINK_OVER_MB * 1024 * 1024 or cut:
                # 서버로 올라온 큰 원본: 메모리를 차지하니 먼저 줄이고 원본은 지운다(분석·다시 만들기는 줄인 영상으로)
                self.trim_match_inputs(keep=job_id)
                prog("원본 영상 줄이는 중", 0.01)
                small = self.dir(job_id) / "input.small.mp4"
                shrink_source(str(video), small, None, lambda r: prog("원본 영상 줄이는 중", 0.01 + 0.29 * r), **cut)
                video.unlink(missing_ok=True)
                video = small.replace(self.dir(job_id) / "input.mp4")
                lo, span = 0.3, 0.7
            board = self.take_board(job_id, settings.get("board_video"))
            res = analyze_match(video, out, settings, on_progress=lambda st, f: prog(st, lo + span * 0.9 * f),
                                board_video=board)
            if board is not None:            # 점수판 영상은 분석에만 쓴다
                board.unlink(missing_ok=True)
            # 분석하는 동안 바꾼 팀 이름·코트를 반영(영상을 먼저 올리고 나중에 적어도 된다)
            res["settings"] = {**res["settings"], **((self.read(job_id) or {}).get("match") or {})}
            # 점수·랠리 목록을 먼저 보여 준다(모음 영상은 그 뒤에 만든다)
            pre = score_match(dict(res, highlight=None, highlight_pending=True))
            res["auto"] = pre["auto"] = auto_snapshot(pre)   # 사용자가 고친 뒤 자동 결과 오차를 세려고
            self.save_match(job_id, pre)
            self.write(job_id, stage="랠리 모음 영상 만드는 중", progress=lo + span * 0.7)
            # 노게임 신호 찾기(표시만)는 모음 영상을 만드는 동안 함께 한다
            ng = None
            pos = (res.get("referee") or {}).get("pos")
            if pos:
                ng = ThreadPoolExecutor(max_workers=1)
                ng_rallies = [dict(r) for r in res["rallies"]]
                ng_job = ng.submit(find_no_games, video, ng_rallies, pos)
            # 상대 서브를 받은 우리 선수 짐작(앱의 픽)도 모음 영상을 만드는 동안 함께 한다
            rp = ThreadPoolExecutor(max_workers=1)
            rp_job = rp.submit(self._receive_picks, video, pre)
            res = match_rerender(video, out, res, lambda r: prog("랠리 모음 영상 만드는 중", lo + span * (0.7 + 0.29 * r)))
            self.write(job_id, stage="리시브 선수 짐작 중")
            picks = rp_job.result()
            rp.shutdown()
            if picks is not None:
                res["receive_picks"] = picks
            if ng is not None:
                self.write(job_id, stage="노게임 신호 확인 중")
                found = ng_job.result()
                ng.shutdown()
                marks = {r["id"]: r["no_game"] for r in ng_rallies if r.get("no_game") is not None}
                for r in res["rallies"]:
                    if r["id"] in marks:
                        r["no_game"] = marks[r["id"]]
                if found:
                    res["referee"] = {**res["referee"], "no_games": found}
            self.save_match(job_id, res)
            self.write(job_id, state="done", stage="완료", progress=1.0, finished=time.time())
            self.trim_match_inputs(keep=job_id)
            return True                  # 원본은 점수 수정 후 다시 만들기용으로 잠시 보관
        self._safe(job_id, video, step)

    def save_match(self, job_id: str, res: dict):
        out = self.dir(job_id) / "out"
        out.mkdir(parents=True, exist_ok=True)
        tmp = out / "report.json.tmp"            # 결과를 보는 중에 반쯤 쓰인 파일을 읽지 않게
        tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(out / "report.json")
        (out / "coach.json").write_text(json.dumps({"kind": "match"}), encoding="utf-8")
        self.save_to_archive(job_id, out)
        local, kept = out / "highlight.mp4", (self.archive / job_id / "highlight.mp4") if self.archive else None
        try:                                                    # 큰 영상은 보관 폴더에서 내려준다(메모리 절약)
            if kept and local.exists() and kept.exists() and kept.stat().st_size == local.stat().st_size:
                local.unlink(missing_ok=True)                   # 보관본이 온전할 때만 지운다
        except OSError:
            traceback.print_exc()

    def load_match(self, job_id: str) -> dict | None:
        # 로컬 폴더가 있어도 report.json이 없을 수 있다(서버가 다시 시작된 뒤 등): 보관본도 본다
        for d in (self.result_dir(job_id), self.dir(job_id) / "out", self.archive / job_id if self.archive else None):
            path = d / "report.json" if d else None
            if not path or not path.exists():
                continue
            try:
                res = json.loads(path.read_text("utf-8"))
            except (OSError, ValueError):        # 보관 폴더 복사 중 등 반쯤 쓰인 파일
                log.warning("bad report.json: job=%s path=%s", job_id, path)
                continue
            if res.get("kind") == "match":
                if "layout" not in res:            # 이 기능 전에 분석한 경기: 세트마다 물을 장면을 지금 정한다
                    try:
                        res["layout"] = layout_groups(res)
                    except Exception:
                        log.exception("layout groups failed: job=%s", job_id)
                return res
        return None

    def edit_rallies(self, job_id: str, op: str, rid: int, at: float | None, settings: dict, overrides: dict) -> dict:
        """붙은 랠리 나누기(split, at초에서) / 앞 랠리와 합치기(merge). 그다음은 점수 수정과 같다."""
        st = self.read(job_id) or {}
        if st.get("state") not in ("done", None):
            raise HTTPException(409, "아직 분석 중이에요. 끝난 뒤에 고쳐 주세요.")
        res = self.load_match(job_id)
        if res is None:
            raise HTTPException(404, MATCH_GONE)
        rallies = res["rallies"]
        idx = next((i for i, r in enumerate(rallies) if r["id"] == rid), None)
        if idx is None:
            raise HTTPException(404, "랠리를 찾을 수 없어요. 새로고침해 주세요.")
        r = rallies[idx]
        ov = dict(overrides)
        if op == "split":
            if at is None or not (r["start"] + 1.0 <= at <= r["end"] - 1.0):
                raise HTTPException(400, "랠리 처음과 끝에서 1초 넘게 떨어진 곳에서 나눠 주세요. 다음 서브 장면에서 멈추고 눌러 주세요.")
            new_id = max([res.get("next_id", 0)] + [x["id"] + 1 for x in rallies])
            res["next_id"] = new_id + 1
            second = split_rally(res, r, at, new_id)
            rallies.insert(idx + 1, second)
            ov.pop(str(rid), None)
            video = next(self.dir(job_id).glob("input.*"), None)
            if video is not None:
                thumb_at(video, second, self.dir(job_id) / "out")
        elif op == "merge":
            if idx == 0:
                raise HTTPException(400, "첫 랠리는 앞 랠리가 없어요.")
            prev = rallies[idx - 1]
            prev["end"] = max(prev["end"], r["end"])
            prev["flights"] = prev.get("flights", 0) + r.get("flights", 0)
            del rallies[idx]
            ov.pop(str(rid), None)
            ov.pop(str(prev["id"]), None)
        else:
            raise HTTPException(400, "알 수 없는 작업입니다.")
        return self.update_match(job_id, settings, ov, res=res) | {"op": op}

    @staticmethod
    def receive_targets(res: dict) -> list[dict]:
        """상대가 서브한 랠리(앱의 픽을 만들 랠리)와 그때 우리 코트."""
        skip = {k for k, v in (res.get("overrides") or {}).items() if v == "skip"}
        by = {r["id"]: r for r in res.get("rallies") or []}
        return [{"id": x["id"], "start": by[x["id"]]["start"], "end": by[x["id"]]["end"], "our": x.get("court") or "near"}
                for x in res.get("score") or [] if x.get("server") == "them" and not x.get("after_end")
                and not x.get("warmup") and str(x["id"]) not in skip and x["id"] in by]

    def _receive_picks(self, video, res: dict) -> dict | None:
        """실패해도 점수·영상에는 영향 없게(앱의 픽만 빠진다)."""
        try:
            return pick_receivers(video, self.receive_targets(res))
        except Exception:                                    # noqa: BLE001
            traceback.print_exc()
            return None

    def make_receive_picks(self, job_id: str) -> dict:
        """이미 분석한 경기에 앱의 픽 만들기(원본이 서버에 남아 있을 때). 다 되면 결과에 붙여 저장."""
        res = self.load_match(job_id)
        if res is None:
            raise HTTPException(404, MATCH_GONE)
        video = next(self.dir(job_id).glob("input.*"), None)
        if video is None:
            raise HTTPException(409, "원본 영상이 서버에 남아 있지 않아 앱의 픽을 만들 수 없어요.")
        if time.time() - (res.get("receive_picks_pending") or 0) < 1800:   # 만드는 중(서버가 다시 시작됐으면 30분 뒤 다시)
            return {"pending": True}
        res["receive_picks_pending"] = time.time()
        self.save_match(job_id, res)

        def step():
            picks = self._receive_picks(video, res)
            cur = self.load_match(job_id) or res
            cur.pop("receive_picks_pending", None)
            if picks is not None:
                cur["receive_picks"] = picks
            self.save_match(job_id, cur)
        self.pick_pool.submit(step)
        return {"pending": True}

    def update_match(self, job_id: str, settings: dict, overrides: dict, res: dict | None = None) -> dict:
        """팀 이름·우리 코트·점수 수정을 저장하고, 원본이 남아 있으면 모음 영상을 다시 만든다."""
        st = self.read(job_id) or {}
        if st.get("kind") == "match" and st.get("state") in ("uploading", "queued", "running") \
                and self.load_match(job_id) is None:
            # 올리는 중·첫 분석 중: 설정만 바꿔 두면 모음 영상을 만들 때 쓴다
            self.write(job_id, match={**(st.get("match") or {}), **settings})
            return {"rerender": False, "pending": True}
        if st.get("state") not in ("done", None):
            raise HTTPException(409, "모음 영상을 만드는 중이에요. 다 만든 뒤에 저장해 주세요."
                                if (self.load_match(job_id) or {}).get("highlight_pending") else "아직 분석 중이에요. 끝난 뒤에 고쳐 주세요.")
        res = res if res is not None else self.load_match(job_id)
        if res is None:
            raise HTTPException(404, MATCH_GONE)
        ids = {str(r["id"]) for r in res["rallies"]}
        ovr = {k: v for k, v in overrides.items() if k in ids}
        # 리시브 기록·명단만 바뀌었으면 점수·모음 영상은 그대로: 저장만 한다
        notes_only = ovr == (res.get("overrides") or {}) and all(
            k in ("roster", "receives") or res["settings"].get(k) == v for k, v in settings.items())
        res["settings"] = {**res["settings"], **settings}
        res["overrides"] = ovr
        if notes_only and not res.get("highlight_pending"):
            self.save_match(job_id, res)
            return {"rerender": False, "notes_only": True}
        score_match(res)
        video = next(self.dir(job_id).glob("input.*"), None)
        if video is None:                # 원본이 지워졌으면 점수만 저장(영상 속 점수판은 그대로)
            res["highlight_stale"] = True
            if self.dir(job_id).exists():
                self.save_match(job_id, res)
            elif self.archive:
                (self.archive / job_id / "report.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
            return {"rerender": False}
        res["highlight_stale"] = False
        self.save_match(job_id, res)
        self.write(job_id, state="queued", stage="대기 중", progress=0.7, created=time.time())

        def step():
            out = self.dir(job_id) / "out"
            prog = self.progress(job_id)
            self.write(job_id, state="running", stage="랠리 모음 영상 다시 만드는 중", progress=0.7)
            new = match_rerender(video, out, res, lambda r: prog("랠리 모음 영상 다시 만드는 중", 0.7 + 0.29 * r))
            self.save_match(job_id, new)
            self.write(job_id, state="done", stage="완료", progress=1.0)
            return True
        self.match_pool.submit(self._safe, job_id, video, step, back={"state": "done", "stage": "완료", "progress": 1.0})
        return {"rerender": True}

    def take_board(self, job_id: str, board_id: str | None) -> Path | None:
        """먼저 올려 둔 점수판 영상을 이 경기 폴더로 옮긴다(board.확장자). 없으면 None."""
        if not board_id or not JOB_ID.match(board_id):
            return None
        mine = next(self.dir(job_id).glob("board.*"), None)
        if mine:
            return mine
        src = next(self.dir(board_id).glob("input.*"), None)
        if src is None:
            return None
        dest = self.dir(job_id) / f"board{src.suffix}"
        shutil.move(str(src), dest)
        # 번호는 남겨 둔다: 분석 중·뒤에 팀 이름을 고칠 때 설정에 이 번호가 그대로 들어 있어도 되게
        self.write(board_id, state="used", used_by=job_id)
        return dest

    def trim_match_inputs(self, keep: str):
        """세트 영상 원본은 최근 몇 개만 남긴다(임시 폴더가 메모리를 쓰는 서버에서 공간 확보)."""
        inputs = []
        for d in self.root.iterdir():
            if not JOB_ID.match(d.name) or d.name == keep:
                continue
            st = self.read(d.name) or {}
            if st.get("kind") == "match" and st.get("state") == "done":
                inputs += [(st.get("finished", 0), f) for f in d.glob("input.*")]
        for _, f in sorted(inputs, reverse=True)[MATCH_KEEP_INPUTS - 1:]:
            f.unlink(missing_ok=True)

    def choose(self, job_id: str, choice: int | None = None, point: tuple[int, float, float] | None = None,
               precise: bool = False, skill: str | None = None):
        st = self.read(job_id)
        if not st or st.get("state") != "choose":
            raise HTTPException(409, "이미 분석 중이거나 끝난 작업입니다.")
        if point is not None:
            f, x, y = point
            if f not in {sc["frame"] for sc in st.get("scenes") or []} or not (0 <= x <= 1 and 0 <= y <= 1):
                raise HTTPException(400, "선수 위치가 올바르지 않습니다.")
            choice = 0
        elif choice is None or not 0 <= choice < len(st.get("candidates") or []):
            raise HTTPException(400, "선수 번호가 올바르지 않습니다.")
        video = next(self.dir(job_id).glob("input.*"), None)
        if video is None:
            raise HTTPException(404, "영상이 지워졌습니다. 다시 올려 주세요.")
        self.write(job_id, state="queued", stage="대기 중", progress=0.86, choice=choice, point=point,
                   error=None, created=time.time(), **({"skill": skill} if skill else {}))
        self.pool.submit(self._safe, job_id, video,
                         lambda: self._finish(job_id, video, choice, chosen_by_user=True, point=point, precise=precise),
                         back={"state": "choose", "stage": "선수 선택", "progress": 0.85})

    def reanalyze(self, job_id: str, skill: str | None = None, focus: float | None = None):
        """끝난 분석을 같은 선수로 다시 한다. skill이 없으면 고정밀 모델로, 있으면 그 기술로(정밀도는 그대로).

        focus: 같은 동작을 여러 번 했을 때 자세히 볼 동작의 영상 시각(초)(정밀도·기술은 그대로)."""
        st = self.read(job_id)
        video = next(self.dir(job_id).glob("input.*"), None)
        if not st or st.get("state") != "done":
            raise HTTPException(409, "분석이 끝난 결과만 다시 분석할 수 있습니다.")
        if video is None or not (self.dir(job_id) / "out" / "detections.pkl").exists():
            raise HTTPException(410, "원본 영상이 지워져서(분석 후 1시간 보관) 다시 분석할 수 없습니다. 영상을 다시 올려 주세요.")
        point = tuple(st["point"]) if st.get("point") else None
        choice = st.get("choice") or 0
        prev = {k: st.get(k) for k in ("precise", "finished", "skill", "moments", "focus")}
        precise = bool(st.get("precise")) if skill or focus is not None else True
        change = {}
        if skill and skill != st.get("skill"):   # 다른 기술로 다시 보면 단계 이름이 달라져 고친 장면·고른 동작은 버린다
            change = {"skill": skill, "moments": None, "focus": None}
        elif focus is not None:
            change = {"focus": round(float(focus), 3)}
        self.write(job_id, state="queued", stage="대기 중", progress=0.86, error=None, created=time.time(), **change)
        # 다시 분석하다 선수를 못 따라가면 기존 결과를 그대로 두고 알려 준다
        self.pool.submit(self._safe, job_id, video,
                         lambda: self._finish(job_id, video, choice, chosen_by_user=True, point=point, precise=precise),
                         back={"state": "done", "stage": "완료", "progress": 1.0, **prev})

    def can_reanalyze(self, job_id: str) -> bool:
        return next(self.dir(job_id).glob("input.*"), None) is not None and \
            (self.dir(job_id) / "out" / "detections.pkl").exists()

    def correct(self, job_id: str, moments):
        """사용자가 고친 장면으로 같은 선수·같은 설정을 다시 분석한다(지표·사진·영상이 그 장면 기준으로)."""
        st = self.read(job_id)
        if not st or st.get("state") != "done":
            raise HTTPException(409, "분석이 끝난 결과만 고칠 수 있습니다.")
        video = next(self.dir(job_id).glob("input.*"), None)
        if video is None or not self.can_reanalyze(job_id):
            raise HTTPException(410, "원본 영상이 지워져서 다시 계산할 수 없습니다.")
        point = tuple(st["point"]) if st.get("point") else None
        choice = st.get("choice") or 0
        prev = {k: st.get(k) for k in ("precise", "finished", "skill", "moments", "focus")}
        self.write(job_id, state="queued", stage="고친 장면으로 다시 계산 중", progress=0.86, error=None,
                   created=time.time(), moments=moments)
        self.pool.submit(self._safe, job_id, video,
                         lambda: self._finish(job_id, video, choice, chosen_by_user=True, point=point,
                                              precise=bool(st.get("precise"))),
                         back={"state": "done", "stage": "완료", "progress": 1.0, **prev})

    def recompute(self, job_id: str, moments) -> bool:
        """원본 영상이 지워진 결과: 보관한 뼈대 좌표로 고친 장면 기준 수치·코칭만 다시 계산한다."""
        out = self.result_dir(job_id)
        report = recompute_report(out, moments)
        if report is None:
            return False
        st = self.read(job_id) or {}
        coach = make_coach(report, out, self.coach, past=st.get("past"))
        (out / "coach.json").write_text(json.dumps(coach, ensure_ascii=False, indent=2), encoding="utf-8")
        if self.archive and out != self.archive / job_id:     # 서버 폴더에서 고쳤으면 보관본도 바꾼다
            dest = self.archive / job_id
            if dest.exists():
                for name in RESULT_FILES:
                    try:
                        shutil.copyfile(out / name, dest / name)
                    except OSError:
                        traceback.print_exc()
        if (self.dir(job_id) / "status.json").exists():
            self.write(job_id, moments=moments)
        return True

    def result_dir(self, job_id: str) -> Path:
        out = self.dir(job_id) / "out"
        if out.exists() or not self.archive:      # 분석 중·선수 선택 중에도 로컬 폴더 사용
            return out
        return self.archive / job_id

    def save_to_archive(self, job_id: str, out: Path):
        """결과(이미지·JSON)를 보관 폴더에 복사. 서버가 꺼져도 다시 볼 수 있다. 실패해도 분석은 성공 처리."""
        if not self.archive:
            return
        try:
            dest = self.archive / job_id
            dest.mkdir(parents=True, exist_ok=True)
        except OSError:
            traceback.print_exc()
            return
        for f in sorted([*out.glob("*.jpg"), *out.glob("*.mp4"), *out.glob(POSE_FILE)]):
            if f.name.endswith(".part.mp4"):
                continue
            for attempt in range(3):         # 큰 영상은 보관 폴더(Cloud Storage) 복사가 가끔 끊긴다 → 다시 시도
                # 다른 이름으로 다 쓴 뒤 바꾼다: 복사가 중간에 끊겨도 반쯤 쓴 영상이 보관본이 되지 않게
                tmp = dest / f"{f.stem}.copying{f.suffix}"
                try:
                    shutil.copyfile(f, tmp)
                    if tmp.stat().st_size != f.stat().st_size:
                        raise OSError(f"보관 복사 크기가 달라요: {f.name}")
                    tmp.replace(dest / f.name)
                    break
                except OSError as e:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                    log.error("archive copy failed (%d/3): job=%s file=%s size=%s err=%s", attempt + 1, job_id,
                              f.name, f.stat().st_size if f.exists() else None, e)
                    time.sleep(1 + attempt * 2)
        for name in RESULT_FILES:            # 영상 복사가 실패해도 결과(점수)는 남긴다
            try:
                shutil.copyfile(out / name, dest / name)
            except OSError:
                traceback.print_exc()

    def cleanup(self):
        jobs = sorted((d for d in self.root.iterdir() if JOB_ID.match(d.name)), key=lambda d: d.stat().st_mtime)
        for d in jobs[:-KEEP_JOBS]:
            st = self.read(d.name) or {}
            if st.get("state") in ("done", "error"):
                shutil.rmtree(d, ignore_errors=True)
        for d in jobs:
            st = self.read(d.name) or {}
            age = time.time() - st.get("updated", 0)
            if st.get("state") == "uploading" and st.get("gcs_name"):
                if time.time() - st.get("created", 0) > DIRECT_TTL:
                    gcs.delete(UPLOAD_BUCKET, st["gcs_name"])
                    shutil.rmtree(d, ignore_errors=True)
            elif (st.get("state") == "uploading" and age > UPLOAD_TTL) or (st.get("state") == "choose" and age > CHOOSE_TTL) \
                    or (st.get("kind") == "board" and st.get("state") in ("ready", "used") and age > BOARD_TTL):
                shutil.rmtree(d, ignore_errors=True)
            elif st.get("state") in ("done", "error") and age > (MATCH_TTL if st.get("kind") == "match" else REANALYZE_TTL):
                for f in [*d.glob("input.*"), *d.glob("board.*")]:
                    f.unlink(missing_ok=True)
                (d / "out" / "detections.pkl").unlink(missing_ok=True)
                (d / "out" / "cache.pkl").unlink(missing_ok=True)


def make_coach(report: dict, out_dir: Path, mode: str, past: list | None = None) -> dict:
    """코칭 문장 만들기. mode: claude / template / auto(ANTHROPIC_API_KEY가 있으면 AI 코치, 없으면 무료 템플릿).
    past: 같은 선수·기술의 지난 기록 요약(사용자 기기에서 보냄). AI 코치가 성장·반복 과제를 말할 때 쓴다."""
    if mode == "claude" or (mode == "auto" and os.environ.get("ANTHROPIC_API_KEY")):
        try:
            from .coach import coach_feedback

            return coach_feedback(report, out_dir, past=past).model_dump() | {"source": "claude"}
        except Exception:
            traceback.print_exc()   # AI 코치 실패 시 무료 템플릿으로 대신
    from .template_coach import template_feedback

    return template_feedback(report).model_dump() | {"source": "template"}


def clean_past(past) -> list[dict]:
    """사용자 기기에서 온 지난 기록 요약을 안전한 크기·형식으로 다듬는다(최대 3개)."""
    out = []
    for p in (past if isinstance(past, list) else [])[:3]:
        if not isinstance(p, dict):
            continue
        metrics = []
        for m in (p.get("metrics") or [])[:20]:
            if not isinstance(m, dict):
                continue
            v = m.get("value")
            metrics.append({"key": str(m.get("key", ""))[:40], "name": str(m.get("name", ""))[:40],
                            "value": v if isinstance(v, (int, float)) and not isinstance(v, bool) else None,
                            "unit": str(m.get("unit", ""))[:20], "status": str(m.get("status", ""))[:12]})
        issues = [str(t)[:60] for t in (p.get("issues") or [])[:5]]
        out.append({"date": str(p.get("date", ""))[:20], "metrics": metrics, "issues": issues})
    return out


_DIRECT: list[str] = []


def direct_base() -> str:
    """서버(Cloud Run) 자체 주소. 큰 영상은 Firebase 호스팅을 거치면 구간 응답이 500으로 막혀서
    이 주소로 직접 받는다. VOLLEYCOACH_DIRECT_URL로 정하거나, Cloud Run이면 메타데이터로 알아낸다."""
    if _DIRECT:
        return _DIRECT[0]
    url = os.environ.get("VOLLEYCOACH_DIRECT_URL", "").strip().rstrip("/")
    service = os.environ.get("K_SERVICE")
    if not url and service:
        try:
            import urllib.request
            req = urllib.request.Request("http://metadata.google.internal/computeMetadata/v1/instance/region",
                                         headers={"Metadata-Flavor": "Google"})
            with urllib.request.urlopen(req, timeout=2) as r:
                m = re.fullmatch(r"projects/(\d+)/regions/([a-z0-9-]+)", r.read().decode().strip())
            if m:
                url = f"https://{service}-{m.group(1)}.{m.group(2)}.run.app"
        except Exception as e:                      # 못 알아내면 지금처럼 같은 주소로
            log.warning("direct url unknown: %s", e)
            return ""
    _DIRECT.append(url)
    return url


class AccessGate:
    """접속 코드. 코드를 맞히면 30일짜리 쿠키를 준다. 코드가 바뀌면 기존 쿠키는 무효."""

    def __init__(self, code: str | None):
        self.code = (code or "").strip()
        self.token = hmac.new(self.code.encode(), b"spikecoach-access-v1", hashlib.sha256).hexdigest() if self.code else ""
        self.attempts: dict[str, list[float]] = {}

    @property
    def enabled(self) -> bool:
        return bool(self.code)

    def allowed(self, request: Request) -> bool:
        if not self.enabled:
            return True
        return hmac.compare_digest(request.cookies.get(COOKIE, ""), self.token)

    def sign(self, job_id: str, name: str, exp: int) -> str:
        """영상 직접 주소용 서명(쿠키 없이도 그 영상 하나만 기한까지 볼 수 있게)."""
        key = (self.token or "open").encode()
        return hmac.new(key, f"{job_id}/{name}/{exp}".encode(), hashlib.sha256).hexdigest()[:32]

    def check(self, request: Request):
        if not self.allowed(request):
            raise HTTPException(401, "접속 코드가 필요합니다.")

    def too_many(self, ip: str) -> bool:
        now = time.time()
        recent = [t for t in self.attempts.get(ip, []) if now - t < 60]
        recent.append(now)
        self.attempts[ip] = recent[-20:]
        return len(recent) > 10        # 1분에 10번 넘게 틀리면 잠시 막음


def create_app(data_dir: Path = DATA_DIR, coach: str = "template", access_code: str | None = None,
               archive_dir: Path | str | None = None, admin_code: str | None = None) -> FastAPI:
    app = FastAPI(title="newstep 배구 코치")
    archive_dir = archive_dir if archive_dir is not None else os.environ.get("VOLLEYCOACH_ARCHIVE_DIR")
    jobs = Jobs(Path(data_dir) / "jobs", coach, Path(archive_dir) if archive_dir else None)
    gate = AccessGate(access_code if access_code is not None else os.environ.get("VOLLEYCOACH_ACCESS_CODE"))
    app.state.jobs = jobs
    # 코치 지식·사용자 평가: 보관 폴더가 있으면 그곳(영구), 없으면 데이터 폴더
    knowledge = Knowledge((jobs.archive / "_knowledge") if jobs.archive else Path(data_dir) / "knowledge")
    app.state.knowledge = knowledge
    # 정답 데이터: 사용자가 결과 화면에서 고친 장면(과 보관에 동의한 영상)
    labels = Labels((jobs.archive / "_labels") if jobs.archive else Path(data_dir) / "labels")
    app.state.labels = labels
    # 공유 링크: 토큰 → 분석 결과. 링크를 아는 사람은 접속 코드 없이 결과만 볼 수 있다
    shares = (jobs.archive / "_shares") if jobs.archive else Path(data_dir) / "shares"
    shares.mkdir(parents=True, exist_ok=True)

    def shared_job(token: str) -> str:
        path = shares / f"{token}.json"
        if not SHARE_TOKEN.match(token) or not path.exists():
            raise HTTPException(404, "공유가 중지됐거나 없는 링크예요.")
        job_id = json.loads(path.read_text("utf-8"))["job_id"]
        if not (jobs.result_dir(job_id) / "report.json").exists():
            raise HTTPException(404, "이 분석 결과는 서버에서 지워졌어요.")
        return job_id
    admin = (admin_code if admin_code is not None else os.environ.get("VOLLEYCOACH_ADMIN_CODE") or "").strip() \
        or gate.code     # 코치 코드를 따로 정하지 않으면 접속 코드와 같다

    def check_admin(request: Request):
        ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "").split(",")[0]
        if not admin:
            return       # 코드가 하나도 없는 개인 PC 실행
        given = request.headers.get("x-coach-code", "").strip()
        if not hmac.compare_digest(given.encode(), admin.encode()):
            if gate.too_many(ip):     # 틀린 시도만 센다
                raise HTTPException(429, "시도가 너무 많습니다. 1분 뒤 다시 해 주세요.")
            raise HTTPException(401, "코치 코드가 맞지 않습니다.")

    def check_id(job_id: str):
        if not JOB_ID.match(job_id):
            raise HTTPException(404, "분석 결과를 찾을 수 없습니다.")

    @app.get("/api/session")
    def session(request: Request):
        return {"needs_code": gate.enabled, "ok": gate.allowed(request), "max_upload_mb": MAX_UPLOAD_MB, "match_max_mb": MATCH_MAX_MB,
                "direct_max_mb": DIRECT_MAX_MB if UPLOAD_BUCKET else 0,
                "archive": bool(jobs.archive)}

    @app.post("/api/login")
    def login(request: Request, response: Response, code: str = Body(..., embed=True)):
        ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "").split(",")[0]
        if gate.too_many(ip):
            raise HTTPException(429, "시도가 너무 많습니다. 1분 뒤 다시 해 주세요.")
        if not gate.enabled:
            return {"ok": True}
        if not hmac.compare_digest(code.strip().encode(), gate.code.encode()):
            raise HTTPException(401, "접속 코드가 맞지 않습니다.")
        https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        response.set_cookie(COOKIE, gate.token, max_age=30 * 86400, httponly=True, samesite="lax", secure=https)
        return {"ok": True}

    def check_skill(skill: str):
        if skill not in SKILLS:
            raise HTTPException(400, "아직 분석할 수 없는 기술입니다.")

    def check_ext(filename: str) -> str:
        ext = Path(filename or "").suffix.lower()
        if ext not in ALLOWED_EXT:
            raise HTTPException(400, "영상 파일(mp4, mov 등)만 올릴 수 있습니다.")
        return ext

    # --- 나눠 올리기: 시작 → 조각들 → 완료 ---
    @app.post("/api/uploads")
    def upload_start(request: Request, filename: str = Body(...), size: int = Body(...),
                     skill: str = Body(DEFAULT_SKILL), start_sec: float = Body(0.0),
                     source_start: float = Body(0.0), number: str = Body(""), past: list = Body([]),
                     kind: str = Body("player"), match: dict = Body({}), stream: bool = Body(False),
                     direct: bool = Body(False)):
        gate.check(request)
        check_skill(skill)
        if kind == "match" and direct:
            return start_direct_upload(request, filename, size, match)
        if kind == "match":
            return start_match_upload(filename, size, match, stream)
        if kind == "board":
            return start_board_upload(filename, size, stream)
        if not (0 <= start_sec <= 6 * 3600 and 0 <= source_start <= 6 * 3600):
            raise HTTPException(400, "구간 시작 시각이 올바르지 않습니다.")
        past = clean_past(past)
        number = (number or "").strip()
        if not re.fullmatch(r"[0-9]{0,2}", number):
            raise HTTPException(400, "등번호는 숫자 1~2자리로 적어 주세요.")
        ext = check_ext(filename)
        if size <= 0:
            raise HTTPException(400, "빈 파일입니다.")
        if size > MAX_UPLOAD_MB * 1024 * 1024:
            raise HTTPException(413, f"영상이 너무 큽니다. {MAX_UPLOAD_MB}MB 이하로 올려 주세요.")
        job_id = uuid.uuid4().hex
        jobs.dir(job_id).mkdir(parents=True)
        (jobs.dir(job_id) / "upload.part").touch()
        jobs.write(job_id, state="uploading", size=size, ext=ext, skill=skill, created=time.time(),
                   start_sec=round(start_sec, 2), clip_start=round(start_sec or source_start, 2),
                   target=(number.lstrip("0") or "0") if number else None, past=past)
        return {"upload_id": job_id, "chunk_size": 4 * 1024 * 1024}   # Firebase Hosting 경유 시 요청당 60초 제한 → 작은 조각

    def clean_points(v) -> list | None:
        """세트별 득점 순서: [["us"|"them", ...], ...](최대 5세트, 세트마다 80점까지). 비었으면 None."""
        if not v:
            return None
        if not isinstance(v, list) or len(v) > 5 or not all(isinstance(x, list) and len(x) <= 80 for x in v):
            raise HTTPException(400, "득점 순서가 올바르지 않습니다.")
        if not all(p in ("us", "them") for x in v for p in x):
            raise HTTPException(400, "득점 순서에는 우리(us)·상대(them)만 적을 수 있어요.")
        v = [list(x) for x in v if x]
        return v or None

    def clean_missed(v) -> dict | None:
        """득점 순서에 맞추다 앱이 못 찾은 득점: {"before"|"after": {랠리 id: ["us"|"them", ...]}}. 비었으면 None."""
        if not v:
            return None
        if not isinstance(v, dict) or set(v) - {"before", "after"}:
            raise HTTPException(400, "못 찾은 득점 정보가 올바르지 않습니다.")
        out = {}
        for k in ("before", "after"):
            d = v.get(k) or {}
            if not isinstance(d, dict) or len(d) > 200:
                raise HTTPException(400, "못 찾은 득점 정보가 올바르지 않습니다.")
            for rid, pts in d.items():
                if not str(rid).isdigit() or not isinstance(pts, list) or not 0 < len(pts) <= 40 \
                        or not all(p in ("us", "them") for p in pts):
                    raise HTTPException(400, "못 찾은 득점 정보가 올바르지 않습니다.")
            out[k] = {str(rid): list(pts) for rid, pts in d.items()}
        return out if any(out.values()) else None

    def clean_finals(v) -> list:
        """세트별 실제 점수: [[우리, 상대] 또는 None, ...](최대 5세트, 0~60점)."""
        if not isinstance(v, list) or not 1 <= len(v) <= 5:
            raise HTTPException(400, "세트 점수가 올바르지 않습니다.")
        out = []
        for f in v:
            if f is None:
                out.append(None)
            elif isinstance(f, list) and len(f) == 2 and all(isinstance(x, int) and 0 <= x <= 60 for x in f):
                out.append(list(f))
            else:
                raise HTTPException(400, "세트 점수는 0~60 사이 숫자 두 개입니다.")
        return out

    def clean_match_settings(m: dict) -> dict:
        m = m if isinstance(m, dict) else {}
        out = {}
        for k in ("us", "them"):
            if k in m:
                name = re.sub(r"[\x00-\x1f]", "", str(m.get(k) or "")).strip()[:20]
                out[k] = name or ("우리팀" if k == "us" else "상대팀")
        if "our_side" in m:
            if m["our_side"] not in ("near", "far"):
                raise HTTPException(400, "우리 팀 코트는 가까운 쪽(near)이나 먼 쪽(far)이어야 합니다.")
            out["our_side"] = m["our_side"]
        if "set_no" in m:
            v = m.get("set_no")
            if v not in (None, "") and not (isinstance(v, int) and 1 <= v <= 5):
                raise HTTPException(400, "세트 번호는 1~5입니다.")
            out["set_no"] = v or None
        if "sets_total" in m:                           # 영상에 든 세트 수(모르면 None)
            v = m.get("sets_total")
            if v not in (None, "") and not (isinstance(v, int) and 1 <= v <= 5):
                raise HTTPException(400, "세트 수는 1~5입니다.")
            out["sets_total"] = v or None
        if "swap_sets" in m:                            # 세트가 바뀔 때 코트를 바꿨는지(None: 바꿨다고 봄·모름)
            v = m.get("swap_sets")
            if v not in (None, True, False):
                raise HTTPException(400, "코트 교대 설정이 올바르지 않습니다.")
            out["swap_sets"] = v
        if "set_starts" in m:                           # 사용자가 고른 '여기부터 새 세트' 랠리 id들
            v = m.get("set_starts") or []
            if not isinstance(v, list) or len(v) > 10 or not all(isinstance(x, int) and 0 <= x < 10000 for x in v):
                raise HTTPException(400, "새 세트 시작 랠리가 올바르지 않습니다.")
            out["set_starts"] = sorted(set(v))
        if "court" in m:                                # 사용자가 누른 코트 네 모서리(화면 비율). 서브 쪽 판정에 쓴다
            v = m.get("court")
            try:
                pts = [[float(x), float(y)] for x, y in v] if v else None
            except (TypeError, ValueError):
                pts = []
            if pts is not None and (len(pts) != 4 or not all(-0.5 <= a <= 1.5 for p in pts for a in p)):
                raise HTTPException(400, "코트 모서리는 화면 안의 네 점이어야 합니다.")
            out["court"] = [[round(x, 4), round(y, 4)] for x, y in pts] if pts else None
        if "court2" in m:                                # 두 번째(반대편) 영상의 코트 네 모서리
            v = m.get("court2")
            try:
                pts = [[float(x), float(y)] for x, y in v] if v else None
            except (TypeError, ValueError):
                pts = []
            if pts is not None and (len(pts) != 4 or not all(-0.5 <= a <= 1.5 for p in pts for a in p)):
                raise HTTPException(400, "코트 모서리는 화면 안의 네 점이어야 합니다.")
            out["court2"] = [[round(x, 4), round(y, 4)] for x, y in pts] if pts else None
        if "board" in m:                                # 점수판 숫자 칸(화면 비율 네모 1~2개)
            v = m.get("board")
            boxes = clean_boxes(v) if v else None
            if v and boxes is None:
                raise HTTPException(400, "점수판 칸이 올바르지 않습니다.")
            out["board"] = boxes
        if "board_sides" in m:                          # 점수판 칸마다 어느 코트 쪽 팀 점수인지(near/far/모름)
            v = m.get("board_sides") or []
            if not isinstance(v, list) or len(v) > 2 or any(x not in ("near", "far", None) for x in v):
                raise HTTPException(400, "점수판 칸의 팀이 올바르지 않습니다.")
            out["board_sides"] = v or None
        if "board_second" in m:                         # 점수판 칸이 두 번째 영상 기준인가(아니면 경기 영상 기준)
            out["board_second"] = bool(m.get("board_second"))
        if "board_video" in m:                          # 먼저 올려 둔 두 번째 영상(반대편 경기 영상·점수판 영상) 번호
            v = m.get("board_video")
            if v:
                bst = jobs.read(v) if isinstance(v, str) and JOB_ID.match(v) else None
                if not bst or bst.get("kind") != "board" or bst.get("state") not in ("ready", "used"):
                    raise HTTPException(400, "점수판 영상을 찾을 수 없어요. 다시 올려 주세요.")
            out["board_video"] = v or None
        if "points" in m:                               # 사용자가 적은 세트별 득점 순서(맞춘 뒤 세트 시작은 이것으로만 정한다)
            out["points"] = clean_points(m.get("points"))
        if "missed" in m:
            out["missed"] = clean_missed(m.get("missed"))
        if "second_serve" in m:                         # 대회 규칙 '서브 실패하면 한 번 더'
            if m["second_serve"] not in (None, True, False):
                raise HTTPException(400, "서브 규칙 설정이 올바르지 않습니다.")
            out["second_serve"] = bool(m["second_serve"])
        if "fit" in m:                                  # 실제 점수 맞추기: {finals: [[우리, 상대] | None], changed: {랠리 id: us/them/skip}}
            v = m.get("fit")
            out["fit"] = None
            if v:
                finals = clean_finals((v or {}).get("finals") if isinstance(v, dict) else None)
                changed = clean_overrides((v or {}).get("changed") or {})
                out["fit"] = {"finals": finals, "changed": changed}
        if "layout_answers" in m:                       # 세트마다 한 장면에 답한 서브 쪽: {물은 랠리 id: near/far}
            v = m.get("layout_answers") or {}
            if not isinstance(v, dict) or len(v) > 10 or not all(
                    str(k).isdigit() and int(k) < 10000 and x in ("near", "far") for k, x in v.items()):
                raise HTTPException(400, "서브 쪽 답이 올바르지 않습니다.")
            out["layout_answers"] = {str(int(k)): x for k, x in v.items()} or None
        if "trim" in m:                                 # 올릴 구간(원본 영상 초). 정보 표시·서버에서 자르기용
            t = m.get("trim")
            try:
                a, b = float(t["start"]), float(t["end"])
            except (TypeError, KeyError, ValueError):
                a = b = None
            out["trim"] = {"start": round(a, 2), "end": round(b, 2)} if a is not None and 0 <= a < b < 86400 else None
        if "roster" in m:                               # 우리 팀 명단 [{no: 등번호, name: 이름}] (리시브 기록용)
            v = m.get("roster") or []
            if not isinstance(v, list) or len(v) > 30:
                raise HTTPException(400, "명단은 30명까지예요.")
            seen, roster = set(), []
            for p in v:
                no = p.get("no") if isinstance(p, dict) else None
                if not isinstance(no, int) or not 0 <= no <= 99:
                    raise HTTPException(400, "등번호는 0~99 숫자예요.")
                if no in seen:
                    continue
                seen.add(no)
                name = re.sub(r"[\x00-\x1f]", "", str(p.get("name") or "")).strip()[:12]
                roster.append({"no": no, "name": name})
            out["roster"] = roster or None
        if "receives" in m:                             # 상대 서브를 처음 받은 선수 {랠리 id: 등번호, -1: 아무도 안 건드림}
            v = m.get("receives") or {}
            if not isinstance(v, dict) or len(v) > 400 or not all(
                    re.fullmatch(r"\d{1,5}", str(k)) and isinstance(x, int) and -1 <= x <= 99 for k, x in v.items()):
                raise HTTPException(400, "리시브 기록이 올바르지 않습니다.")
            out["receives"] = {str(k): x for k, x in v.items()} or None
        return out

    def site_origin(request: Request) -> str | None:
        """브라우저가 저장소로 올릴 수 있게 세션에 적는 사이트 주소(Origin, 없으면 Referer에서)."""
        o = request.headers.get("origin")
        if not o and request.headers.get("referer"):
            u = urllib.parse.urlsplit(request.headers["referer"])
            o = f"{u.scheme}://{u.netloc}" if u.scheme and u.netloc else None
        return o

    def start_direct_upload(request: Request, filename: str, size: int, match: dict):
        """큰 원본: 브라우저가 Cloud Storage로 바로 올리도록 이어 올리기 세션을 열어 준다."""
        if not UPLOAD_BUCKET:
            raise HTTPException(400, "큰 영상 바로 올리기가 설정되지 않았습니다.")
        ext = check_ext(filename)
        if size <= 0:
            raise HTTPException(400, "빈 파일입니다.")
        if size > DIRECT_MAX_MB * 1024 * 1024:
            raise HTTPException(413, f"영상이 너무 큽니다. {DIRECT_MAX_MB // 1000}GB 이하로 올려 주세요.")
        settings = {"us": "우리팀", "them": "상대팀", "our_side": "near", "set_no": None} | clean_match_settings(match)
        job_id = uuid.uuid4().hex
        name = f"uploads/{job_id}{ext}"
        try:
            session = gcs.start_upload(UPLOAD_BUCKET, name, size, site_origin(request))
        except gcs.GcsError as e:
            traceback.print_exc()
            raise HTTPException(502, "저장소에 올릴 준비를 하지 못했습니다. 잠시 후 다시 시도해 주세요.") from e
        jobs.dir(job_id).mkdir(parents=True)
        jobs.write(job_id, state="uploading", size=size, ext=".mp4", kind="match", match=settings,
                   gcs_name=name, gcs_session=session, created=time.time())
        return {"upload_id": job_id, "session": session, "chunk_size": 16 * 1024 * 1024}

    @app.get("/api/uploads/{job_id}/received")
    def upload_received(request: Request, job_id: str):
        """바로 올리기가 끊겼을 때 저장소가 어디까지 받았는지(이어서 올릴 위치)."""
        gate.check(request)
        check_id(job_id)
        st = jobs.read(job_id)
        if not st or st.get("state") != "uploading" or not st.get("gcs_session"):
            raise HTTPException(404, "업로드를 찾을 수 없습니다. 처음부터 다시 올려 주세요.")
        try:
            n = gcs.received(st["gcs_session"], st["size"])
        except gcs.GcsError as e:
            raise HTTPException(502, "저장소에 연결하지 못했습니다.") from e
        if n < 0:
            raise HTTPException(410, "업로드가 만료됐어요. 처음부터 다시 올려 주세요.")
        return {"received": n}

    def start_match_upload(filename: str, size: int, match: dict, stream: bool):
        ext = check_ext(filename)
        limit = MATCH_MAX_MB * 1024 * 1024
        if not stream and size <= 0:
            raise HTTPException(400, "빈 파일입니다.")
        if size > limit:
            raise HTTPException(413, f"영상이 너무 큽니다. {MATCH_MAX_MB}MB 이하로 올려 주세요.")
        settings = {"us": "우리팀", "them": "상대팀", "our_side": "near", "set_no": None} | clean_match_settings(match)
        job_id = uuid.uuid4().hex
        jobs.dir(job_id).mkdir(parents=True)
        (jobs.dir(job_id) / "upload.part").touch()
        # stream: 브라우저가 줄이면서 바로 올리는 경우라 전체 크기를 미리 모른다(완료할 때 확인)
        jobs.write(job_id, state="uploading", size=limit if stream else size, stream=stream, ext=ext, kind="match",
                   match=settings, created=time.time())
        return {"upload_id": job_id, "chunk_size": 4 * 1024 * 1024}

    def start_board_upload(filename: str, size: int, stream: bool):
        """점수판만 찍은 영상: 경기 영상보다 먼저 올려 두고, 경기 영상 설정(board_video)에 이 번호를 적는다."""
        ext = check_ext(filename)
        limit = BOARD_MAX_MB * 1024 * 1024
        if not stream and size <= 0:
            raise HTTPException(400, "빈 파일입니다.")
        if size > limit:
            raise HTTPException(413, f"두 번째 영상이 너무 큽니다. {BOARD_MAX_MB}MB 이하로 올려 주세요.")
        job_id = uuid.uuid4().hex
        jobs.dir(job_id).mkdir(parents=True)
        (jobs.dir(job_id) / "upload.part").touch()
        jobs.write(job_id, state="uploading", size=limit if stream else size, stream=stream, ext=ext, kind="board",
                   created=time.time())
        return {"upload_id": job_id, "chunk_size": 4 * 1024 * 1024}

    @app.put("/api/uploads/{job_id}")
    async def upload_chunk(request: Request, job_id: str, offset: int):
        gate.check(request)
        check_id(job_id)
        st = jobs.read(job_id)
        part = jobs.dir(job_id) / "upload.part"
        if not st or st.get("state") != "uploading" or not part.exists():
            raise HTTPException(404, "업로드를 찾을 수 없습니다. 처음부터 다시 올려 주세요.")
        current = part.stat().st_size
        if offset != current:      # 재시도 등으로 어긋나면 현재 위치를 알려 줘서 이어 올리게 한다
            return JSONResponse({"error": "offset mismatch", "received": current}, status_code=409)
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > CHUNK_MAX:
                raise HTTPException(413, "조각이 너무 큽니다.")
        if current + len(data) > st["size"]:
            raise HTTPException(400, "파일 크기가 맞지 않습니다.")
        with part.open("ab") as f:
            f.write(data)
        jobs.write(job_id, received=current + len(data))
        return {"received": current + len(data)}

    @app.post("/api/uploads/{job_id}/complete")
    def upload_complete(request: Request, job_id: str, size: int | None = Body(None, embed=True),
                        match: dict | None = Body(None, embed=True)):
        gate.check(request)
        check_id(job_id)
        st = jobs.read(job_id)
        part = jobs.dir(job_id) / "upload.part"
        if st and st.get("state") == "uploading" and st.get("gcs_name"):      # 저장소로 바로 올린 경우
            try:
                got = gcs.object_size(UPLOAD_BUCKET, st["gcs_name"])
            except gcs.GcsError as e:
                raise HTTPException(502, "저장소에 연결하지 못했습니다.") from e
            if got != st["size"]:
                raise HTTPException(400, "영상이 끝까지 올라가지 않았습니다. 다시 올려 주세요.")
            if match:
                jobs.write(job_id, match={**(st.get("match") or {}), **clean_match_settings(match)})
            jobs.submit_match(job_id, jobs.dir(job_id) / "input.mp4")
            return {"job_id": job_id}
        if not st or st.get("state") != "uploading" or not part.exists():
            raise HTTPException(404, "업로드를 찾을 수 없습니다. 처음부터 다시 올려 주세요.")
        expect = size if st.get("stream") else st["size"]
        if part.stat().st_size != expect or not expect:
            raise HTTPException(400, "영상이 끝까지 올라가지 않았습니다. 다시 올려 주세요.")
        video = part.rename(jobs.dir(job_id) / f"input{st['ext']}")
        if st.get("kind") == "board":            # 분석은 경기 영상과 함께
            jobs.write(job_id, state="ready", ready=time.time())
            return {"board_id": job_id}
        if st.get("kind") == "match":
            if match:                    # 올리는 동안 적은 팀 이름·코트
                jobs.write(job_id, match={**(st.get("match") or {}), **clean_match_settings(match)})
            jobs.submit_match(job_id, video)
            return {"job_id": job_id}
        jobs.submit(job_id, video, st.get("skill") or DEFAULT_SKILL)
        return {"job_id": job_id}

    # --- 한 번에 올리기 (작은 파일, 테스트·명령줄용) ---
    @app.post("/api/analyze")
    async def analyze(request: Request, video: UploadFile, skill: str = DEFAULT_SKILL):
        gate.check(request)
        check_skill(skill)
        ext = check_ext(video.filename)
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
        jobs.submit(job_id, path, skill)
        return {"job_id": job_id}

    @app.get("/api/jobs/{job_id}")
    def job(request: Request, job_id: str):
        gate.check(request)
        check_id(job_id)
        st = jobs.read(job_id)
        if st is None or st.get("state") == "uploading":
            raise HTTPException(404, "분석 결과를 찾을 수 없습니다.")
        body = {k: st.get(k) for k in ("state", "stage", "progress", "error")}
        body["skill"] = st.get("skill") or DEFAULT_SKILL
        res = jobs.load_match(job_id) if st["state"] == "done" or st.get("kind") == "match" else None
        if st.get("kind") == "match" or res is not None:
            body["kind"] = "match"
            if st["state"] == "queued":
                body["queue_position"] = jobs.queue_position(job_id)
            if res is None:
                body["settings"] = st.get("match") or {}
            if res is not None and res.get("highlight_pending") and not jobs.dir(job_id).exists():
                # 모음 영상을 만들던 중 서버가 다시 시작됐다: 기다려도 안 나오니 '영상 없음'으로 보여 준다
                res = {**res, "highlight_pending": False}
                body["highlight_lost"] = True
            if res is not None:
                body["match"] = res
                body["persistent"] = bool(jobs.archive)
                body["can_rerender"] = next(jobs.dir(job_id).glob("input.*"), None) is not None
                if body["can_rerender"]:
                    body["source_url"] = media_link(job_id, SOURCE_NAME)
                hl = (res.get("highlight") or {}).get("file") or "highlight.mp4"
                if res.get("highlight") and not any(
                        (d / hl).exists() for d in (jobs.result_dir(job_id), jobs.archive / job_id if jobs.archive else None) if d):
                    body["highlight_missing"] = True    # 결과에는 있는데 파일이 없다(서버에서 지워짐 등)
                elif res.get("highlight"):
                    body["highlight_url"] = media_link(job_id, hl, (res.get("highlight") or {}).get("v"))
            return body
        if st["state"] == "done":
            video = next(jobs.dir(job_id).glob("input.*"), None)
            body["can_reanalyze"] = bool(video and (jobs.dir(job_id) / "out" / "detections.pkl").exists())
        if st["state"] == "queued":
            body["queue_position"] = jobs.queue_position(job_id)
        if st["state"] == "choose":
            body["candidates"] = st.get("candidates") or []
            body["scenes"] = st.get("scenes") or []
            body["guess"] = st.get("guess")
            body["wide"] = bool(st.get("wide"))
            body["target"] = st.get("target")
        if st["state"] == "done":
            out = jobs.result_dir(job_id)
            body["report"] = json.loads((out / "report.json").read_text("utf-8"))
            coach_fb = json.loads((out / "coach.json").read_text("utf-8"))
            body["coach"] = knowledge.apply(coach_fb, knowledge.votes_for(job_id))
        return body

    # --- 학습: 결과 카드 평가 ---
    @app.post("/api/jobs/{job_id}/feedback")
    def feedback(request: Request, job_id: str, key: str = Body(...), vote: str = Body(...),
                 reason: str = Body(""), note: str = Body(""), title: str = Body("")):
        gate.check(request)
        check_id(job_id)
        st = jobs.read(job_id)
        if not st or st.get("state") != "done":
            raise HTTPException(404, "분석 결과를 찾을 수 없습니다.")
        try:
            knowledge.vote(job_id, key, vote, reason, note, st.get("skill") or DEFAULT_SKILL, title)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ok": True}

    # --- 정답 데이터: 결과 화면에서 장면 고치기 ---
    @app.post("/api/jobs/{job_id}/moments")
    def moments(request: Request, job_id: str, moments: dict = Body(...), keep_video: bool = Body(False)):
        """moments: {단계 이름: 영상 시각(초) 또는 null(자동 그대로)}. 정답으로 저장하고, 원본 영상이 남아 있으면
        그 장면으로 다시 분석한다. keep_video: 정확도 개선용으로 영상을 보관해도 된다는 사용자 동의."""
        gate.check(request)
        check_id(job_id)
        st = jobs.read(job_id)
        if not st or st.get("state") != "done" or st.get("kind") == "match":
            raise HTTPException(409, "분석이 끝난 결과만 고칠 수 있습니다.")
        try:
            report = json.loads((jobs.result_dir(job_id) / "report.json").read_text("utf-8"))
        except (OSError, ValueError):
            raise HTTPException(404, "분석 결과를 찾을 수 없습니다.")
        fps = float((report.get("video") or {}).get("fps") or 30)
        phases = report.get("phases") or {}
        keys = {p["key"] for p in report.get("phase_order") or []}
        known = [(v["time_sec"], v["frame"]) for v in phases.values() if v and v.get("frame") is not None]
        if not known:
            raise HTTPException(409, "이 결과에는 고칠 장면이 없습니다.")
        start = known[0][0] - known[0][1] / fps                 # 분석 구간이 시작하는 영상 시각
        end = start + float((report.get("video") or {}).get("duration_sec") or 0)
        clean = {}
        for k, t in (moments or {}).items():
            if k not in keys:
                raise HTTPException(400, "알 수 없는 장면입니다.")
            if t is None:
                continue
            try:
                t = float(t)
            except (TypeError, ValueError):
                raise HTTPException(400, "장면 시각이 올바르지 않습니다.")
            if not start - 0.01 <= t <= end + 0.01:
                raise HTTPException(400, "분석 구간 밖의 장면입니다.")
            clean[k] = round(t, 3)
        if not clean:
            raise HTTPException(400, "고친 장면이 없습니다.")
        auto = {k: v["time_sec"] for k, v in phases.items() if k in keys and v and v.get("time_sec") is not None
                and k not in (report.get("corrected") or [])}
        # 같은 동작을 여러 번 했으면 고친 장면은 동작마다 따로 둔다(지금 자세히 보는 동작 구간에 든 것만 합친다)
        sets = moment_sets(st.get("moments"))
        inside = lambda m: any(t is not None and start - 0.01 <= float(t) <= end + 0.01 for t in m.values())
        mine = next((m for m in sets if inside(m)), {})
        merged = {**mine, **clean}
        sets = [m for m in sets if m is not mine] + [merged]
        focus = st.get("focus")
        label_id = job_id if focus is None else f"{job_id}-r{round(float(focus) * 10)}"
        rec = labels.save(label_id, {
            "skill": report.get("skill") or st.get("skill") or DEFAULT_SKILL, "fps": fps, "moments": clean, "auto": auto,
            "view": report.get("view"), "wide": bool(report.get("wide")), "precise": bool(st.get("precise")),
            "point": st.get("point"), "pick": report.get("pick"), "clip_start": report.get("clip_start"),
            "focus": focus, "keep_video": bool(keep_video)})
        video = next(jobs.dir(job_id).glob("input.*"), None)
        kept = bool(keep_video and video is not None)
        if kept:          # 큰 영상은 보관 폴더(Cloud Storage) 복사가 오래 걸려 따로 한다
            threading.Thread(target=labels.keep_video, args=(label_id, video), daemon=True).start()
        again = jobs.can_reanalyze(job_id)
        recomputed = False
        if again:
            jobs.correct(job_id, sets)
        else:             # 원본이 지워졌으면 보관한 뼈대 좌표로 수치만 다시 계산
            try:
                recomputed = jobs.recompute(job_id, sets)
            except Exception:
                traceback.print_exc()
        return {"saved": True, "reanalyzing": again, "recomputed": recomputed, "video_kept": kept,
                "auto": rec.get("auto")}

    @app.get("/api/coach/labels")
    def coach_labels(request: Request):
        """코치 화면: 모은 정답, 단계별 자동 장면 오차, samples.json에 붙여 넣을 항목(영상 보관한 것)."""
        check_admin(request)
        recs = labels.all()
        moments = [r for r in recs if r.get("kind") != "match"]
        matches = []
        for r in (r for r in recs if r.get("kind") == "match"):
            summ = label_summary(r)
            matches.append({"job_id": r["job_id"].removeprefix("match-"), "updated": r.get("updated"),
                            "video": bool(r.get("video")), "line": summ["line"] if summ else None,
                            "eval": summ["eval"] if summ else None})
        return {"count": len(moments), "errors": label_errors(moments), "items": moments[:200],
                "samples": [s for s in map(as_sample, moments) if s], "persistent": bool(jobs.archive),
                "matches": matches[:100], "match_samples": [s for s in map(as_match_sample, recs) if s]}

    # --- 학습: 코치 화면 ---
    @app.get("/api/coach/knowledge")
    def coach_knowledge(request: Request):
        check_admin(request)
        return {"catalog": catalog(), "items": knowledge.load().get("items", {}), "stats": knowledge.stats(),
                "recent": knowledge.feedback()[:100], "reasons": REASONS, "persistent": bool(jobs.archive)}

    @app.post("/api/coach/knowledge")
    def coach_add(request: Request, key: str = Body(...), note: str = Body(""), video_title: str = Body(""),
                  video_url: str = Body("")):
        check_admin(request)
        if not any(i["key"] == key for c in catalog() for i in c["items"]):
            raise HTTPException(400, "알 수 없는 항목입니다.")
        try:
            return knowledge.add(key, note, video_title, video_url)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/coach/knowledge/{key}/{entry_id}")
    def coach_remove(request: Request, key: str, entry_id: str):
        check_admin(request)
        if not knowledge.remove(key, entry_id):
            raise HTTPException(404, "이미 지워졌습니다.")
        return {"ok": True}

    @app.post("/api/jobs/{job_id}/choose")
    def choose(request: Request, job_id: str, candidate: int | None = Body(None), frame: int | None = Body(None),
               x: float | None = Body(None), y: float | None = Body(None), precise: bool = Body(False),
               skill: str | None = Body(None)):
        """후보 번호(candidate, 0부터) 또는 장면 사진에서 누른 위치(frame, x, y 비율)로 선수를 정한다."""
        gate.check(request)
        check_id(job_id)
        if skill is not None:
            check_skill(skill)        # 선수 고르는 화면에서 기술을 바꿀 수 있다
        if frame is not None and x is not None and y is not None:
            jobs.choose(job_id, point=(frame, x, y), precise=precise, skill=skill)
        else:
            jobs.choose(job_id, choice=candidate, precise=precise, skill=skill)
        return {"ok": True}

    @app.post("/api/jobs/{job_id}/reanalyze")
    def reanalyze(request: Request, job_id: str, skill: str | None = Body(None), focus: float | None = Body(None)):
        """skill: 다른 기술로 다시 보기. focus: 여러 번 한 동작 중 이 영상 시각(초)의 동작을 자세히 보기. 둘 다 없으면 고정밀."""
        gate.check(request)
        check_id(job_id)
        if skill is not None:
            check_skill(skill)
        if focus is not None and not (0 <= focus <= 24 * 3600):
            raise HTTPException(400, "동작 시각이 올바르지 않습니다.")
        jobs.reanalyze(job_id, skill, focus)
        return {"ok": True}

    def image_file(job_id: str, name: str):
        if not IMAGE_NAME.match(name):
            raise HTTPException(404)
        path = jobs.result_dir(job_id) / name
        if not path.exists():
            raise HTTPException(404)
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    def media_path(job_id: str, name: str) -> Path:
        """영상 이름(source.mp4 = 경기 원본, 그 밖 = 결과 영상)의 실제 파일 위치."""
        if not MEDIA_NAME.match(name):
            raise HTTPException(404)
        path = jobs.result_dir(job_id) / name
        if name == SOURCE_NAME:                          # 경기 원본(줄인 것): 랠리 사이 심판 신호까지 확인용
            path = next(jobs.dir(job_id).glob("input.*"), None)
            if path is None:
                raise HTTPException(404, "원본 영상이 서버에 남아 있지 않아요.")
        elif not path.exists() and jobs.archive:          # 큰 영상은 보관 폴더에만 있다
            path = jobs.archive / job_id / name
        return path

    clip_locks: dict[str, threading.Lock] = {}

    @app.get("/api/jobs/{job_id}/clip")
    def match_clip(request: Request, job_id: str, src: str, a: float, b: float):
        """원본(source.mp4)이나 모음 영상의 a~b초를 작은 영상으로(리시브 장면 반복 보기). 한 번 만든 건 다시 쓴다."""
        gate.check(request)
        check_id(job_id)
        a, b = round(a, 1), round(b, 1)
        if not (0 <= a < b <= 86400 and b - a <= 20):
            raise HTTPException(400, "구간이 올바르지 않습니다.")
        cache = jobs.root.parent / "clipcache"           # 임시 폴더(메모리)를 아끼려고 최근 CLIP_KEEP개만 남긴다
        out = cache / f"{job_id}_{src.split('.')[0]}_{int(a * 10)}_{int(b * 10)}.mp4"
        with clip_locks.setdefault(out.name, threading.Lock()):     # 같은 장면을 두 번 만들지 않게
            if not out.exists():
                video = media_path(job_id, src)
                if not video.exists():
                    raise HTTPException(404, "영상 파일을 찾지 못했어요.")
                if not clip_between(video, a, b, out):
                    raise HTTPException(500, "장면 영상을 만들지 못했어요.")
                old = sorted(cache.glob("*.mp4"), key=lambda f: f.stat().st_mtime)[:-CLIP_KEEP]
                for f in old:
                    f.unlink(missing_ok=True)
        clip_locks.pop(out.name, None)
        return FileResponse(out, media_type="video/mp4", headers={"Cache-Control": "private, max-age=86400"})

    def media_file(job_id: str, name: str, download: bool = False, v: str = "", rng: str | None = None):
        """슬로우 영상(mp4). 구간 요청(Range)을 지원해 원하는 장면으로 바로 이동할 수 있다."""
        path = media_path(job_id, name)
        if not path.exists() or path.stat().st_size == 0:
            log.warning("media missing: job=%s name=%s local=%s archive=%s", job_id, name,
                        (jobs.result_dir(job_id) / name).exists(),
                        bool(jobs.archive and (jobs.archive / job_id / name).exists()))
            raise HTTPException(404, "영상 파일을 찾지 못했어요.")
        size = path.stat().st_size
        # 구간 요청: 한 번에 MEDIA_CHUNK까지만 보낸다. Firebase Hosting·Cloud Run은 한 응답이 약 32MB를 넘으면
        # 끊기므로, 큰 모음 영상도 영상 플레이어·저장하기가 여러 번에 나눠 받게 한다.
        m_ = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", rng or "")
        if m_ and (m_.group(1) or m_.group(2)):
            if m_.group(1):
                a = int(m_.group(1))
                b = int(m_.group(2)) if m_.group(2) else size - 1
            else:                                        # bytes=-N: 끝에서 N바이트
                a, b = max(0, size - int(m_.group(2))), size - 1
            if a >= size:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            b = min(b, size - 1, a + MEDIA_CHUNK - 1)
            with open(path, "rb") as f:
                f.seek(a)
                data = f.read(b - a + 1)
            return Response(data, status_code=206, media_type="video/mp4", headers={
                "Content-Range": f"bytes {a}-{b}/{size}", "Accept-Ranges": "bytes",
                "Cache-Control": "private, max-age=86400" if v else "private, no-cache"})
        if download:                                     # 파일로 저장: 팀 이름으로 파일 이름
            m = jobs.load_match(job_id) or {}
            st_ = m.get("settings") or {}
            label = re.sub(r'[\\/:*?"<>|\s]+', "_", f"{st_.get('us', '우리팀')}_vs_{st_.get('them', '상대팀')}"
                           + (f"_{st_['set_no']}세트" if st_.get("set_no") else ""))
            return FileResponse(path, media_type="video/mp4", filename=f"{label}.mp4",
                                headers={"Cache-Control": "private, max-age=3600"})
        # 모음 영상은 점수를 고칠 때마다 같은 이름으로 다시 만든다 → 주소에 v가 없으면 매번 새로 확인
        cache = "private, max-age=86400" if v else "private, no-cache"
        return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": cache})

    @app.post("/api/jobs/{job_id}/receive-picks")
    def match_receive_picks(request: Request, job_id: str):
        """이미 분석한 경기에 '앱의 픽'(리시브 선수 짐작) 만들기. 몇 분 걸리고, 끝나면 결과에 붙는다."""
        gate.check(request)
        check_id(job_id)
        return jobs.make_receive_picks(job_id)

    @app.get("/api/jobs/{job_id}/frame")
    def match_frame(request: Request, job_id: str, t: float):
        """경기 원본의 t초 장면 사진(리시브 확인용). 한 번 만든 사진은 저장해 두고 다시 쓴다."""
        gate.check(request)
        check_id(job_id)
        if not 0 <= t < 86400:
            raise HTTPException(400, "시각이 올바르지 않습니다.")
        out = jobs.result_dir(job_id) / f"frame_{int(round(t * 10))}.jpg"
        if not out.exists():
            video = next(jobs.dir(job_id).glob("input.*"), None)
            if video is None:
                raise HTTPException(404, "원본 영상이 서버에 남아 있지 않아요.")
            if not frame_at(video, t, out):
                raise HTTPException(404, "그 시각의 장면을 읽지 못했어요.")
        return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/api/jobs/{job_id}/images/{name}")
    def image(request: Request, job_id: str, name: str):
        gate.check(request)
        check_id(job_id)
        return image_file(job_id, name)

    @app.get("/api/jobs/{job_id}/media/{name}/check")
    def media_check(request: Request, job_id: str, name: str):
        """영상이 안 나올 때 원인 찾기: 서버 파일 크기·손상 여부, 구간 요청(Range)이 서버까지 왔는지."""
        gate.check(request)
        check_id(job_id)
        if not MEDIA_NAME.match(name):
            raise HTTPException(404)
        out = {"range_seen": request.headers.get("range"), "where": None}
        for where, path in (("local", jobs.result_dir(job_id) / name),
                            ("archive", jobs.archive / job_id / name if jobs.archive else None)):
            if path is not None and path.exists():
                out.update(where=where, size=path.stat().st_size)
                break
        else:
            return out
        try:
            import cv2
            cap = cv2.VideoCapture(str(path))
            n, fps = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), cap.get(cv2.CAP_PROP_FPS) or 0
            out.update(frames=n, duration=round(n / fps, 1) if fps else None, first_ok=bool(cap.read()[0]))
            if n > 2:
                cap.set(cv2.CAP_PROP_POS_FRAMES, n - 2)
                out["last_ok"] = bool(cap.read()[0])
            cap.release()
        except Exception as e:                       # 진단은 실패해도 알려 준다
            out["probe_error"] = str(e)[:200]
        return out

    def media_link(job_id: str, name: str, v=None) -> str:
        """큰 영상을 서버에서 직접 받는 서명된 주소(이틀 동안 유효, 하루 단위로 같아 캐시가 된다)."""
        exp = (int(time.time()) // 86400 + 2) * 86400
        q = urllib.parse.urlencode({"exp": exp, "sig": gate.sign(job_id, name, exp), "v": v or int(time.time())})
        return f"{direct_base()}/api/m/{job_id}/{name}?{q}" if direct_base() else f"api/m/{job_id}/{name}?{q}"

    @app.get("/api/m/{job_id}/{name}")
    def direct_media(request: Request, job_id: str, name: str, exp: int = 0, sig: str = "", v: str = "",
                     download: bool = False):
        check_id(job_id)
        if exp < time.time() or not hmac.compare_digest(sig, gate.sign(job_id, name, exp)):
            raise HTTPException(403, "영상 주소가 만료됐어요. 화면을 새로고침해 주세요.")
        res = media_file(job_id, name, download, v, request.headers.get("range"))
        res.headers["Access-Control-Allow-Origin"] = "*"            # 앱 화면(다른 주소)에서 나눠 받기
        res.headers["Access-Control-Expose-Headers"] = "Content-Range, Content-Length"
        return res

    @app.get("/api/jobs/{job_id}/media/{name}")
    def media(request: Request, job_id: str, name: str, download: bool = False, v: str = ""):
        gate.check(request)
        check_id(job_id)
        return media_file(job_id, name, download, v, request.headers.get("range"))

    def clean_overrides(overrides) -> dict:
        clean = {}
        for k, v in (overrides if isinstance(overrides, dict) else {}).items():
            if not re.fullmatch(r"[0-9]{1,4}", str(k)) or v not in ("us", "them", "skip"):
                raise HTTPException(400, "점수 수정 내용이 올바르지 않습니다.")
            clean[str(k)] = v
        return clean

    def save_match_label(job_id: str, keep_video: bool) -> bool:
        """사용자가 고친 랠리·점수를 경기 정답으로 저장. 영상 보관에 동의했으면 영상도. 보관하면 True."""
        try:
            res = jobs.load_match(job_id)
            if not res or not res.get("auto"):
                return False
            label_id = f"match-{job_id}"
            labels.save(label_id, {"kind": "match", "auto": res["auto"], "truth": truth_from_result(res),
                                   "settings": res.get("settings") or {}, "keep_video": bool(keep_video),
                                   # 리시브: 코치가 고른 답(settings.receives)과 앱의 픽을 함께 남겨 앱의 픽을 고치는 데 쓴다
                                   "receive_picks": res.get("receive_picks")})
            video = next(jobs.dir(job_id).glob("input.*"), None)
            if keep_video and video is not None and not (labels.get(label_id) or {}).get("video"):
                threading.Thread(target=labels.keep_video, args=(label_id, video), daemon=True).start()
                return True
        except Exception:  # noqa: BLE001 — 정답 저장이 실패해도 점수 수정은 저장된다
            traceback.print_exc()
        return False

    @app.post("/api/jobs/{job_id}/match")
    def match_update(request: Request, job_id: str, settings: dict = Body({}), overrides: dict = Body({}),
                     keep_video: bool = Body(False)):
        """경기 분석 고치기: 팀 이름·우리 코트·랠리별 득점 팀(us/them) 또는 랠리 아님(skip).
        고친 결과는 경기 정답으로도 모은다(keep_video: 정확도 개선용 영상 보관 동의)."""
        gate.check(request)
        check_id(job_id)
        out = jobs.update_match(job_id, clean_match_settings(settings), clean_overrides(overrides))
        if (overrides or (settings or {}).get("receives")) and not out.get("pending"):
            out["video_kept"] = save_match_label(job_id, keep_video)
        return out

    @app.post("/api/jobs/{job_id}/fit")
    def match_fit(request: Request, job_id: str, finals: list = Body(...), settings: dict = Body({}),
                  overrides: dict = Body({})):
        """세트별 실제 점수에 맞게 고칠 랠리를 찾아 돌려준다(저장하지 않음: 화면에서 확인한 뒤 저장)."""
        gate.check(request)
        check_id(job_id)
        res = jobs.load_match(job_id)
        if res is None:
            raise HTTPException(404, MATCH_GONE)
        res = {**res, "settings": {**res["settings"], **clean_match_settings(settings)}}
        return fit_finals(with_layout(res), clean_finals(finals), clean_overrides(overrides))

    @app.post("/api/jobs/{job_id}/points")
    def match_points(request: Request, job_id: str, points: list = Body(...), settings: dict = Body({})):
        """세트별 득점 순서에 맞게 랠리마다 득점 팀·랠리 아님·세트 시작을 정해 돌려준다(저장하지 않음)."""
        gate.check(request)
        check_id(job_id)
        res = jobs.load_match(job_id)
        if res is None:
            raise HTTPException(404, MATCH_GONE)
        pts = clean_points(points)
        if not pts:
            raise HTTPException(400, "득점을 한 개 이상 적어 주세요.")
        st = {**res["settings"], **clean_match_settings(settings)}
        st.pop("points", None)
        st.pop("missed", None)
        return align_points(with_layout({**res, "settings": st}), pts)

    @app.post("/api/jobs/{job_id}/rallies")
    def match_rallies(request: Request, job_id: str, op: str = Body(...), rally: int = Body(...),
                      at: float | None = Body(None), settings: dict = Body({}), overrides: dict = Body({}),
                      keep_video: bool = Body(False)):
        """붙은 랠리 나누기(op=split, at=원본 영상 초) / 앞 랠리와 합치기(op=merge). 고치던 점수도 함께 저장."""
        gate.check(request)
        check_id(job_id)
        out = jobs.edit_rallies(job_id, op, rally, at, clean_match_settings(settings), clean_overrides(overrides))
        out["video_kept"] = save_match_label(job_id, keep_video)
        return out

    # --- 결과 공유 ---
    @app.delete("/api/jobs/{job_id}")
    def delete_job(request: Request, job_id: str):
        """사용자가 고른 기록 지우기: 서버의 영상·결과·보관본·공유 링크를 모두 지운다."""
        gate.check(request)
        check_id(job_id)
        st = jobs.read(job_id)
        if st and st.get("state") in ("queued", "running"):
            raise HTTPException(409, "분석 중인 영상은 끝난 뒤에 지울 수 있어요.")
        found = False
        for d in [jobs.dir(job_id), jobs.archive / job_id if jobs.archive else None]:
            if d and d.exists():
                shutil.rmtree(d, ignore_errors=True)
                found = True
        mine = shares / f"{job_id}.token"
        if mine.exists():
            (shares / f"{mine.read_text('utf-8').strip()}.json").unlink(missing_ok=True)
            mine.unlink()
        if not found:
            raise HTTPException(404, "이미 지워졌거나 없는 기록이에요.")
        return {"ok": True}

    @app.post("/api/jobs/{job_id}/share")
    def share(request: Request, job_id: str):
        gate.check(request)
        check_id(job_id)
        if not (jobs.result_dir(job_id) / "report.json").exists():
            raise HTTPException(404, "분석 결과를 찾을 수 없습니다.")
        mine = shares / f"{job_id}.token"
        if mine.exists():                  # 같은 결과는 같은 링크
            return {"token": mine.read_text("utf-8").strip(), "persistent": bool(jobs.archive)}
        token = secrets.token_urlsafe(18)
        (shares / f"{token}.json").write_text(json.dumps({"job_id": job_id, "at": time.time()}), "utf-8")
        mine.write_text(token, "utf-8")
        return {"token": token, "persistent": bool(jobs.archive)}

    @app.delete("/api/jobs/{job_id}/share")
    def unshare(request: Request, job_id: str):
        gate.check(request)
        check_id(job_id)
        mine = shares / f"{job_id}.token"
        if mine.exists():
            (shares / f"{mine.read_text('utf-8').strip()}.json").unlink(missing_ok=True)
            mine.unlink()
        return {"ok": True}

    @app.get("/api/shared/{token}")
    def shared(token: str):
        job_id = shared_job(token)
        out = jobs.result_dir(job_id)
        coach_fb = json.loads((out / "coach.json").read_text("utf-8"))
        return {"report": json.loads((out / "report.json").read_text("utf-8")), "coach": knowledge.apply(coach_fb)}

    @app.get("/api/shared/{token}/images/{name}")
    def shared_image(token: str, name: str):
        return image_file(shared_job(token), name)

    @app.get("/api/shared/{token}/media/{name}")
    def shared_media(request: Request, token: str, name: str, v: str = ""):
        if name == SOURCE_NAME:                  # 공유 링크로는 경기 원본 전체를 보여 주지 않는다
            raise HTTPException(404)
        return media_file(shared_job(token), name, v=v, rng=request.headers.get("range"))

    @app.exception_handler(HTTPException)
    async def http_error(_, exc: HTTPException):
        return JSONResponse({"error": exc.detail or "요청을 처리할 수 없습니다."}, status_code=exc.status_code)

    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


def main():
    import uvicorn

    ap = argparse.ArgumentParser(description="newstep 배구 코치 웹 서버")
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0이면 같은 Wi-Fi의 휴대폰에서도 접속 가능")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    ap.add_argument("--coach", choices=["auto", "template", "claude"], default=os.environ.get("VOLLEYCOACH_COACH", "auto"),
                    help="auto: ANTHROPIC_API_KEY가 있으면 AI 코치, 없으면 무료 템플릿")
    args = ap.parse_args()
    from .pose import ensure_model

    ensure_model()
    ensure_model(variant="heavy")
    if os.environ.get("VOLLEYCOACH_ARCHIVE_DIR"):
        print(f"  분석 결과 보관 폴더: {os.environ['VOLLEYCOACH_ARCHIVE_DIR']}")
    if os.environ.get("VOLLEYCOACH_ACCESS_CODE"):
        print("  접속 코드가 설정되어 있습니다.")
    print(f"\n  브라우저에서 http://localhost:{args.port} 를 여세요.")
    print("  휴대폰: 같은 Wi-Fi에서 http://<이 PC의 IP 주소>:%d\n" % args.port)
    uvicorn.run(create_app(coach=args.coach), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
