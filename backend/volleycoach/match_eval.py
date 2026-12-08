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
    overrides = {str(k): v for k, v in (res.get("overrides") or {}).items()}
    rallies = res["rallies"]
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
    counted = [r["start"] for r in rallies if r["id"] not in skipped and not (rows.get(r["id"]) or {}).get("warmup")]
    first = truth.get("first_serve")
    fake = sorted({t for t in counted if first is not None and t < first - tol}
                  | {t for t in counted for n in truth.get("not_rallies") or [] if abs(t - n) <= tol})
    sets_auto = [s["final"] for s in res.get("sets") or []]
    sets_true = [s["final"] for s in truth.get("sets") or []]
    n_points = sum(1 for t in T if t.get("point") in ("us", "them"))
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
    }


def summary_line(e: dict) -> str:
    """한 줄 요약(샘플 점검 표)."""
    pct = lambda a, b: f"{100 * a / b:.0f}%" if b else "-"
    if not e.get("complete", True):
        return (f"(초안) 확인한 랠리 {e['found']}/{e['truth']} 찾음 · 서브 쪽 {pct(e['side_ok'], e['found'])} · "
                f"랠리 아닌데 셈 {len(e.get('not_rally_counted') or [])} · "
                f"세트 {e['sets_auto']} (정답 {e['sets_true']})")
    return (f"랠리 {e['found']}/{e['truth']} (놓침 {len(e['missed'])}, 가짜 {len(e['extra'])}) · "
            f"서브 쪽 {pct(e['side_ok'], e['found'])} · 득점 팀 {pct(e['found'] - len(e['point_bad']), e['found'])} · "
            f"점수 흐름 {pct(e['flow_ok'], e['found'])} · 세트 {e['sets_auto']} (정답 {e['sets_true']})")
