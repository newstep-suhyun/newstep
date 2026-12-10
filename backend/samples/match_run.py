"""경기 영상 샘플 점검: matches.json의 정답대로 경기 분석을 돌려 랠리 찾기·서브 쪽·득점 팀·점수를 채점한다.

    python samples/match_run.py --videos 영상폴더 [--only 이름] [--cache 폴더] [--fit] [--reuse] [--save] [--out 결과.md]

- 공·호루라기 찾기(가장 오래 걸림)는 --cache 폴더에 영상별로 저장해 두고 다음부터 다시 쓴다.
  공 찾기 자체를 고쳤으면 --rescan으로 새로 찾는다.
- --fit: 실제 세트 점수를 알려 준 경우('실제 점수 알려 주기')도 채점한다(고친 랠리 수, 남은 오류).
- baseline: matches_baseline.json(마지막 --save)과 비교해 좋아짐·나빠짐을 표시한다.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from volleycoach import match as M
from volleycoach.match_eval import evaluate, summary_line

BASELINE = HERE / "matches_baseline.json"


def run_one(video: Path, sample: dict, cache: Path, rescan: bool, fit: bool, reuse: bool = False) -> dict:
    out = Path(tempfile.mkdtemp(prefix="vc-match-"))
    key = cache / f"{sample['id']}.scan.json"
    saved = cache / f"{sample['id']}.match.json"
    first = cache / f"{sample['id']}.auto.json"          # 점수 매기기 전 결과(--reuse 때 그대로 다시 씀)
    if rescan:
        key.unlink(missing_ok=True)
    t0 = time.time()
    try:
        if reuse and first.exists():             # 점수 매기기만 다시(랠리 찾기·서브 쪽은 지난 실행 그대로)
            res = json.loads(first.read_text("utf-8"))
            res["settings"] = {**(res.get("settings") or {}),             # 샘플 설정을 고쳤으면 그것으로 점수를 다시 매긴다
                               **{k: v for k, v in sample["settings"].items() if k in ("our_side", "set_no", "sets_total", "swap_sets", "set_starts")}}
            M.drop_unheard(res)                  # 예전에 저장한 결과에도 같은 뒤처리(이미 했으면 그대로)
            M.trim_set_ends(res)                 # 예전에 저장한 결과에도 세트 끝 맞추기(이미 했으면 그대로)
        else:
            res = M.analyze_match(video, out, dict(sample["settings"]), scan_cache=key)
            first.write_text(json.dumps(res, ensure_ascii=False), "utf-8")
        M.score_match(res)
        row = {"auto": evaluate(res, sample["truth"])}
        if fit:
            finals = [s["final"] for s in sample["truth"]["sets"]]
            got = M.fit_finals(res, finals)
            res["overrides"] = got["overrides"]
            M.score_match(res)
            row["fit"] = evaluate(res, sample["truth"]) | {"changed": len(got.get("changed") or [])}
        saved.write_text(json.dumps(res, ensure_ascii=False), "utf-8")
    except Exception as e:  # noqa: BLE001 — 한 경기가 실패해도 나머지는 점검
        traceback.print_exc()
        row = {"error": f"{type(e).__name__}: {e}"}
    finally:
        shutil.rmtree(out, ignore_errors=True)
    row["seconds"] = round(time.time() - t0, 1)
    return row


def set_miss(e: dict) -> int:
    """세트마다 '점수로 센 랠리 수'와 '실제 점수 합'이 어긋난 크기(작을수록 좋다)."""
    if e.get("set_rallies"):
        return sum(abs(a - b) for a, b in e["set_rallies"])
    return sum(abs(x - y) for sa, st in zip(e.get("sets_auto") or [], e.get("sets_true") or []) for x, y in zip(sa, st))


def compare(prev: dict | None, now: dict) -> str:
    if not prev or "auto" not in prev or "auto" not in now:
        return ""
    a, b = prev["auto"], now["auto"]
    up = [(b["found"], a["found"]), (len(a["extra"]), len(b["extra"])), (b["side_ok"], a["side_ok"]),
          (len(a["point_bad"]), len(b["point_bad"])), (b["flow_ok"] or 0, a["flow_ok"] or 0),
          (set_miss(a), set_miss(b))]
    if "fit" in prev and "fit" in now:          # 실제 점수를 알려 준 뒤 세트 점수가 맞는지
        up.append((bool(now["fit"].get("sets_ok")), bool(prev["fit"].get("sets_ok"))))
    better = sum(x > y for x, y in up)
    worse = sum(x < y for x, y in up)
    return "좋아짐" if better and not worse else "나빠짐" if worse and not better else "섞임" if worse else "같음"


def clock(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--videos", default=str(HERE / "videos"))
    ap.add_argument("--list", default=str(HERE / "matches.json"))
    ap.add_argument("--only", default="")
    ap.add_argument("--cache", default=str(HERE / ".match_cache"))
    ap.add_argument("--rescan", action="store_true", help="공·호루라기를 새로 찾는다")
    ap.add_argument("--reuse", action="store_true", help="지난 실행의 랠리로 점수 매기기만 다시 한다(빠름)")
    ap.add_argument("--fit", action="store_true", help="실제 세트 점수를 알려 준 경우도 채점")
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    samples = json.loads(Path(args.list).read_text("utf-8"))["samples"]
    cache = Path(args.cache)
    cache.mkdir(parents=True, exist_ok=True)
    prev = json.loads(BASELINE.read_text("utf-8")) if BASELINE.exists() else {}
    results, lines = {}, ["| 경기 | 자동 결과 | 기준 대비 |", "|---|---|---|"]
    detail = []
    for s in samples:
        if args.only and args.only not in s["id"]:
            continue
        video = Path(args.videos) / s["file"]
        if not video.exists():
            lines.append(f"| {s['id']} | 영상 없음 ({s['file']}) | |")
            continue
        print(f"… {s['id']}", file=sys.stderr)
        r = run_one(video, s, cache, args.rescan, args.fit, args.reuse)
        results[s["id"]] = r
        if "error" in r:
            lines.append(f"| {s['id']} | ⚠️ {r['error']} | |")
            continue
        tag = "" if s.get("checked_by") == "user" else " (정답 확인 필요)"
        lines.append(f"| {s['id']}{tag} | {summary_line(r['auto'])} | {compare(prev.get(s['id']), r)} |")
        if "fit" in r:
            f = r["fit"]
            lines.append(f"| ↳ 실제 점수 알려 준 뒤 | 고친 랠리 {f['changed']}개 · {summary_line(f)} | |")
        e = r["auto"]
        detail.append(f"\n**{s['id']}** ({r['seconds']}초)")
        for name, key in (("놓친 랠리", "missed"), ("가짜 랠리", "extra"), ("서브 쪽 틀림", "side_bad"),
                          ("득점 팀 틀림", "point_bad"), ("랠리 아닌데 셈", "not_rally_counted")):
            if e.get(key):
                detail.append(f"- {name} {len(e[key])}: " + ", ".join(clock(t) for t in e[key]))
        if e["first_flow_bad"] is not None:
            detail.append(f"- 점수 흐름이 처음 어긋난 곳: {clock(e['first_flow_bad'])}")
    text = "\n".join(lines + detail)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", "utf-8")
    if args.save:
        BASELINE.write_text(json.dumps({**prev, **results}, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
