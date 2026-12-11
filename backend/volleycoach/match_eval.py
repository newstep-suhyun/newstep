"""경기 분석 채점: 자동 결과(match.json)를 랠리별 정답과 비교한다.

정답 한 경기(truth):
  {"sets": [{"no": 1, "final": [우리, 상대]}, ...],
   "rallies": [{"t": 서브 친 시각(초), "side": "near" | "far"(서브한 코트, 카메라 기준),
                "serve": "us" | "them"(서브한 팀), "point": "us" | "them" | null(노게임 등 점수 없음),
                "set": 세트 번호, "note": "..."}, ...],
   "complete": false,  # 랠리를 다 적지 못한 초안이면: 가짜 랠리·점수 흐름은 채점하지 않는다
   "first_serve": 첫 서브 시각(그 전 몸풀기는 랠리가 아님), "not_rallies": [랠리가 아닌 시각(작전 타임·세트 사이 등)]}

자동 결과의 랠리 시작(첫 공 비행 = 서브)과 정답 서브 시각이 MATCH_TOL초 안이면 같은 랠리로 짝짓는다.
보는 것:
- 랠리 찾기: 찾음 / 놓침(정답 랠리가 없거나 '랠리 아님'으로 뺌) / 가짜(정답에 없는 랠리를 셈)
- 서브 쪽: 짝지은 랠리에서 가까운 쪽·먼 쪽이 맞는지
- 득점 팀: 짝지은 랠리에서 누가 점수를 땄는지가 맞는지
- 점수 흐름: 정답 랠리마다 그 뒤 점수가 같은지, 처음 어긋난 곳
- 세트 점수
"""

from __future__ import annotations

MATCH_TOL = 2.5          # 자동 랠리 시작과 정답 서브 시각이 이만큼(초) 안이면 같은 랠리


def pair_times(det: list[float], truth: list[float], tol: float = MATCH_TOL) -> dict[int, int]:
    """시각 목록 둘을 가까운 것부터 하나씩 짝짓는다: {정답 번호: 자동 번호}."""
    cand = sorted((abs(a - b), i, j) for i, a in enumerate(det) for j, b in enumerate(truth) if abs(a - b) <= tol)
    used_d, out = set(), {}
    for _, i, j in cand:
        if i in used_d or j in out:
            continue
        used_d.add(i)
        out[j] = i
    return out


def truth_flow(truth: dict) -> list[tuple[int, int]]:
    """정답 랠리마다 그 랠리 뒤 세트 점수(우리, 상대)."""
    out, cur, us, them = [], None, 0, 0
    for r in truth["rallies"]:
        if r.get("set") != cur:
            cur, us, them = r.get("set"), 0, 0
        if r.get("point") == "us":
            us += 1
        elif r.get("point") == "them":
            them += 1
        out.append((us, them))
    return out


def evaluate(res: dict, truth: dict, tol: float = MATCH_TOL) -> dict:
    """res: 점수까지 센 자동 결과(score_match 뒤). truth: 위 형식의 정답."""
    from .match import with_layout              # 세트마다 답한 서브 쪽을 넣은 랠리로 채점한다
    tol = truth.get("tol") or tol              # 서브 시각을 대략만 아는 정답은 허용 폭을 따로 적어 둔다
    overrides = {str(k): v for k, v in (res.get("overrides") or {}).items()}
    rallies = with_layout(res)["rallies"]
    rows = {s["id"]: s for s in res.get("score") or []}
    skipped = {r["id"] for r in rallies if overrides.get(str(r["id"])) == "skip"}
    T = truth["rallies"]
    pairs = pair_times([r["start"] for r in rallies], [t["t"] for t in T], tol)
    complete = truth.get("complete", True)
    flow = truth_flow(truth) if complete else None

    found, missed, skipped_real, side_bad, point_bad, flow_bad = [], [], [], [], [], []
    for j, t in enumerate(T):
        i = pairs.get(j)
        if i is None:
            missed.append(t["t"])
            continue
        r = rallies[i]
        if r["id"] in skipped:
            skipped_real.append(t["t"])
            continue
        found.append(t["t"])
        if t.get("side") and r.get("serve_side") != t["side"]:
            side_bad.append(t["t"])
        row = rows.get(r["id"]) or {}
        if row.get("warmup"):
            continue
        if t.get("point") in ("us", "them") and row.get("winner") != t["point"]:
            point_bad.append(t["t"])
        if flow and row and tuple(row.get("after") or ()) != flow[j]:
            flow_bad.append(t["t"])
    matched = set(pairs.values())
    extra = [r["start"] for i, r in enumerate(rallies)
             if complete and i not in matched and r["id"] not in skipped
             and not (rows.get(r["id"]) or {}).get("warmup")]
    # 랠리가 아닌데 센 것: 첫 서브 전(몸풀기)·정답이 랠리 아니라고 적은 시각
    counted = [r["start"] for r in rallies if r["id"] in rows and r["id"] not in skipped
               and not rows[r["id"]].get("warmup")]
    first = truth.get("first_serve")
    fake = sorted({t for t in counted if first is not None and t < first - tol}
                  | {t for t in counted for n in truth.get("not_rallies") or [] if abs(t - n) <= tol})
    sets_auto = [s["final"] for s in res.get("sets") or []]
    sets_true = [s["final"] for s in truth.get("sets") or []]
    # 세트별 센 랠리 수 vs 실제 점수 합(노게임이 없으면 같아야 한다): 랠리별 정답이 없어도 볼 수 있다
    per: dict = {}
    for row in rows.values():
        if not row.get("warmup") and row.get("set") is not None:
            per[row["set"]] = per.get(row["set"], 0) + 1
    set_rallies = [[per.get(i + 1, 0), sum(f)] for i, f in enumerate(sets_true)]
    n_points = sum(1 for t in T if t.get("point") in ("us", "them"))
    # 중간 점수(사용자가 '이 시각에 몇 대 몇'이라고 알려 준 것): 그 시각 전까지 센 점수와 비교
    start_of = {r["id"]: r["start"] for r in rallies}
    checks = []
    for c in truth.get("checks") or []:
        got = (0, 0)
        for row in sorted(rows.values(), key=lambda x: start_of.get(x["id"], 0)):
            if row.get("warmup") or row["id"] in skipped or row.get("set") != c["set"]:
                continue
            if start_of.get(row["id"], 1e18) < c["t"] and row.get("after"):
                got = tuple(row["after"])
        checks.append({"t": c["t"], "true": list(c["score"]), "auto": list(got)})
    return {
        "truth": len(T),
        "found": len(found),
        "missed": sorted(missed + skipped_real),
        "skipped_real": sorted(skipped_real),
        "extra": sorted(extra),
        "not_rally_counted": fake,
        "side_ok": len(found) - len(side_bad),
        "side_bad": side_bad,
        "points": n_points,
        "point_bad": point_bad,
        "complete": complete,
        "flow_ok": len(found) - len(flow_bad) if flow else None,
        "first_flow_bad": min(flow_bad) if flow_bad else None,
        "sets_auto": sets_auto,
        "sets_true": sets_true,
        "sets_ok": sets_auto == sets_true,
        "set_rallies": set_rallies,
        "checks": checks,
    }


def _clock(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def summary_line(e: dict) -> str:
    """한 줄 요약(샘플 점검 표)."""
    pct = lambda a, b: f"{100 * a / b:.0f}%" if b else "-"
    if not e.get("complete", True):
        return (f"(초안) 확인한 랠리 {e['found']}/{e['truth']} 찾음 · 서브 쪽 {pct(e['side_ok'], e['found'])} · "
                f"랠리 아닌데 셈 {len(e.get('not_rally_counted') or [])} · "
                f"세트별 센 랠리/점수 합 {' '.join(f'{a}/{b}' for a, b in e.get('set_rallies') or [])} · "
                + "".join(f"{_clock(c['t'])} 점수 {c['auto'][0]}:{c['auto'][1]} (정답 {c['true'][0]}:{c['true'][1]}) · "
                          for c in e.get("checks") or []) +
                f"세트 {e['sets_auto']} (정답 {e['sets_true']})")
    return (f"랠리 {e['found']}/{e['truth']} (놓침 {len(e['missed'])}, 가짜 {len(e['extra'])}) · "
            f"서브 쪽 {pct(e['side_ok'], e['found'])} · 득점 팀 {pct(e['found'] - len(e['point_bad']), e['found'])} · "
            f"점수 흐름 {pct(e['flow_ok'], e['found'])} · 세트 {e['sets_auto']} (정답 {e['sets_true']})")


# --- 앱에서 사용자가 고친 결과 → 정답 ---

FLIP = {"near": "far", "far": "near"}


def auto_snapshot(res: dict) -> dict:
    """처음 자동 결과(점수까지 센 뒤): 나중에 사용자가 고친 결과와 비교해 오차를 센다."""
    return {"rallies": [{k: r.get(k) for k in ("id", "start", "end", "serve_side")} for r in res.get("rallies") or []],
            "score": [{k: s.get(k) for k in ("id", "server", "winner", "after", "set", "warmup")}
                      for s in res.get("score") or []],
            "sets": [{"final": s["final"]} for s in res.get("sets") or []],
            "overrides": dict(res.get("overrides") or {})}


def truth_from_result(res: dict) -> dict:
    """사용자가 고친 결과(점수까지 센 뒤)를 정답 형식으로. 랠리 아님·몸풀기는 빼고,
    서브한 팀은 앞 랠리 득점 팀(세트 첫 랠리는 자동 판정), 서브 쪽은 그때 우리 코트로 정한다."""
    rows = {s["id"]: s for s in res.get("score") or []}
    out, prev_set, prev_win = [], None, None
    for r in res.get("rallies") or []:
        s = rows.get(r["id"])
        if not s or s.get("warmup"):
            continue
        serve = prev_win if s.get("set") == prev_set and prev_win in ("us", "them") else s.get("server")
        item = {"t": round(float(r["start"]), 2), "set": s.get("set"), "serve": serve, "point": s.get("winner")}
        if serve in ("us", "them") and s.get("court") in FLIP:
            item["side"] = s["court"] if serve == "us" else FLIP[s["court"]]
        out.append(item)
        prev_set, prev_win = s.get("set"), s.get("winner")
    sets = [{"no": i + 1, "final": s["final"]} for i, s in enumerate(res.get("sets") or [])]
    return {"sets": sets, "rallies": out}


def label_summary(rec: dict) -> dict | None:
    """정답 한 건(경기)의 자동 결과 오차: evaluate 결과 + 한 줄 요약."""
    auto, truth = rec.get("auto"), rec.get("truth")
    if not auto or not truth:
        return None
    res = {"rallies": auto.get("rallies") or [], "score": auto.get("score") or [], "sets": auto.get("sets") or [],
           "overrides": auto.get("overrides") or {}}
    e = evaluate(res, truth)
    return {"eval": e, "line": summary_line(e)}


def as_match_sample(rec: dict) -> dict | None:
    """경기 정답 한 건 → samples/matches.json 한 항목(영상을 보관한 것만)."""
    if not rec.get("video") or not rec.get("truth"):
        return None
    st = rec.get("settings") or {}
    keep = ("us", "them", "our_side", "sets_total", "set_no", "swap_sets", "court", "court2", "board", "board_sides")
    return {"id": f"user-{rec['job_id'].removeprefix('match-')[:8]}", "file": rec["video"],
            "desc": "앱에서 사용자가 랠리·점수를 고친 경기 영상", "checked_by": "user",
            "settings": {k: st[k] for k in keep if st.get(k) is not None}, "truth": rec["truth"]}
