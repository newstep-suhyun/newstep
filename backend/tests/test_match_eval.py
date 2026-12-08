"""경기 분석 채점(match_eval): 정답 랠리와 자동 결과를 짝짓고 서브 쪽·득점 팀·점수 흐름을 센다."""

from volleycoach.match_eval import evaluate, pair_times, summary_line, truth_flow


def _res(rallies, score, sets, overrides=None):
    return {"rallies": rallies, "score": score, "sets": sets, "overrides": overrides or {}}


TRUTH = {
    "sets": [{"no": 1, "final": [2, 1]}],
    "rallies": [
        {"t": 10.0, "side": "near", "serve": "us", "point": "us", "set": 1},
        {"t": 40.0, "side": "near", "serve": "us", "point": "them", "set": 1},
        {"t": 70.0, "side": "far", "serve": "them", "point": "us", "set": 1},
        {"t": 100.0, "side": "near", "serve": "us", "point": "us", "set": 1},
    ],
}


def test_pair_times_one_to_one_nearest():
    assert pair_times([10.2, 11.0, 50.0], [10.0, 40.0]) == {0: 0}
    assert pair_times([39.0, 41.5], [40.0, 41.0]) == {0: 0, 1: 1}


def test_truth_flow_resets_each_set():
    t = {"rallies": [{"point": "us", "set": 1}, {"point": "them", "set": 1}, {"point": None, "set": 1},
                     {"point": "them", "set": 2}]}
    assert truth_flow(t) == [(1, 0), (1, 1), (1, 1), (0, 1)]


def test_evaluate_counts_misses_extras_and_errors():
    rallies = [
        {"id": 1, "start": 10.5, "serve_side": "near"},
        {"id": 2, "start": 40.3, "serve_side": "far"},      # 서브 쪽 틀림 → 득점 팀도 틀림
        {"id": 3, "start": 55.0, "serve_side": "near"},     # 정답에 없는 랠리(가짜)
        {"id": 4, "start": 100.1, "serve_side": "near"},    # 70초 랠리는 놓침
    ]
    score = [
        {"id": 1, "winner": "us", "after": [1, 0]},
        {"id": 2, "winner": "us", "after": [2, 0]},
        {"id": 3, "winner": "them", "after": [2, 1]},
        {"id": 4, "winner": "us", "after": [3, 1]},
    ]
    e = evaluate(_res(rallies, score, [{"final": [3, 1]}]), TRUTH)
    assert e["found"] == 3 and e["missed"] == [70.0] and e["extra"] == [55.0]
    assert e["side_bad"] == [40.0] and e["side_ok"] == 2
    assert e["point_bad"] == [40.0]
    assert e["first_flow_bad"] == 40.0 and not e["sets_ok"]
    assert "랠리 3/4" in summary_line(e)


def test_skipped_real_rally_counts_as_missed():
    rallies = [{"id": 1, "start": 10.0, "serve_side": "near"}]
    e = evaluate(_res(rallies, [], [], {"1": "skip"}), {"sets": [], "rallies": TRUTH["rallies"][:1]})
    assert e["found"] == 0 and e["skipped_real"] == [10.0] and e["missed"] == [10.0]


def test_draft_truth_skips_extras_and_flow_but_counts_non_rallies():
    rallies = [
        {"id": 1, "start": 5.0, "serve_side": "near"},      # 첫 서브 전 몸풀기
        {"id": 2, "start": 10.0, "serve_side": "near"},
        {"id": 3, "start": 30.0, "serve_side": "far"},      # 초안에 없는 랠리: 가짜로 세지 않음
        {"id": 4, "start": 50.0, "serve_side": "far"},      # 작전 타임인데 셈
    ]
    score = [{"id": i, "winner": "us", "after": [i, 0]} for i in range(1, 5)]
    truth = {"complete": False, "first_serve": 10.0, "not_rallies": [50.5], "sets": [],
             "rallies": [{"t": 10.0, "side": "near", "point": None, "set": 1}]}
    e = evaluate(_res(rallies, score, []), truth)
    assert e["extra"] == [] and e["flow_ok"] is None
    assert e["not_rally_counted"] == [5.0, 50.0]
    assert "(초안)" in summary_line(e)


def test_mid_set_score_check_compares_score_before_that_time():
    rallies = [{"id": k, "start": t, "serve_side": "near"} for k, t in enumerate([5.0, 10.0, 40.0, 70.0, 100.0])]
    score = [{"id": 0, "warmup": True, "set": 1, "after": [0, 0]},
             {"id": 1, "winner": "us", "set": 1, "after": [1, 0]},
             {"id": 2, "winner": "them", "set": 1, "after": [1, 1]},
             {"id": 3, "winner": "us", "set": 1, "after": [2, 1]},
             {"id": 4, "winner": "us", "set": 1, "after": [3, 1]}]
    truth = TRUTH | {"complete": False, "checks": [{"t": 60.0, "set": 1, "score": [1, 1]},
                                                   {"t": 99.0, "set": 1, "score": [1, 2]}]}
    e = evaluate(_res(rallies, score, [{"final": [3, 1]}]), truth)
    assert [(c["auto"], c["true"]) for c in e["checks"]] == [([1, 1], [1, 1]), ([2, 1], [1, 2])]
    assert "1:39 점수 2:1 (정답 1:2)" in summary_line(e)
