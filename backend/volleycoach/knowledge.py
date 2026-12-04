"""코치 지식과 사용자 평가: 프로그램이 계속 나아지게 하는 저장소.

- 코치 지식: 코치가 진단·측정 항목(key)마다 남긴 전문 코멘트와 추천 영상 링크. 이후 모든 분석 결과에 붙는다.
- 사용자 평가: 각 개선점 카드의 👍/👎와 이유. 코치 화면에서 어떤 진단이 자주 틀리는지 보고 규칙과 문장을 고친다.
  같은 진단에 '맞지 않다'는 평가가 많이 쌓이면 결과 화면에 참고용이라는 안내가 자동으로 붙는다.

보관 폴더(VOLLEYCOACH_ARCHIVE_DIR, 예: Cloud Storage)가 있으면 그곳에, 없으면 서버 데이터 폴더에 저장한다.
(서버 데이터 폴더는 Cloud Run이 다시 시작되면 지워질 수 있다.)
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

VIDEO_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}
VOTES = ("up", "down")
REASONS = {
    "wrong": "내 동작과 맞지 않아요",
    "unclear": "설명이 어려워요",
    "helpful": "도움이 됐어요",
    "drill": "훈련이 좋았어요",
    "other": "기타",
}
DOUBT_MIN = 3        # '맞지 않아요'가 이만큼 쌓이고
DOUBT_RATIO = 2      # 👍보다 이 배 이상 많으면 참고용 안내를 붙인다
MAX_TEXT = 500


def skill_of_key(key: str) -> str:
    for prefix, skill in (("serve", "serve"), ("receive", "receive"), ("block", "block"), ("set", "toss")):
        if key.startswith(prefix + "_"):
            return skill
    return "spike"


def catalog() -> list[dict]:
    """코치 화면에서 고를 수 있는 항목: 기술별 원인 진단 + 측정 항목."""
    from .diagnosis import RULES
    from .skills import SKILLS, skill_name
    from .template_coach import LIBRARY

    out = []
    for skill in SKILLS:
        items = [{"key": r.key, "title": r.title, "type": "진단"} for r in RULES if r.skill == skill]
        items += [{"key": k, "title": a.title, "type": "항목"} for k, a in LIBRARY.items() if skill_of_key(k) == skill]
        out.append({"skill": skill, "name": skill_name(skill), "items": items})
    return out


def check_video_url(url: str) -> str:
    url = (url or "").strip()
    p = urlparse(url)
    if p.scheme != "https" or p.hostname not in VIDEO_HOSTS:
        raise ValueError("유튜브 링크(https://www.youtube.com/… 또는 https://youtu.be/…)만 넣을 수 있습니다.")
    return url


class Knowledge:
    def __init__(self, root: Path):
        self.root = Path(root)
        (self.root / "feedback").mkdir(parents=True, exist_ok=True)
        self.path = self.root / "knowledge.json"
        self.lock = threading.Lock()
        self._stats: tuple[float, dict] | None = None

    # ---------- 코치 지식 ----------
    def load(self) -> dict:
        if not self.path.exists():
            return {"items": {}}
        try:
            return json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            return {"items": {}}

    def _save(self, data: dict):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(self.path)

    def add(self, key: str, note: str = "", video_title: str = "", video_url: str = "") -> dict:
        note, video_title = note.strip()[:MAX_TEXT], video_title.strip()[:120]
        if not note and not video_url:
            raise ValueError("코멘트나 영상 링크 중 하나는 넣어 주세요.")
        entry = {"id": uuid.uuid4().hex[:12], "at": time.time()}
        if note:
            entry["note"] = note
        if video_url:
            entry["url"] = check_video_url(video_url)
            entry["title"] = video_title or "코치 추천 영상"
        with self.lock:
            data = self.load()
            data["items"].setdefault(key, []).append(entry)
            self._save(data)
        return entry

    def remove(self, key: str, entry_id: str) -> bool:
        with self.lock:
            data = self.load()
            items = data["items"].get(key, [])
            keep = [e for e in items if e["id"] != entry_id]
            if len(keep) == len(items):
                return False
            data["items"][key] = keep
            self._save(data)
        return True

    # ---------- 사용자 평가 ----------
    def vote(self, job_id: str, key: str, vote: str, reason: str = "", note: str = "", skill: str = "",
             title: str = "") -> None:
        if vote not in VOTES:
            raise ValueError("평가는 up 또는 down이어야 합니다.")
        if reason and reason not in REASONS:
            reason = "other"
        rec = {"at": time.time(), "job_id": job_id, "key": key[:60], "vote": vote, "reason": reason,
               "note": note.strip()[:MAX_TEXT], "skill": skill[:20], "title": title[:80]}
        # 한 평가 = 한 파일 (Cloud Storage 폴더에서도 안전하게 쌓이도록). 같은 카드 재평가는 덮어쓴다.
        name = f"{job_id}-{key[:60]}.json"
        (self.root / "feedback" / name).write_text(json.dumps(rec, ensure_ascii=False), "utf-8")
        self._stats = None

    def feedback(self) -> list[dict]:
        out = []
        for f in (self.root / "feedback").glob("*.json"):
            try:
                out.append(json.loads(f.read_text("utf-8")))
            except (OSError, ValueError):
                continue
        return sorted(out, key=lambda r: r.get("at", 0), reverse=True)

    def stats(self) -> dict:
        """key별 👍/👎·이유 집계. 1분 동안 캐시."""
        if self._stats and time.time() - self._stats[0] < 60:
            return self._stats[1]
        s: dict[str, dict] = {}
        for r in self.feedback():
            e = s.setdefault(r["key"], {"up": 0, "down": 0, "wrong": 0, "reasons": {}, "notes": [], "title": ""})
            e[r["vote"]] += 1
            e["title"] = e["title"] or r.get("title", "")
            if r.get("reason"):
                e["reasons"][r["reason"]] = e["reasons"].get(r["reason"], 0) + 1
                if r["reason"] == "wrong":
                    e["wrong"] += 1
            if r.get("note") and len(e["notes"]) < 20:
                e["notes"].append({"note": r["note"], "vote": r["vote"], "at": r["at"], "job_id": r["job_id"]})
        self._stats = (time.time(), s)
        return s

    # ---------- 결과에 붙이기 ----------
    def apply(self, coach: dict, votes: dict | None = None) -> dict:
        """분석 결과(coach.json)의 개선점마다 코치 코멘트·추천 영상과 평가 기반 안내를 붙인다."""
        items = self.load().get("items", {})
        stats = self.stats()
        for imp in coach.get("improvements", []):
            keys = [k for k in [imp.get("key") or imp.get("related_metric")] + imp.get("covers", []) if k]
            keys = list(dict.fromkeys(keys))
            notes, videos = [], []
            for k in keys:
                for e in items.get(k, []):
                    if e.get("note") and e["note"] not in notes:
                        notes.append(e["note"])
                    if e.get("url") and all(v["url"] != e["url"] for v in videos):
                        videos.append({"title": e["title"], "url": e["url"], "kind": "coach"})
            main = stats.get(keys[0]) if keys else None
            if main and main["wrong"] >= DOUBT_MIN and main["wrong"] >= DOUBT_RATIO * max(1, main["up"]):
                notes.append("다른 영상들에서 이 진단이 '내 동작과 맞지 않다'는 평가가 많았어요. 참고로 보고, 영상과 직접 비교해 보세요.")
            imp["coach_notes"] = notes + [n for n in imp.get("coach_notes", []) if n not in notes]
            imp["videos"] = videos + [v for v in imp.get("videos", []) if v.get("kind") != "coach"]
            if votes and imp.get("key") in votes:
                imp["my_vote"] = votes[imp["key"]]
        return coach

    def votes_for(self, job_id: str) -> dict:
        out = {}
        for f in (self.root / "feedback").glob(f"{job_id}-*.json"):
            try:
                r = json.loads(f.read_text("utf-8"))
                out[r["key"]] = r["vote"]
            except (OSError, ValueError, KeyError):
                continue
        return out
