"""샘플 영상 점검: 정답을 아는 영상들을 분석해 맞았는지 표로 보여 주고, 기준 결과와 비교한다.

    python samples/run.py --videos 영상폴더            # 모두 점검
    python samples/run.py --videos 영상폴더 --only toss  # 이름에 toss가 든 샘플만
    python samples/run.py --videos 영상폴더 --save       # 이번 결과를 기준(baseline.json)으로 저장
    python samples/run.py --videos 영상폴더 --extra user-samples.json   # 앱에서 사용자가 고친 정답도 함께
                                                       # (코치 화면 '샘플 점검 항목 내려받기', 영상은 _labels/videos)

영상은 저장소에 넣지 않는다(개인 영상). samples.json에 파일 이름과 정답만 적는다.
각 샘플:
  file   영상 파일 이름(영상 폴더 기준)
  skill  기술(spike/toss/serve/receive/block). kind가 "smoke"면 분석이 끝나는지만 본다
  pick   분석할 선수: 그 시각(t, 초)에 그 선수 몸 가운데 위치(x, y: 화면 너비·높이 비율)
  tap    pick 대신 '직접 지정하기'로 고른 선수(같은 형식). precise: 고정밀 모드로 분석
  events 정답 장면: {"contact": [시각, 허용 오차]} (report의 phases 이름)
  track  같은 선수를 끝까지 따라갔나: [{"t": 시각, "x": .., "y": ..}] — 그 시각 몸 가운데가 근처(r, 화면 높이 비율)
  checked_by  정답을 누가 확인했나(user: 사용자, claude: 장면을 보고 Claude가 정함 → 사용자 확인 필요)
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

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from volleycoach import report as R
from volleycoach.pose import LM, rank_candidates

CORE = [LM["l_shoulder"], LM["r_shoulder"], LM["l_hip"], LM["r_hip"]]


def body_center(pts: np.ndarray) -> np.ndarray:
    return pts[CORE].mean(0)


def resolve_pick(out_dir: Path, pick: dict) -> int:
    """pick(시각·위치)에 가장 가까운 후보 번호. 앱에서 사용자가 그 선수 사진을 고르는 것과 같다."""
    import pickle
    with (out_dir / "detections.pkl").open("rb") as f:
        saved = pickle.load(f)
    fps, (w, h) = saved["fps"], saved["size"]
    target = np.array([pick["x"] * w, pick["y"] * h])
    f0 = int(round(pick["t"] * fps))
    best = None
    if saved.get("wide") is not None:
        for k, c in enumerate(saved["wide"]):
            boxes = c.get("track") or {c["frame"]: None}
            fr = min(boxes, key=lambda q: abs(int(q) - f0))
            b = boxes[fr]
            pos = (np.array([b[0] + b[2] / 2, b[1] + b[3] / 2]) if b is not None
                   else np.array([c["x"] * w, c["y"] * h]))
            d = np.linalg.norm(pos - target) / h + abs(int(fr) - f0) / fps
            if best is None or d < best[0]:
                best = (d, k)
    else:
        cands = rank_candidates(saved["detections"], fps, w, h, saved.get("touches"), saved.get("numbers"),
                                saved.get("target"))
        for k, c in enumerate(cands):
            fr = min(c["track"], key=lambda q: abs(q - f0))
            d = np.linalg.norm(body_center(c["track"][fr][0]) - target) / h + abs(fr - f0) / fps
            if best is None or d < best[0]:
                best = (d, k)
    if best is None:
        raise ValueError("후보 선수가 없어요")
    return best[1]


def run_one(video: Path, sample: dict) -> dict:
    out = Path(tempfile.mkdtemp(prefix="vc-sample-"))
    seen = {}
    orig = R._finish_report

    def spy(seq, *a, **k):                      # 분석한 자세 시퀀스를 잡아 둔다(같은 선수인지 보려고)
        seen["seq"] = seq
        return orig(seq, *a, **k)
    R._finish_report = spy
    t0 = time.time()
    try:
        found = R.find_players(video, out)
        res = {"wide": bool(found.get("wide"))}
        point = None
        if sample.get("kind") == "smoke":
            choice = 0
        elif sample.get("tap"):                  # 앱의 '직접 지정하기': 그 시각 장면에서 선수 몸을 누름
            import pickle
            with (out / "detections.pkl").open("rb") as f:
                fps = pickle.load(f)["fps"]
            tap = sample["tap"]
            choice, point = 0, (int(round(tap["t"] * fps)), tap["x"], tap["y"])
        else:
            choice = resolve_pick(out, sample["pick"])
        rep = R.analyze_player(video, out, choice=choice, chosen_by_user=True, point=point,
                               precise=bool(sample.get("precise")), skill=sample.get("skill", "spike"),
                               focus=sample.get("focus"))
        res["choice"] = choice
        res["phases"] = {k: v.get("time_sec") for k, v in rep["phases"].items() if v.get("time_sec") is not None}
        res["warnings"] = rep.get("warnings", [])
        seq = seen.get("seq")
        if seq is not None:
            res["span"] = [round(seq.offset / seq.fps, 2), round((seq.offset + len(seq) - 1) / seq.fps, 2)]
            res["track"] = []
            for c in sample.get("track", []):
                i = int(round(c["t"] * seq.fps)) - seq.offset
                if not 0 <= i < len(seq):
                    res["track"].append(None)              # 분석 구간 밖
                    continue
                if not seq.detected[i]:
                    res["track"].append("missing")
                    continue
                p = body_center(seq.points[i])
                res["track"].append([round(float(p[0] / seq.width), 3), round(float(p[1] / seq.height), 3)])
    except Exception as e:
        traceback.print_exc()
        res = {"error": f"{type(e).__name__}: {e}"}
    finally:
        R._finish_report = orig
        shutil.rmtree(out, ignore_errors=True)
    res["seconds"] = round(time.time() - t0, 1)
    return res


def grade(sample: dict, res: dict) -> list[dict]:
    """점검 항목마다 {name, ok(True/False/None), detail, err}. err: 정답과 차이(초), 비교용."""
    rows = []
    if "error" in res:
        return [{"name": "분석", "ok": False, "detail": res["error"]}]
    rows.append({"name": "분석", "ok": True, "detail": f"{res['seconds']}초"})
    for name, (t, tol) in sample.get("events", {}).items():
        got = res["phases"].get(name)
        if got is None:
            rows.append({"name": name, "ok": False, "detail": f"못 찾음 (정답 {t})"})
        else:
            err = round(got - t, 2)
            rows.append({"name": name, "ok": abs(err) <= tol, "err": err,
                         "detail": f"{got} (정답 {t} ±{tol}, 차이 {err:+.2f})"})
    for c, got in zip(sample.get("track", []), res.get("track", [])):
        label = f"같은 선수 {c['t']}초"
        if got is None:
            rows.append({"name": label, "ok": None, "detail": "분석 구간 밖"})
        elif got == "missing":
            rows.append({"name": label, "ok": None, "detail": "그 순간 못 찾음(빈칸 메움)"})
        else:
            d = float(np.hypot(got[0] - c["x"], got[1] - c["y"]))
            r = c.get("r", 0.08)
            rows.append({"name": label, "ok": d <= r, "detail": f"위치 차이 {d:.2f} (허용 {r})"})
    return rows


def error_summary(rows_by_sample: dict[str, list[dict]]) -> list[str]:
    """장면별 오차 요약: 평균 절대 오차와 평균 차이(−면 일찍 잡음). 고칠 때마다 이 숫자가 줄어야 한다."""
    by: dict[str, list[float]] = {}
    for rows in rows_by_sample.values():
        for r in rows:
            if "err" in r:
                by.setdefault(r["name"], []).append(r["err"])
    out = []
    for name, errs in sorted(by.items()):
        mae = sum(abs(e) for e in errs) / len(errs)
        bias = sum(errs) / len(errs)
        out.append(f"- {name}: {len(errs)}건 · 평균 오차 {mae:.2f}초 · 평균 차이 {bias:+.2f}초"
                   f"{' (일찍 잡는 편)' if bias < -0.05 else ' (늦게 잡는 편)' if bias > 0.05 else ''}")
    return out


MARK = {True: "✅", False: "❌", None: "➖"}


def compare(prev: dict | None, rows: list[dict]) -> dict[str, str]:
    """기준 결과와 항목별 비교: 좋아짐·나빠짐."""
    if not prev:
        return {}
    old = {r["name"]: r for r in prev.get("rows", [])}
    out = {}
    for r in rows:
        o = old.get(r["name"])
        if o is None:
            continue
        if o.get("ok") is not True and r.get("ok") is True:
            out[r["name"]] = "좋아짐"
        elif o.get("ok") is True and r.get("ok") is not True:
            out[r["name"]] = "나빠짐"
        elif "err" in r and "err" in o and abs(r["err"]) + 0.03 < abs(o["err"]):
            out[r["name"]] = "가까워짐"
        elif "err" in r and "err" in o and abs(r["err"]) > abs(o["err"]) + 0.03:
            out[r["name"]] = "멀어짐"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--videos", default=str(HERE / "videos"), help="영상 폴더")
    ap.add_argument("--only", default="", help="이름에 이 글자가 든 샘플만")
    ap.add_argument("--save", action="store_true", help="이번 결과를 기준으로 저장")
    ap.add_argument("--out", default="", help="결과 표(마크다운)를 이 파일에도 쓰기")
    ap.add_argument("--extra", action="append", default=[], help="추가 샘플 목록(JSON 배열 또는 {samples: [...]})")
    args = ap.parse_args()
    samples = json.loads((HERE / "samples.json").read_text("utf-8"))["samples"]
    for path in args.extra:
        more = json.loads(Path(path).read_text("utf-8"))
        samples += more["samples"] if isinstance(more, dict) else more
    base_path = HERE / "baseline.json"
    baseline = json.loads(base_path.read_text("utf-8")) if base_path.exists() else {}
    results, lines = {}, ["| 샘플 | 항목 | 결과 | 내용 | 기준 대비 |", "|---|---|---|---|---|"]
    total = {True: 0, False: 0, None: 0}
    worse = []
    for s in samples:
        if args.only and args.only not in s["id"]:
            continue
        video = Path(args.videos) / s["file"]
        if not video.exists():
            lines.append(f"| {s['id']} | 영상 | ➖ | 영상 없음: {s['file']} | |")
            continue
        print(f"▶ {s['id']} ({s.get('skill', '')}) 분석 중…", file=sys.stderr, flush=True)
        res = run_one(video, s)
        rows = grade(s, res)
        cmp = compare(baseline.get(s["id"]), rows)
        results[s["id"]] = {"result": res, "rows": rows}
        tag = "" if s.get("checked_by") == "user" else " (정답 확인 필요)"
        for r in rows:
            total[r["ok"]] += 1
            c = cmp.get(r["name"], "")
            if c in ("나빠짐", "멀어짐"):
                worse.append(f"{s['id']} · {r['name']}: {c}")
            lines.append(f"| {s['id']}{tag} | {r['name']} | {MARK[r['ok']]} | {r['detail']} | {c} |")
    lines.append("")
    lines.append(f"맞음 {total[True]} · 틀림 {total[False]} · 판단 못 함 {total[None]}")
    summary = error_summary({k: v["rows"] for k, v in results.items()})
    if summary:
        lines += ["", "장면 오차(정답과 차이):"] + summary
    if worse:
        lines.append("")
        lines.append("⚠️ 기준보다 나빠진 항목:")
        lines += [f"- {w}" for w in worse]
    text = "\n".join(lines)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", "utf-8")
    if args.save:
        baseline.update(results)
        base_path.write_text(json.dumps(baseline, ensure_ascii=False, indent=1), "utf-8")
        print(f"\n기준 결과 저장: {base_path}", file=sys.stderr)
    return 1 if worse else 0


if __name__ == "__main__":
    sys.exit(main())
