"""세트 영상 분석: 랠리 나누기·서브 쪽·점수 규칙, 그리고 서버 흐름(무거운 분석은 가짜로)."""

import json
import time
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from volleycoach import match, server


def fl(t0, t1, y0=0.3, area=0.003):
    return {"t0": t0, "t1": t1, "x0": 0.5, "y0": y0, "x1": 0.5, "y1": 0.5, "area0": area, "n": 10}


def test_rallies_split_on_long_gaps_and_drop_throw_backs():
    flights = [fl(10, 11.5), fl(12, 13), fl(14.5, 15.5),        # 랠리 1
               fl(30, 30.8),                                     # 서버에게 공 던져 주기(짧고 곧바로 서브)
               fl(35, 36.2, 0.8), fl(37, 38)]                    # 랠리 2
    r = match.find_rallies(flights)
    assert [(x["start"], x["end"]) for x in r] == [(10, 15.5), (35, 38)]
    assert [x["id"] for x in r] == [0, 1]


def test_serve_sides_split_into_near_and_far():
    rallies = [{"serve": fl(0, 1, y, a)} for y, a in
               [(0.25, 0.002), (0.8, 0.01), (0.27, 0.002), (0.78, 0.012), (0.3, 0.003), (0.82, 0.01)]]
    match.serve_sides(rallies)
    assert [r["serve_side"] for r in rallies] == ["far", "near"] * 3
    assert all(r["sure"] for r in rallies)


def rallies_from(sides):
    return [{"id": i, "serve_side": s, "start": 10.0 * i, "end": 10.0 * i + 5} for i, s in enumerate(sides)]


def test_winner_is_next_server_and_last_rally_by_set_end():
    # 우리(near)가 20:19에서 서브해 마지막 랠리를 따면 21:19로 끝
    order = []
    for k in range(19):                 # 번갈아 득점 → 서브도 번갈아
        order += ["near", "far"]
    order += ["near", "near"]           # 20:19까지 가도록 끝에서 한 점 더
    s = match.score_rallies(rallies_from(order), "near")
    assert s[-1]["after"] == [21, 19] and s[-1]["auto"] == "us"
    assert s[0]["server"] == "us" and s[1]["server"] == s[0]["winner"]


def test_overrides_fix_winner_and_skip_rally():
    r = rallies_from(["near", "far", "far", "near"])
    s = match.score_rallies(r, "near")
    assert [x["winner"] for x in s] == ["them", "them", "us", None]
    s = match.score_rallies(r, "near", {"1": "us"})
    assert s[1]["winner"] == "us" and s[1]["fixed"]
    s = match.score_rallies(r, "near", {"2": "skip"})          # 3번째는 랠리가 아님 → 2번째 승자는 4번째 서브 쪽
    assert [x["id"] for x in s] == [0, 1, 3] and s[1]["winner"] == "us"
    s = match.score_rallies(r, "far")                          # 우리 코트를 바꾸면 반대로
    assert [x["winner"] for x in s][:3] == ["us", "us", "them"]


def test_deuce_needs_two_points():
    assert not match.set_over(21, 20) and match.set_over(22, 20) and match.set_over(21, 15)


def test_segments_merge_and_ass_board():
    r = rallies_from(["near", "far", "near"])
    r[1]["start"], r[1]["end"] = 7.0, 9.0                       # 앞 랠리와 붙어 있음 → 한 구간
    s = match.score_rallies(r, "near")
    segs = match.segments(r, s, 100)
    assert len(segs) == 2 and segs[0]["ids"] == [0, 1]
    ass = match.make_ass(r, s, segs, {"us": "새싹", "them": "번개"}, (1280, 720), 2)
    assert "새싹" in ass and "번개" in ass and "2세트 · 랠리 1" in ass and ass.count("Dialogue") >= 6


# ---------------------------------------------------------------- 서버

def fake_analyze_match(video, out, settings, on_progress=None, board_video=None):
    out.mkdir(parents=True, exist_ok=True)
    (out / "rally_0.jpg").write_bytes(b"jpg")
    return {"kind": "match", "settings": {"set_no": None, **settings}, "duration": 60, "size": [1280, 720],
            "rallies": rallies_from(["near", "far", "near"]), "overrides": {}, "target": 21}


def fake_rerender(video, out, res, on_progress=None):
    res["score"] = match.score_rallies(res["rallies"], res["settings"]["our_side"], res.get("overrides"))
    res["final"] = res["score"][-1]["after"]
    (out / "highlight.mp4").write_bytes(b"mp4" * 100)
    res["highlight"] = {"file": "highlight.mp4", "duration": 30, "segments": 3}
    return res


def wait_done(c, job):
    for _ in range(100):
        b = c.get(f"/api/jobs/{job}").json()
        if b["state"] in ("done", "error"):
            return b
        time.sleep(0.05)
    raise AssertionError("timeout")


def test_match_upload_score_fix_and_download(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    c = TestClient(server.create_app(data_dir=tmp_path / "d", archive_dir=tmp_path / "a"))
    data = b"x" * 1000
    r = c.post("/api/uploads", json={"filename": "set1.mp4", "size": 0, "stream": True, "kind": "match",
                                     "match": {"us": "새싹", "them": "번개", "our_side": "far", "set_no": 1}})
    assert r.status_code == 200
    up = r.json()["upload_id"]
    assert c.put(f"/api/uploads/{up}?offset=0", content=data).status_code == 200
    assert c.post(f"/api/uploads/{up}/complete", json={"size": 999}).status_code == 400   # 크기가 다르면 거부
    assert c.post(f"/api/uploads/{up}/complete", json={"size": 1000}).status_code == 200
    b = wait_done(c, up)
    assert b["state"] == "done" and b["kind"] == "match" and b["can_rerender"]
    m = b["match"]
    assert m["settings"]["us"] == "새싹" and m["final"] == [1, 1]
    assert [x["winner"] for x in m["score"]][:2] == ["us", "them"]      # 우리 = 먼 쪽(far)
    # 점수 고치기 → 다시 만들기
    r = c.post(f"/api/jobs/{up}/match", json={"overrides": {"0": "them", "2": "skip"}, "settings": {"them": "천둥"}})
    assert r.status_code == 200 and r.json()["rerender"]
    b = wait_done(c, up)
    assert b["match"]["settings"]["them"] == "천둥" and b["match"]["overrides"] == {"0": "them", "2": "skip"}
    assert [x["id"] for x in b["match"]["score"]] == [0, 1]
    assert c.post(f"/api/jobs/{up}/match", json={"overrides": {"0": "maybe"}}).status_code == 400
    # 다운로드: 보관 폴더에서, 팀 이름 파일명으로
    r = c.get(f"/api/jobs/{up}/media/highlight.mp4?download=1")
    assert r.status_code == 200 and r.content == b"mp4" * 100
    assert "attachment" in r.headers["content-disposition"] and "1%EC%84%B8%ED%8A%B8" in r.headers["content-disposition"]
    assert c.get(f"/api/jobs/{up}/images/rally_0.jpg").status_code == 200
    # 확인용 원본 영상: 구간 요청으로 받는다
    assert "source.mp4" in b["source_url"]
    r = c.get(f"/api/jobs/{up}/media/source.mp4", headers={"Range": "bytes=0-9"})
    assert r.status_code == 206 and r.content == data[:10]
    saved = json.loads((tmp_path / "a" / up / "report.json").read_text("utf-8"))
    assert saved["kind"] == "match"


def test_match_settings_validated(tmp_path):
    c = TestClient(server.create_app(data_dir=tmp_path))
    r = c.post("/api/uploads", json={"filename": "s.mp4", "size": 10, "kind": "match", "match": {"our_side": "left"}})
    assert r.status_code == 400
    r = c.post("/api/uploads", json={"filename": "s.mp4", "size": 10 ** 12, "kind": "match"})
    assert r.status_code == 413


def test_team_names_can_come_after_upload(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    c = TestClient(server.create_app(data_dir=tmp_path / "d"))
    up = c.post("/api/uploads", json={"filename": "s.mp4", "size": 0, "stream": True, "kind": "match",
                                      "match": {"our_side": "near"}}).json()["upload_id"]
    c.put(f"/api/uploads/{up}?offset=0", content=b"x" * 100)
    # 올리는 중에 이름 적기
    r = c.post(f"/api/jobs/{up}/match", json={"settings": {"us": "새싹"}})
    assert r.status_code == 200 and r.json()["pending"]
    # 완료할 때 함께 보낸 값
    assert c.post(f"/api/uploads/{up}/complete", json={"size": 100, "match": {"them": "번개", "set_no": 2}}).status_code == 200
    b = wait_done(c, up)
    assert b["match"]["settings"]["us"] == "새싹" and b["match"]["settings"]["them"] == "번개"
    assert b["match"]["settings"]["set_no"] == 2


def test_direct_upload_to_storage(tmp_path, monkeypatch):
    """큰 원본: 저장소로 바로 올리고, 서버는 줄여서 가져온 뒤 원본을 지운다."""
    from volleycoach import gcs

    store, deleted = {}, []
    monkeypatch.setattr(server, "UPLOAD_BUCKET", "bkt")
    monkeypatch.setattr(gcs, "start_upload", lambda b, n, size, origin: f"https://up/{n}?origin={origin}")
    monkeypatch.setattr(gcs, "received", lambda s, size: 16)
    monkeypatch.setattr(gcs, "object_size", lambda b, n: store.get(n))
    monkeypatch.setattr(gcs, "delete", lambda b, n: deleted.append(n))
    monkeypatch.setattr(gcs, "media", lambda b, n: (f"gs://{n}", "Authorization: x\r\n"))
    shrunk = []
    monkeypatch.setattr(server, "shrink_source", lambda src, out, h, p=None: (shrunk.append(src), out.write_bytes(b"v")))
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    c = TestClient(server.create_app(data_dir=tmp_path / "d"))
    assert c.get("/api/session").json()["direct_max_mb"] > 0
    size = 3 * 1024 ** 3                                      # 3GB: 서버로 올리는 한도(1500MB)보다 큼
    r = c.post("/api/uploads", json={"filename": "set.MOV", "size": size, "kind": "match", "direct": True,
                                     "match": {"us": "새싹"}}, headers={"Origin": "https://site"})
    assert r.status_code == 200
    up, sess = r.json()["upload_id"], r.json()["session"]
    assert "origin=https://site" in sess
    assert c.get(f"/api/uploads/{up}/received").json() == {"received": 16}
    assert c.post(f"/api/uploads/{up}/complete", json={}).status_code == 400   # 아직 다 안 올라감
    store[f"uploads/{up}.mov"] = size
    assert c.post(f"/api/uploads/{up}/complete", json={"match": {"them": "번개"}}).status_code == 200
    b = wait_done(c, up)
    assert b["state"] == "done" and b["match"]["settings"]["them"] == "번개"
    assert shrunk == [f"gs://uploads/{up}.mov"] and deleted == [f"uploads/{up}.mov"]
    assert b["can_rerender"]


def test_direct_upload_off_without_bucket(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "UPLOAD_BUCKET", "")
    c = TestClient(server.create_app(data_dir=tmp_path))
    assert c.get("/api/session").json()["direct_max_mb"] == 0
    r = c.post("/api/uploads", json={"filename": "s.mp4", "size": 10, "kind": "match", "direct": True})
    assert r.status_code == 400


def test_big_server_upload_is_shrunk_first(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "SHRINK_OVER_MB", 0)
    calls = []

    def fake_shrink(src, out, h, p=None):
        calls.append(src)
        out.write_bytes(b"small")
    monkeypatch.setattr(server, "shrink_source", fake_shrink)
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    c = TestClient(server.create_app(data_dir=tmp_path / "d"))
    up = c.post("/api/uploads", json={"filename": "s.mov", "size": 100, "kind": "match"}).json()["upload_id"]
    c.put(f"/api/uploads/{up}?offset=0", content=b"x" * 100)
    assert c.post(f"/api/uploads/{up}/complete", json={}).status_code == 200
    assert wait_done(c, up)["state"] == "done"
    d = tmp_path / "d" / "jobs" / up
    assert calls and calls[0].endswith("input.mov")
    assert [f.name for f in d.glob("input.*")] == ["input.mp4"]


def test_split_finds_second_serve_side():
    res = {"rallies": [{"id": 0, "start": 0, "end": 5, "serve_side": "near", "sure": True, "serve_y": 0.8},
                       {"id": 1, "start": 10, "end": 70, "serve_side": "near", "sure": True, "serve_y": 0.82},
                       {"id": 2, "start": 80, "end": 85, "serve_side": "far", "sure": True, "serve_y": 0.3},
                       {"id": 3, "start": 90, "end": 95, "serve_side": "far", "sure": True, "serve_y": 0.28}],
           "flights_all": [[10, 11, 0.5, 0.82, 0.01], [12, 20, 0.5, 0.5, 0.01], [40.5, 41.5, 0.5, 0.31, 0.003],
                           [42, 69, 0.5, 0.5, 0.003]]}
    r = res["rallies"][1]
    second = match.split_rally(res, r, 40, 9)
    assert r["end"] == 20 and second["start"] == 40 and second["end"] == 70
    assert second["serve_side"] == "far" and second["serve_y"] == 0.31 and not second["sure"]


def test_split_and_merge_endpoint(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    monkeypatch.setattr(server, "thumb_at", lambda v, r, out: None)
    c = TestClient(server.create_app(data_dir=tmp_path / "d"))
    up = c.post("/api/uploads", json={"filename": "s.mp4", "size": 10, "kind": "match"}).json()["upload_id"]
    c.put(f"/api/uploads/{up}?offset=0", content=b"x" * 10)
    c.post(f"/api/uploads/{up}/complete", json={})
    wait_done(c, up)                                    # 랠리 0(0~5) 1(10~15) 2(20~25)
    assert c.post(f"/api/jobs/{up}/rallies", json={"op": "split", "rally": 1, "at": 10.5}).status_code == 400
    r = c.post(f"/api/jobs/{up}/rallies", json={"op": "split", "rally": 1, "at": 12.5, "overrides": {"0": "them"}})
    assert r.status_code == 200 and r.json()["rerender"]
    b = wait_done(c, up)["match"]
    assert [x["id"] for x in b["rallies"]] == [0, 1, 3, 2] and b["overrides"] == {"0": "them"}
    assert b["rallies"][2]["start"] == 12.5 and b["rallies"][1]["end"] == 12.0
    assert c.post(f"/api/jobs/{up}/rallies", json={"op": "merge", "rally": 3}).status_code == 200
    b = wait_done(c, up)["match"]
    assert [x["id"] for x in b["rallies"]] == [0, 1, 2] and b["rallies"][1]["end"] == 15
    assert c.post(f"/api/jobs/{up}/rallies", json={"op": "merge", "rally": 0}).status_code == 400


def test_whistles_found_and_classified():
    import numpy as np

    from volleycoach import audio

    sr = audio.SR
    rng = np.random.default_rng(0)
    x = rng.normal(0, 0.01, sr * 60).astype(np.float32)

    def tone(t, dur, f, amp=0.3):
        n = np.arange(int(dur * sr))
        x[int(t * sr):int(t * sr) + len(n)] += amp * np.sin(2 * np.pi * f * n / sr)
    for t in (5, 20, 35, 50):
        tone(t, 1.0, 3900)            # 서브 호루라기(길게)
    tone(14, 0.3, 3920)               # 랠리 끝(짧게)
    tone(28, 0.3, 2600)               # 다른 음(옆 코트) → 버림
    tone(42, 0.3, 3900, amp=0.002)    # 아주 작은 소리(먼 코트) → 버림
    w = audio.find_whistles(x)
    assert [(round(e["t"]), e["kind"]) for e in w] == [(5, "serve"), (14, "end"), (20, "serve"), (35, "serve"), (50, "serve")]
    assert audio.find_whistles(rng.normal(0, 0.01, sr * 30).astype(np.float32)) == []


def test_whistles_loud_off_pitch():
    import numpy as np

    from volleycoach import audio

    sr = audio.SR
    rng = np.random.default_rng(1)
    x = rng.normal(0, 0.01, sr * 70).astype(np.float32)

    def tone(t, dur, f, amp=0.3):
        n = np.arange(int(dur * sr))
        x[int(t * sr):int(t * sr) + len(n)] += amp * np.sin(2 * np.pi * f * n / sr)
    for t in (5, 20, 35, 50):
        tone(t, 1.0, 3600)            # 우리 주심 서브 호루라기
    tone(12, 1.0, 4000)               # 세게 불어 음이 올라감(같은 크기) → 받음
    tone(27, 0.3, 4000, amp=0.1)      # 음도 벗어나고 작음 → 옆 코트로 보고 버림
    tone(42, 0.3, 2000)               # 신발 끌리는 소리 높이 → 늘 버림
    multi = [round(e["t"]) for e in audio.find_whistles(x)]
    assert 12 in multi and 27 not in multi and 42 not in multi


def test_whistles_split_and_trim_rallies():
    flights = [fl(10, 11), fl(12, 14), fl(15, 16),        # 랠리 1 … 16초에 끝
               fl(17.5, 18.5), fl(20, 21),                 # 공 줍기·던져 주기(간격이 짧아 같은 랠리로 붙음)
               fl(23, 24, 0.8), fl(25, 27)]                # 랠리 2 (서브 호루라기 22초 뒤)
    assert len(match.find_rallies(flights)) == 1
    w = [{"t": 8.5, "kind": "serve"}, {"t": 16.4, "kind": "end"}, {"t": 22.0, "kind": "serve"}]
    r = match.find_rallies(flights, whistles=w)
    assert [(x["start"], x["end"]) for x in r] == [(10, 16), (23, 27)]
    assert r[0]["heard"] == {"serve": True, "end": True} and r[1]["serve"]["y0"] == 0.8


def _ref_rallies(sides):
    return [{"id": k, "start": 10 + 20 * k, "end": 18 + 20 * k, "serve": {"t0": 10.0 + 20 * k}, "serve_side": s,
             "sure": False} for k, s in enumerate(sides)]


def test_referee_signals_fix_serve_side():
    from volleycoach import referee

    rallies = _ref_rallies(["near", "far", "far", "far", "near", "far"])
    whistles = [{"t": 7.0 + 20 * k, "kind": "serve"} for k in range(6)] + [{"t": 17.0, "kind": "end"}]
    # 주심: 왼팔 = 앞쪽(near). 랠리 2는 공 궤적이 틀렸다(far라고 봄) → 주심 신호대로 near
    sig = {7.0: "L", 27.0: "R", 47.0: "L", 67.0: "R", 87.0: "L"}       # 랠리 5는 신호를 못 읽음
    info = referee.apply_signals(rallies, whistles, sig)
    assert info == {"signals": 5, "changed": 1, "left": "near"}
    assert [r["serve_side"] for r in rallies] == ["near", "far", "near", "far", "near", "far"]
    assert rallies[2]["ref"] == {"side": "near", "agree": False} and rallies[1]["ref"]["agree"]
    assert "ref" not in rallies[5] and rallies[5]["sure"] is False


def test_referee_signals_ignored_when_unreliable():
    from volleycoach import referee

    rallies = _ref_rallies(["near", "far", "near", "far", "near", "far"])
    whistles = [{"t": 7.0 + 20 * k, "kind": "serve"} for k in range(6)]
    sig = {7.0: "L", 27.0: "L", 47.0: "R", 67.0: "R", 87.0: "L", 107.0: "R"}   # 공 궤적과 반반 → 엉뚱한 사람을 본 것
    assert referee.apply_signals(rallies, whistles, sig) is None
    assert all("ref" not in r for r in rallies) and rallies[2]["serve_side"] == "near"
    assert referee.apply_signals(rallies, whistles, {7.0: "L", 27.0: "R"}) is None   # 너무 적음
    assert referee.check_serves("/nonexistent.mp4", rallies, whistles) is None


def test_rallies_without_serve_whistle_left_out():
    w = [{"t": 8.5, "kind": "serve"}, {"t": 16.4, "kind": "end"}, {"t": 22.0, "kind": "serve"},
         {"t": 40.0, "kind": "serve"}, {"t": 62.6, "kind": "end"}]
    flights = [fl(10, 11), fl(12, 14), fl(15, 16), fl(23, 24), fl(25, 27), fl(41, 42), fl(43, 45),
               fl(56, 57), fl(58, 59), fl(60, 62)]       # 56~62: 심판 합의 동안 공 주고받기, 끝에 짧은 호루라기
    r = match.find_rallies(flights, whistles=w)
    assert [x["start"] for x in r] == [10, 23, 41, 56] and r[3]["heard"] == {"serve": False, "end": True}
    assert match.mark_quiet(r, w) == {"3": "skip"} and r[3]["quiet"] and "quiet" not in r[0]
    assert match.mark_quiet(r, w[:2]) == {}          # 호루라기를 충분히 못 들었으면 안 뺀다


def test_no_game_marks_rally_before_signal():
    from volleycoach import referee

    rallies = _ref_rallies(["near", "far", "far"])
    assert referee.mark_no_games(rallies, {1: 31.5, 7: 99.0}) == [1]
    assert rallies[1]["no_game"] == 31.5 and "no_game" not in rallies[0]


def test_deuce_set_ends_only_with_two_point_lead():
    assert not match.set_over(21, 20) and not match.set_over(20, 20) and match.set_over(22, 20)
    assert match.set_over(21, 19) and not match.set_over(19, 17)
    # 20:20에서 우리 21:20 → 상대 21:21 → 우리 22:21 → 우리 23:21에 끝, 그 뒤 랠리는 세트 끝난 뒤
    sides = ["near"] * 40 + ["far"] * 40 + ["near", "far", "near", "near", "near"]
    rallies = [{"id": k, "serve_side": s} for k, s in enumerate(sides)]
    sc = match.score_rallies(rallies, "near")
    ends = [s for s in sc if s["after_end"]]
    last = [s for s in sc if not s["after_end"]][-1]
    assert last["after"] in ([23, 21], [21, 23]) or match.set_over(*last["after"])
    assert all(not match.set_over(*s["before"]) for s in sc if not s["after_end"])
    assert ends and ends[0]["before"] == last["after"]


def test_third_set_ends_at_15():
    assert match.set_target({"set_no": 1}) == 21 and match.set_target({"set_no": 2}) == 21
    assert match.set_target({"set_no": 3}) == 15 and match.set_target({}) == 21 and match.set_target(None) == 21
    # 우리가 계속 득점. 3세트는 8점에서 코트를 바꿔 그 뒤로 우리 서브가 먼 쪽에서 나온다
    rallies = [{"id": k, "start": k * 30.0 + (60 if k >= 8 else 0), "end": k * 30.0 + 8 + (60 if k >= 8 else 0),
                "serve_side": "near" if k < 8 else "far"} for k in range(18)]
    sc = match.score_rallies(rallies, "near", target=match.set_target({"set_no": 3}), first_set=3)
    assert [s for s in sc if not s["after_end"]][-1]["after"] == [15, 0]


def test_scores_shown_before_highlight_and_trim_cut_on_server(tmp_path, monkeypatch):
    """점수·랠리는 모음 영상보다 먼저 볼 수 있고, 원본을 올리면서 고른 구간은 서버가 자른다."""
    import threading
    cuts, gate = [], threading.Event()

    def fake_shrink(src, out, h, p=None, start=None, end=None):
        cuts.append((start, end))
        out.write_bytes(b"small")

    def slow_rerender(video, out, res, on_progress=None):
        gate.wait(5)
        return fake_rerender(video, out, res, on_progress)
    monkeypatch.setattr(server, "shrink_source", fake_shrink)
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", slow_rerender)
    c = TestClient(server.create_app(data_dir=tmp_path / "d"))
    trim = {"start": 95.5, "end": 1300}
    up = c.post("/api/uploads", json={"filename": "s.mp4", "size": 100, "kind": "match",
                                      "match": {"trim": trim}}).json()["upload_id"]
    c.put(f"/api/uploads/{up}?offset=0", content=b"x" * 100)
    assert c.post(f"/api/uploads/{up}/complete", json={"match": {"trim": trim}}).status_code == 200
    for _ in range(100):
        b = c.get(f"/api/jobs/{up}").json()
        if b.get("match"):
            break
        time.sleep(0.05)
    assert b["state"] == "running" and b["match"]["highlight_pending"] and b["match"]["score"]
    assert b["match"]["settings"]["trim"] == trim
    r = c.post(f"/api/jobs/{up}/match", json={"overrides": {"0": "them"}})
    assert r.status_code == 409 and "모음 영상" in r.json()["error"]
    gate.set()
    b = wait_done(c, up)
    assert b["state"] == "done" and b["match"]["highlight"] and not b["match"].get("highlight_pending")
    assert cuts == [(95.5, 1300)]


def test_shrink_source_cuts_range(tmp_path):
    import shutil
    import subprocess

    import pytest
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg 없음")
    src = tmp_path / "src.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:duration=10",
                    "-f", "lavfi", "-i", "sine=duration=10", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(src)], check=True)
    out = tmp_path / "out.mp4"
    match.shrink_source(str(src), out, start=2.0, end=6.0)
    assert 3.8 <= match._probe_duration(str(out), None) <= 4.3


def test_no_game_scan_runs_after_scores(tmp_path, monkeypatch):
    """노게임 신호 찾기는 점수를 먼저 보여 준 뒤(모음 영상 만들 때) 하고, 찾은 표시를 결과에 붙인다."""
    from volleycoach import referee

    def analyze(video, out, settings, on_progress=None, board_video=None):
        res = fake_analyze_match(video, out, settings, on_progress)
        res["referee"] = {"signals": 5, "pos": [0.9, 0.4]}
        return res

    def fake_find(video, rallies, pos):
        assert pos == [0.9, 0.4]
        rallies[1]["no_game"] = 14.0
        return [rallies[1]["id"]]
    monkeypatch.setattr(server, "analyze_match", analyze)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    monkeypatch.setattr(server, "find_no_games", fake_find)
    c = TestClient(server.create_app(data_dir=tmp_path / "d"))
    up = c.post("/api/uploads", json={"filename": "s.mp4", "size": 10, "kind": "match"}).json()["upload_id"]
    c.put(f"/api/uploads/{up}?offset=0", content=b"x" * 10)
    c.post(f"/api/uploads/{up}/complete", json={})
    b = wait_done(c, up)
    assert b["state"] == "done"
    assert b["match"]["referee"]["no_games"] == [1] and b["match"]["rallies"][1]["no_game"] == 14.0
    assert referee.find_no_games("/nonexistent.mp4", [{"id": 0, "start": 0, "end": 5}], [0.5, 0.5]) == []
    assert referee.gaps_of([{"start": 0, "end": 5}, {"start": 12, "end": 20}]) == [(5.5, 11.5), (20.5, 79.5)]


def test_serve_is_flight_from_endline_not_first_one():
    """먼 쪽 서브를 놓쳐 리시브가 첫 비행이거나, 굴려 준 공이 먼저 잡혀도 엔드라인 쪽에서 출발한 공을 서브로 본다."""
    import random
    rnd = random.Random(0)
    flights = []
    for k in range(30):                               # 코트 가운데 비행들(리시브·토스·공격)
        t = 100 + k * 3
        flights.append({"t0": t, "t1": t + 0.5, "x0": 0.5, "y0": rnd.uniform(0.3, 0.6), "x1": 0.5, "y1": 0.4,
                        "area0": 0.004, "n": 10})
    # 서브들: 가까운 쪽(화면 아래·큰 공), 먼 쪽(화면 위·작은 공)
    for k in range(4):
        flights.append({"t0": 300 + k * 20, "t1": 300.8 + k * 20, "x0": 0.6, "y0": 0.97, "x1": 0.6, "y1": 0.5,
                        "area0": 0.05, "n": 20})
        flights.append({"t0": 400 + k * 20, "t1": 400.8 + k * 20, "x0": 0.4, "y0": 0.06, "x1": 0.4, "y1": 0.3,
                        "area0": 0.002, "n": 20})
    # 굴려 준 공(가운데에서 옆으로) 뒤에 가까운 쪽 서브
    flights += [{"t0": 600, "t1": 601, "x0": 0.5, "y0": 0.45, "x1": 0.8, "y1": 0.45, "area0": 0.004, "n": 20},
                {"t0": 603, "t1": 603.8, "x0": 0.6, "y0": 0.96, "x1": 0.6, "y1": 0.5, "area0": 0.05, "n": 20},
                {"t0": 605, "t1": 606, "x0": 0.5, "y0": 0.3, "x1": 0.5, "y1": 0.2, "area0": 0.004, "n": 10}]
    flights.sort(key=lambda f: f["t0"])
    whistles = [{"t": 599.0, "kind": "serve"}]
    r = [x for x in match.find_rallies(flights, whistles=whistles) if x["start"] == 600][0]
    assert r["serve"]["t0"] == 603 and r["start"] == 600


def test_ball_handed_to_server_after_whistle_is_not_a_rally():
    """서브 호루라기 직후 서버에게 공을 건넨 1초짜리 비행은 랠리가 아니다(같은 호루라기로 진짜 서브가 몇 초 뒤에 나옴).
    서브 에이스처럼 짧아도 끝 호루라기가 사이에 있으면 진짜 랠리다."""
    f = lambda t0, t1, y0=0.45: {"t0": t0, "t1": t1, "x0": 0.5, "y0": y0, "x1": 0.5, "y1": 0.4,
                                 "area0": 0.004, "n": 10}
    flights = [f(42.5, 43.2), f(48.9, 49.6, 0.97), f(49.7, 50.3), f(50.4, 52.0), f(52.4, 53.5)]
    whistles = [{"t": 42.4, "kind": "serve"}, {"t": 53.8, "kind": "end"}]
    rs = match.find_rallies(flights, whistles=whistles)
    assert [r["start"] for r in rs] == [48.9]
    # 에이스: 짧은 랠리 뒤 끝 호루라기 → 남긴다
    whistles = [{"t": 42.4, "kind": "serve"}, {"t": 44.0, "kind": "end"}, {"t": 53.8, "kind": "end"}]
    rs = match.find_rallies(flights, whistles=whistles)
    assert [r["start"] for r in rs] == [42.5, 48.9]


def test_archive_copy_retries_and_keeps_scores(tmp_path, monkeypatch):
    """보관 폴더로 영상 복사가 한 번 끊겨도 다시 시도하고, 끝내 실패해도 점수 결과는 보관한다."""
    import shutil as sh
    monkeypatch.setattr(server.time, "sleep", lambda s: None)
    jobs = server.Jobs(tmp_path / "d", archive=tmp_path / "a")
    out = jobs.dir("j1") / "out"
    out.mkdir(parents=True)
    (out / "highlight.mp4").write_bytes(b"x" * 1000)
    for n in server.RESULT_FILES:
        (out / n).write_text("{}")
    real, calls = sh.copyfile, []

    def flaky(a, b):
        calls.append(str(a))
        if str(a).endswith("highlight.mp4") and len([c for c in calls if c.endswith("highlight.mp4")]) == 1:
            raise OSError("끊김")
        return real(a, b)
    monkeypatch.setattr(server.shutil, "copyfile", flaky)
    jobs.save_to_archive("j1", out)
    assert (tmp_path / "a" / "j1" / "highlight.mp4").stat().st_size == 1000
    monkeypatch.setattr(server.shutil, "copyfile",
                        lambda a, b: (_ for _ in ()).throw(OSError("x")) if str(a).endswith(".mp4") else real(a, b))
    (tmp_path / "a" / "j1" / "report.json").unlink()
    jobs.save_to_archive("j1", out)
    assert (tmp_path / "a" / "j1" / "report.json").exists()


def test_pending_highlight_lost_after_restart(tmp_path):
    """모음 영상을 만들던 중 서버가 다시 시작되면(로컬 폴더 없음) 기다리는 화면 대신 영상 없음으로 알려 준다."""
    a = tmp_path / "a" / "abcdef1234567890abcdef1234567890"
    a.mkdir(parents=True)
    (a / "report.json").write_text(json.dumps({"kind": "match", "highlight_pending": True, "rallies": [],
                                               "settings": {}, "score": []}))
    c = TestClient(server.create_app(data_dir=tmp_path / "d", archive_dir=tmp_path / "a"))
    b = c.get("/api/jobs/abcdef1234567890abcdef1234567890").json()
    assert b["match"]["highlight_pending"] is False and b["highlight_lost"] is True


def test_whole_match_video_split_into_sets():
    """여러 세트를 이어 찍은 영상: 세트 끝 점수 뒤 긴 휴식이면 다음 세트(0:0, 코트 교대), 3세트는 15점·8점 교대."""
    rallies, t = [], 0.0

    def add(side, n=1, gap=20.0):
        nonlocal t
        for _ in range(n):
            rallies.append({"id": len(rallies), "start": t, "end": t + 8, "serve_side": side})
            t += 8 + gap

    add("near", 21)                        # 1세트: 우리(가까운 쪽) 21:0
    t += 240                               # 세트 사이 휴식
    add("near", 1)                         # 2세트 첫 서브: 우리 팀이 먼 쪽으로 옮겨서 가까운 쪽은 상대
    add("near", 20)                        # 상대 21:0 (마지막 랠리 다음은 휴식)
    t += 240
    add("near", 8)                         # 3세트: 우리 다시 가까운 쪽, 8점까지
    t += 60                                # 코트 교대
    add("far", 7)                          # 8점 코트 교대 뒤 우리가 먼 쪽에서 서브 → 15:0
    sc = match.score_rallies(rallies, "near")
    sets = match.sets_of(sc)
    assert [(x["no"], x["final"], x["target"]) for x in sets] == [(1, [21, 0], 21), (2, [0, 21], 21), (3, [15, 0], 15)]
    assert sc[21]["server"] == "them" and sc[21]["before"] == [0, 0]
    # 세트 중간 짧은 쉬는 시간(작전 타임)으로는 세트가 바뀌지 않는다
    short = [{"id": k, "start": k * 30.0 + (60 if k > 5 else 0), "end": k * 30.0 + 8 + (60 if k > 5 else 0),
              "serve_side": "near"} for k in range(10)]
    assert {x["set"] for x in match.score_rallies(short, "near")} == {1}


def test_warmup_dropped_and_manual_set_start():
    """경기 전 몸풀기(낮은 점수 뒤 긴 휴식)는 점수에서 빼고, 사용자가 고른 '여기부터 새 세트'로 세트를 나눈다."""
    rallies, t = [], 0.0

    def add(side, n, gap=20.0):
        nonlocal t
        for _ in range(n):
            rallies.append({"id": len(rallies), "start": t, "end": t + 8, "serve_side": side})
            t += 8 + gap

    add("far", 5)                          # 몸풀기 중 잡힌 공
    t += 120
    add("near", 21)                        # 1세트 21:0
    t += 80                                # 짧은 세트 휴식(80초)도 세트 끝 점수면 나눈다
    add("far", 10)                         # 2세트(우리 먼 쪽)
    sc = match.score_rallies(rallies, "near")
    assert all(s["warmup"] for s in sc[:5]) and sc[5]["before"] == [0, 0]
    sets = match.sets_of(sc)
    assert [(x["no"], x["final"]) for x in sets] == [(1, [21, 0]), (2, [9, 0])]   # 영상 마지막 랠리는 득점 팀 모름
    # 사용자가 2세트 중간(랠리 31)을 새 세트로 고르면 3세트가 된다(점수가 덜 됐으니 확인 필요 표시)
    sc = match.score_rallies(rallies, "near", starts=[31])
    sets = match.sets_of(sc)
    assert [x["no"] for x in sets] == [1, 2, 3] and sets[1]["forced"]


def test_set_starts_setting_validated(tmp_path):
    c = TestClient(server.create_app(data_dir=tmp_path / "d"))
    r = c.post("/api/uploads", json={"filename": "a.mp4", "size": 10, "kind": "match",
                                     "match": {"set_starts": ["x"]}})
    assert r.status_code in (400, 404, 405, 422)


def test_known_set_count_splits_at_longest_breaks():
    """세트 수를 알면 몸풀기 뒤 가장 긴 휴식에서 나눈다(작전 타임으로 코트가 빈 짧은 휴식은 지나친다)."""
    rallies, t = [], 0.0

    def add(side, n, gap=20.0):
        nonlocal t
        for _ in range(n):
            rallies.append({"id": len(rallies), "start": t, "end": t + 8, "serve_side": side})
            t += 8 + gap

    add("far", 6)
    t += 110                               # 경기 전 인사
    add("near", 30)
    t += 120                               # 세트 사이(점수가 틀려 세트 끝 점수가 아니어도)
    add("far", 20)
    t += 80                                # 작전 타임 두 번
    add("near", 20)
    sc = match.score_rallies(rallies, "near", n_sets=2)
    assert sum(s.get("warmup", False) for s in sc) == 6
    assert [s["id"] for s in sc if s.get("set_end")] == [35]
    assert {s["set"] for s in sc} == {1, 2}


def test_court_map_any_tap_order():
    """코트 네 모서리는 어떤 순서로 눌러도 된다: 화면 아래 두 점이 가까운 엔드라인."""
    corners = [(0.355, 0.30), (0.06, 0.865), (0.655, 0.30), (0.865, 0.875)]
    H = match.court_map(corners)
    for (x, y), want in [((0.06, 0.865), (0, 0)), ((0.865, 0.875), (1, 0)), ((0.655, 0.30), (1, 1))]:
        p = H @ [x, y, 1]
        assert abs(p[0] / p[2] - want[0]) < 1e-6 and abs(p[1] / p[2] - want[1]) < 1e-6
    assert match.court_map([(0.1, 0.1)] * 4) is None          # 한 점만 누른 것: 코트 아님
    assert match.court_map("x") is None


def test_receive_formation_counts_and_split():
    """가까운 코트 뒤쪽에 선 사람 수: 리시브 대형(상대 서브)이면 많고, 우리 서브면 적다."""
    H = match.court_map([(0.0, 1.0), (1.0, 1.0), (0.7, 0.3), (0.3, 0.3)])
    inv = np.linalg.inv(H)

    def at(X, Y):                       # 코트 좌표 → 화면 비율
        p = inv @ [X, Y, 1]
        return [p[0] / p[2], p[1] / p[2]]
    receive = [at(x, 0.15) for x in (0.1, 0.3, 0.5, 0.7, 0.9)] + [at(0.5, 0.45), at(0.5, 0.9)]
    serving = [at(0.2, 0.45), at(0.8, 0.48), at(0.5, -0.05), at(-0.3, 0.1)]   # 서버는 엔드라인 밖, 선심은 옆
    assert match.receive_count(receive, H) == (5, 6)
    assert match.receive_count(serving, H) == (0, 2)
    lo, hi = match.split_formations([1, 2, 1, 6, 5, 7, 2, 1, 6, 3, 5])
    assert lo < 2 < 5 < hi
    assert match.split_formations([2, 2, 2, 3, 2, 2, 2]) is None             # 갈리지 않으면 쓰지 않는다


def test_formation_sides_uses_people_before_serve(monkeypatch, tmp_path):
    """서브 호루라기 뒤 장면에서 리시브 대형을 세어 서브 쪽을 정하고, 코트가 비면 표시한다."""
    from volleycoach import wide

    video = tmp_path / "v.mp4"
    court = [(0.0, 1.0), (1.0, 1.0), (0.7, 0.3), (0.3, 0.3)]
    H = match.court_map(court)
    inv = np.linalg.inv(H)

    def box(X, Y):                      # 발이 코트 (X, Y)에 있는 사람 상자(픽셀)
        p = inv @ [X, Y, 1]
        x, y = p[0] / p[2] * 64, p[1] / p[2] * 36
        return [x - 1, y - 6, 2, 6, 0.9]
    plan = {0: "far", 1: "near", 2: "far", 3: "near", 4: "far", 5: "near", 6: "empty"}
    starts = [2.0 + 5 * k for k in range(7)]
    cap_times = []

    class Cap:
        def __init__(self, path):
            self.t = 0
        def set(self, prop, ms):
            self.t = ms / 1000
            cap_times.append(self.t)
        def read(self):
            return True, np.zeros((36, 64, 3), np.uint8)
        def release(self):
            pass

    def find(det, img):
        k = max(i for i, s in enumerate(starts) if s - 1 <= cap_times[-1])
        kind = plan[k]
        if kind == "far":
            return [box(x, 0.15) for x in (0.1, 0.3, 0.5, 0.7, 0.9)] + [box(0.5, 0.45)]
        if kind == "near":
            return [box(0.3, 0.45), box(0.6, 0.45), box(0.5, 0.15)]
        return []
    monkeypatch.setattr(match.cv2, "VideoCapture", Cap)
    monkeypatch.setattr(wide, "_detector", lambda s=0.3: None)
    monkeypatch.setattr(wide, "find_boxes", find)
    rallies = [{"id": k, "start": s, "end": s + 3, "serve_side": "near"} for k, s in enumerate(starts)]
    whistles = [{"t": s - 1.0, "kind": "serve"} for s in starts]
    assert match.formation_sides(video, rallies, court, whistles)
    assert [r["serve_side"] for r in rallies[:6]] == ["far", "near"] * 3
    assert rallies[6]["on_court"] == 0 and rallies[1]["on_court"] == 3
    assert 1.0 <= cap_times[0] - (starts[0] - 1.0) <= 4.0       # 호루라기 뒤 장면에서 센다


def test_court_setting_validated(tmp_path):
    c = TestClient(server.create_app(data_dir=tmp_path / "d"))
    r = c.post("/api/uploads", json={"filename": "a.mp4", "size": 10, "kind": "match",
                                     "match": {"court": [[0, 0], [1, 1]]}})
    assert r.status_code in (400, 404, 405, 422)


def _set_of(sides, start=0.0, gap=20.0, sure=None):
    out = []
    for k, sd in enumerate(sides):
        out.append({"id": k, "start": start + k * gap, "end": start + k * gap + 8, "serve_side": sd, "flights": 10,
                    "sure": True if sure is None else sure[k], "heard": {"serve": True}})
    return out


def test_fit_finals_fixes_least_sure_rally():
    """실제 점수를 알면 가장 의심스러운 랠리의 서브 쪽(=앞 랠리 득점 팀)을 고쳐 맞춘다."""
    # 우리=near. near가 21점, far가 19점이 되도록: 서브 쪽 순서를 만든 뒤 하나를 틀리게 한다
    truth = ["near"] + ["near", "far"] * 19 + ["near", "near"]
    sides = list(truth)
    sides[10] = "far" if sides[10] == "near" else "near"          # 판정 하나가 틀림(확신 낮음)
    sure = [True] * len(sides)
    sure[10] = False
    res = {"settings": {"our_side": "near", "set_no": 1}, "rallies": _set_of(sides, sure=sure), "overrides": {}}
    good = match.sets_of(match.score_rallies(_set_of(truth), "near"))[0]["final"]
    bad = match.sets_of(match.score_rallies(res["rallies"], "near"))[0]["final"]
    assert good != bad
    f = match.fit_finals(res, [good])
    assert f["matched"] and f["sets"] == [good]
    assert list(f["changed"]) == ["9"]                     # 틀린 서브 쪽(10) 바로 앞 랠리의 득점 팀
    # 사용자가 직접 고친 것은 건드리지 않는다
    f2 = match.fit_finals(res, [good], {"9": f["changed"]["9"]})
    assert f2["changed"] == {} and f2["matched"]


def test_fit_finals_drops_fake_short_rally():
    """서브 아닌 호루라기로 생긴 짧은 가짜 랠리는 빼서 맞춘다."""
    truth = ["near", "near", "far", "far", "near"] * 8
    rallies = _set_of(truth)
    fake = {"id": 99, "start": rallies[5]["start"] + 9, "end": rallies[5]["start"] + 11, "serve_side": "far",
            "flights": 2, "sure": False, "heard": {"serve": False}}
    rallies = rallies[:6] + [fake] + rallies[6:]
    good = match.sets_of(match.score_rallies(_set_of(truth), "near"))[0]["final"]
    res = {"settings": {"our_side": "near", "set_no": 1}, "rallies": rallies, "overrides": {}}
    f = match.fit_finals(res, [good])
    assert f["matched"] and f["changed"].get("99") == "skip"


def test_fit_endpoint(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    c = TestClient(server.create_app(data_dir=tmp_path / "d", archive_dir=tmp_path / "a"))
    up = c.post("/api/uploads", json={"filename": "s.mp4", "size": 0, "stream": True, "kind": "match",
                                      "match": {"our_side": "near"}}).json()["upload_id"]
    c.put(f"/api/uploads/{up}?offset=0", content=b"x" * 10)
    c.post(f"/api/uploads/{up}/complete", json={"size": 10})
    wait_done(c, up)
    r = c.post(f"/api/jobs/{up}/fit", json={"finals": [[2, 0]], "overrides": {}})
    assert r.status_code == 200
    b = r.json()
    assert set(b) >= {"overrides", "changed", "matched", "sets"}
    assert c.post(f"/api/jobs/{up}/fit", json={"finals": [[2, "x"]]}).status_code == 400
    # 맞춘 내용(fit)은 설정으로 저장된다
    r = c.post(f"/api/jobs/{up}/match", json={"settings": {"fit": {"finals": [[2, 0]], "changed": b["changed"]}},
                                              "overrides": b["overrides"]})
    assert r.status_code == 200
    assert wait_done(c, up)["match"]["settings"]["fit"]["finals"] == [[2, 0]]


def test_board_reads_which_card_changed(tmp_path):
    """점수판 칸이 랠리 사이에 바뀌면 그 칸 팀 득점. 지나가는 사람이 잠깐 가려도 서브 직전 몇 초의 가운데 값으로 본다."""
    import cv2

    from volleycoach import board

    path = tmp_path / "b.mp4"
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (160, 90))
    serves = [5.0 + 10 * k for k in range(8)]
    winners = [0, 1, 1, 0, 0, 1, 0]                  # 랠리 k를 이긴 칸
    rng = np.random.default_rng(0)
    pats = [rng.integers(0, 255, (20, 14), dtype=np.uint8) for _ in range(30)]
    for f in range(80 * 10):
        t = f / 10
        img = np.full((90, 160, 3), 120, np.uint8)
        done = [k for k in range(7) if serves[k] + 4 < t]          # 랠리 끝난 뒤 점수를 넘긴다
        a = sum(1 for k in done if winners[k] == 0)
        b = sum(1 for k in done if winners[k] == 1)
        img[30:50, 40:54] = pats[a][..., None]
        img[30:50, 60:74] = pats[10 + b][..., None]
        if int(t) % 10 == 2:                                        # 사람이 잠깐 가림
            img[25:55, 35:80] = 30
        w.write(img)
    w.release()
    boxes = [[40 / 160, 30 / 90, 54 / 160, 50 / 90], [60 / 160, 30 / 90, 74 / 160, 50 / 90]]
    ch = board.board_changes(path, boxes, serves)
    cells = board.changed_cells(ch)
    assert [c for c, _ in cells] == winners
    one = board.changed_cells([ch[0]])               # 한 칸만: 바뀜(0) / 안 바뀜(-1)
    assert [c for c, _ in one] == [0 if x == 0 else -1 for x in winners]
    assert board.clean_boxes([[0.1, 0.1, 0.2, 0.2]]) and board.clean_boxes([[0, 0, 2, 1]]) is None


def test_board_sides_votes_and_user_given_side():
    sides = ["near", "far", "near", "far", "near", "far", "near", "far", "near", "far"]
    rallies = [{"id": k, "serve_side": s, "sure": k != 5} for k, s in enumerate(sides)]
    truth_winner = sides[1:]                          # 랠리 k를 이긴 쪽 = 다음 서브 쪽
    truth_winner[4] = "near"                          # 서브 쪽 판단 5번이 틀림(확신 없음)
    cells = [((0 if w == "near" else 1), 0.9) for w in truth_winner] + [(None, 0.0)]
    set_of = {k: 1 for k in range(10)}
    info = match.board_sides(rallies, cells, set_of)
    assert info[1]["map"] == "near" and rallies[5]["serve_side"] == "near" and rallies[5]["by_board"]
    # 서브 쪽 판단이 엉망이어도 사용자가 칸의 쪽을 알려 주면 점수판을 따른다
    bad = [{"id": k, "serve_side": "near", "sure": True} for k in range(10)]
    info = match.board_sides(bad, cells, set_of, fixed="near")
    assert info[1]["given"] and [r["serve_side"] for r in bad[1:]] == truth_winner


def test_load_match_falls_back_to_archive(tmp_path):
    """로컬 out 폴더는 있는데 report.json이 없으면(서버 재시작 등) 보관본을 읽는다."""
    import json as _json

    from volleycoach.server import Jobs
    jobs = Jobs(tmp_path / "jobs", archive=tmp_path / "arc")
    jid = "a" * 32
    (jobs.dir(jid) / "out").mkdir(parents=True)
    (tmp_path / "arc" / jid).mkdir(parents=True)
    (tmp_path / "arc" / jid / "report.json").write_text(_json.dumps({"kind": "match", "rallies": []}), "utf-8")
    assert jobs.load_match(jid) == {"kind": "match", "rallies": [], "layout": []}   # 물을 장면은 읽을 때 정한다
    (jobs.dir(jid) / "out" / "report.json").write_text("{bad", "utf-8")   # 반쯤 쓰인 파일도 건너뛴다
    assert jobs.load_match(jid) is not None


def test_mark_quiet_keeps_long_rally_without_whistle():
    from volleycoach.match import mark_quiet
    wh = [{"t": t, "kind": "serve"} for t in (0, 30, 60)]
    R = [{"id": 0, "start": 1, "end": 20, "flights": 15, "heard": {"serve": True}},
         {"id": 1, "start": 26, "end": 40, "flights": 14, "heard": {"serve": False}},   # 길고 바로 이어짐: 남김
         {"id": 2, "start": 44, "end": 46, "flights": 3, "heard": {"serve": False}},    # 짧음: 뺌
         {"id": 3, "start": 90, "end": 105, "flights": 14, "heard": {"serve": False}}]  # 오래 쉰 뒤: 뺌
    out = mark_quiet(R, wh)
    assert out == {"2": "skip", "3": "skip"}
    assert R[1].get("no_whistle") and not R[1].get("quiet")


def test_mark_quiet_skips_ball_play_after_long_end_whistle():
    """길게 분 '랠리 끝' 호루라기를 서브로 잘못 들으면 득점 뒤 공 주고받기가 랠리처럼 붙는다: 뺀다."""
    from volleycoach.match import mark_quiet
    wh = [{"t": t, "kind": "serve"} for t in (0, 15.2, 18.5, 40, 60)]
    R = [{"id": 0, "start": 5, "end": 15.2, "flights": 12, "heard": {"serve": True, "end": False}},
         {"id": 1, "start": 15.3, "end": 16.5, "flights": 2, "heard": {"serve": True, "end": False}},   # 공 주고받기
         {"id": 2, "start": 22, "end": 30, "flights": 10, "heard": {"serve": True, "end": True}},
         {"id": 3, "start": 44, "end": 50, "flights": 8, "heard": {"serve": True, "end": False}},
         {"id": 4, "start": 50.5, "end": 54, "flights": 6, "heard": {"serve": True, "end": False}},     # 진짜 랠리: 뒤에 바로 이어짐
         {"id": 5, "start": 54.3, "end": 58, "flights": 6, "heard": {"serve": True, "end": False}},
         {"id": 6, "start": 62, "end": 70, "flights": 9, "heard": {"serve": True, "end": True}}]
    out = mark_quiet(R, wh)
    assert out == {"1": "skip", "5": "skip"}
    assert R[1].get("between") and not R[4].get("between")



def test_mark_quiet_keeps_short_rally_with_its_own_end_whistle():
    """앞 랠리에 바로 붙은 짧은 랠리라도 그 안에서 랠리 끝 호루라기가 울렸으면 서브 득점·범실로 끝난 진짜 랠리."""
    from volleycoach.match import mark_quiet
    wh = [{"t": t, "kind": "serve"} for t in (0, 15.2, 22.5, 40)]
    R = [{"id": 0, "start": 5, "end": 15.2, "flights": 12, "heard": {"serve": True, "end": False}},
         {"id": 1, "start": 15.6, "end": 21.0, "flights": 6, "heard": {"serve": True, "end": True}},    # 짧은 진짜 랠리
         {"id": 2, "start": 24, "end": 34, "flights": 10, "heard": {"serve": True, "end": True}},
         {"id": 3, "start": 41, "end": 50, "flights": 9, "heard": {"serve": True, "end": True}}]
    assert mark_quiet(R, wh) == {}
    assert not R[1].get("between")


def test_camera_check_static_and_moving(tmp_path):
    import cv2

    from volleycoach.camera import camera_check
    rng = np.random.default_rng(0)
    bg = (rng.random((400, 1200)) * 255).astype(np.uint8)
    bg = cv2.GaussianBlur(bg, (5, 5), 0)
    for name, pan in (("still.mp4", 0), ("pan.mp4", 6)):
        p = str(tmp_path / name)
        vw = cv2.VideoWriter(p, cv2.VideoWriter_fourcc(*"mp4v"), 10, (480, 270))
        for i in range(300):
            x = min(700, (i * pan) % 700)
            vw.write(cv2.cvtColor(cv2.resize(bg[:, x:x + 480], (480, 270)), cv2.COLOR_GRAY2BGR))
        vw.release()
        got = camera_check(p)
        assert got is not None and got["moving"] == (pan > 0), (name, got)


def test_fit_finds_no_court_swap():
    from volleycoach.match import fit_finals
    # 1세트: 가까운 쪽(우리)이 3번 연속 득점, 2세트: 코트를 안 바꿔 여전히 가까운 쪽이 우리
    R = [{"id": k, "start": k * 20.0 + (300 if k >= 21 else 0), "end": k * 20.0 + 8 + (300 if k >= 21 else 0),
          "serve_side": "near", "sure": True, "flights": 10, "heard": {"serve": True}} for k in range(42)]
    res = {"settings": {"our_side": "near", "set_no": None, "sets_total": 2}, "rallies": R, "overrides": {}}
    out = fit_finals(res, [[21, 0], [21, 0]])
    assert out["swap_sets"] is False and out["matched"] and not out["changed"]


def test_board_video_upload_links_to_match(tmp_path, monkeypatch):
    """점수판 영상을 먼저 올리고, 경기 영상 설정에 그 번호를 적으면 분석에 함께 넘어간다(다 쓰면 지움)."""
    got = {}

    def analyze(video, out, settings, on_progress=None, board_video=None):
        got["board"] = board_video
        got["exists"] = board_video is not None and Path(board_video).exists()
        return fake_analyze_match(video, out, settings, on_progress)

    monkeypatch.setattr(server, "analyze_match", analyze)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    c = TestClient(server.create_app(data_dir=tmp_path / "d", archive_dir=tmp_path / "a"))
    r = c.post("/api/uploads", json={"filename": "board.mp4", "size": 0, "stream": True, "kind": "board"})
    assert r.status_code == 200
    bid = r.json()["upload_id"]
    assert c.put(f"/api/uploads/{bid}?offset=0", content=b"b" * 500).status_code == 200
    r = c.post(f"/api/uploads/{bid}/complete", json={"size": 500})
    assert r.status_code == 200 and r.json()["board_id"] == bid
    bad = c.post("/api/uploads", json={"filename": "set.mp4", "size": 10, "kind": "match",
                                       "match": {"board_video": "0" * 32, "board": [[0.1, 0.1, 0.2, 0.2]]}})
    assert bad.status_code == 400                                   # 없는 점수판 영상
    r = c.post("/api/uploads", json={"filename": "set.mp4", "size": 0, "stream": True, "kind": "match",
                                     "match": {"board_video": bid, "board": [[0.1, 0.1, 0.2, 0.2], [0.3, 0.1, 0.4, 0.2]],
                                               "board_sides": ["near", None]}})
    assert r.status_code == 200
    up = r.json()["upload_id"]
    assert c.put(f"/api/uploads/{up}?offset=0", content=b"x" * 1000).status_code == 200
    job = c.post(f"/api/uploads/{up}/complete", json={"size": 1000}).json()["job_id"]
    b = wait_done(c, job)
    assert b["state"] == "done"
    assert got["exists"] and Path(got["board"]).name == "board.mp4"
    assert not Path(got["board"]).exists()                          # 분석에만 쓰고 지움
    assert not list((tmp_path / "d" / "jobs" / bid).glob("input.*"))  # 따로 올린 영상도 정리
    # 분석 뒤 팀 이름을 고칠 때 설정에 점수판 영상 번호가 남아 있어도 된다
    r = c.post(f"/api/jobs/{job}/match", json={"settings": {"us": "새싹", "board_video": bid}})
    assert r.status_code == 200, r.text


def test_board_states_ignore_hands_and_find_changes():
    """점수판 칸: 넘기는 손·지나가는 사람(앞뒤 모습이 같음)은 무시하고, 숫자가 바뀐 순간만 찾는다."""
    from volleycoach import board
    rng = np.random.default_rng(0)
    looks = [rng.normal(0, 1, 192) for _ in range(4)]          # 점수 0, 1, 2, 3의 칸 모습
    hand = rng.normal(0, 1, 192)
    t = np.arange(0, 120, 0.5)
    seq = []
    for x in t:
        k = 0 if x < 30 else 1 if x < 60 else 2 if x < 95 else 3
        v = looks[k]
        if 28.5 <= x < 31.5 or 45 <= x < 48 or 93 <= x < 96:    # 넘기는 손(30, 95초), 그냥 가림(45초)
            v = hand
        seq.append(v + rng.normal(0, 0.05, 192))
    got = board.cell_changes(t, np.array(seq, np.float32))
    assert [round(x) for x, _ in got] == [30, 60, 95] or [abs(x - y) <= 2 for (x, _), y in zip(got, (30, 60, 95))] == [True] * 3
    assert len(got) == 3


def test_assign_points_skips_fragments_and_revives():
    """점수판이 바뀐 순간마다 랠리 하나: 득점 뒤 공 주고받기 조각은 빠지고, 뺐던 진짜 랠리는 살아난다."""
    R = [{"id": 0, "start": 10, "end": 20, "flights": 10},
         {"id": 1, "start": 20.3, "end": 22, "flights": 2},          # 득점 뒤 공 주고받기(점수판은 23초에 넘김)
         {"id": 2, "start": 40, "end": 50, "flights": 12},
         {"id": 3, "start": 70, "end": 78, "flights": 9}]            # 랠리 아님으로 뺐던 진짜 랠리
    assigned, missed = match.assign_points(R, [(23.0, 0, 1.0), (54.0, 1, 1.0), (82.0, 0, 1.0), (200.0, 1, 1.0)])
    assert {i: c for i, (c, _, _) in assigned.items()} == {0: 0, 2: 1, 3: 0}
    assert missed == [200.0]


def test_huddle_dips_trim_rally_end_and_skip_celebration_play():
    spread = [[0.1, 0.1], [0.9, 0.1], [0.5, 0.4], [0.2, 0.35], [0.8, 0.3]]     # 흩어져 선 자리
    huddle = [[0.48, 0.2], [0.52, 0.21], [0.5, 0.23], [0.46, 0.22], [0.9, 0.05]]
    samples = [(t, huddle if 20 <= t <= 22 or 40 <= t <= 41 or t == 60 else spread) for t in range(70)]
    dips = match.huddle_dips(samples)
    assert dips == [(20.0, 22.0), (40.0, 41.0)]                 # 한 장만 모인 60초는 세레모니가 아니다
    assert match.huddle_spread([[0.5, 0.2], [0.5, 0.21]]) is None   # 셋보다 적으면 모름
    rallies = [{"id": 0, "start": 10.0, "end": 26.0},             # 세레모니가 끝에 붙은 랠리 → 끝을 당긴다
               {"id": 1, "start": 40.5, "end": 44.0},             # 세레모니 중 공 주고받기 → 랠리 아님
               {"id": 2, "start": 50.0, "end": 58.0}]
    ov = {}
    match.apply_huddles(rallies, dips, ov)
    assert rallies[0]["end"] == 20.0 and rallies[0]["huddle"]
    assert rallies[1]["quiet"] and rallies[1]["huddle_skip"] and ov == {"1": "skip"}
    assert rallies[2]["end"] == 58.0 and "huddle" not in rallies[2]
    long = [{"id": 0, "start": 10.0, "end": 40.0}]               # 세레모니 뒤로 오래 이어지면(붙은 랠리) 건드리지 않음
    match.apply_huddles(long, dips[:1], {})
    assert long[0]["end"] == 40.0


def test_play_glued_to_previous_rally_then_celebration_is_not_a_rally():
    """길게 분 끝 호루라기를 서브 호루라기로 들어 득점 뒤 장면이 랠리로 떨어져 나온 경우."""
    dips = [(24.0, 26.0), (64.0, 66.0)]
    rallies = [{"id": 0, "start": 10.0, "end": 22.1},             # 진짜 랠리
               {"id": 1, "start": 22.3, "end": 35.0},             # 끝나자마자 시작 + 1.7초 뒤 세레모니 → 득점 뒤 장면
               {"id": 2, "start": 60.0, "end": 70.0}]             # 앞 랠리와 떨어져 시작한 랠리는 그대로(끝만 당김)
    ov = {}
    match.apply_huddles(rallies, dips, ov)
    assert rallies[1]["quiet"] and rallies[1]["huddle_skip"] and ov == {"1": "skip"}
    assert not rallies[0].get("quiet") and not rallies[2].get("quiet") and rallies[2]["end"] == 64.0


def test_two_views_decide_serve_side_and_drop_bad_view():
    """반대편 영상: 각 영상이 자기 쪽 코트 뒤쪽 사람 수를 센다. 서브하는 팀 뒤가 비어 있다."""
    truth = ["near", "far"] * 6 + ["near"] * 2 + ["far"] * 2
    near = [1.0 if s == "near" else 5.0 for s in truth]
    far = [1.0 if s == "far" else 5.0 for s in truth]
    near[3] = 1.0                                  # 경기 영상이 하나 잘못 셈(먼 쪽 서브인데 가까운 뒤가 비어 보임)
    far[3] = 1.0
    ball = [dict(id=k, serve_side=s, sure=True) for k, s in enumerate(truth)]
    ball[5]["serve_side"] = "near"                 # 공 궤적 판단도 하나 틀림
    R = [dict(r) for r in ball]
    info = match.decide_sides(R, near, far)
    assert info["used"] == ["far", "near"]
    assert [r["serve_side"] for r in R][:3] == truth[:3] and R[5]["serve_side"] == "far"
    assert R[3]["sure"] is False                   # 두 영상이 엇갈리면 확인 필요
    assert all(r["sure"] for k, r in enumerate(R) if k != 3)
    assert R[0]["receive"] == 1.0 and R[0]["receive_far"] == 5.0
    # 반대편 영상이 사람을 제대로 못 센 경우(멀거나 가림): 공 궤적과 안 맞으니 빼고 경기 영상만 쓴다
    junk = [1.0, 1.0, 5.0, 1.0, 5.0, 5.0, 1.0, 5.0, 1.0, 1.0, 5.0, 1.0, 5.0, 1.0, 5.0, 1.0]
    R = [dict(r) for r in ball]
    info = match.decide_sides(R, [1.0 if s == "near" else 5.0 for s in truth], junk)
    assert info["used"] == ["near"] and [r["serve_side"] for r in R] == truth


def test_second_video_whistles_and_huddles_merge():
    main = [{"t": 10.0, "kind": "serve"}, {"t": 30.0, "kind": "end"}]
    extra = [{"t": 5.2, "kind": "serve"}, {"t": 40.0, "kind": "serve"}, {"t": -10.0, "kind": "end"}]
    assert match.merge_whistles(main, extra, 5.0) == 1          # 10.2는 이미 들은 것, 음수 시각은 버림
    assert [w["t"] for w in main] == [10.0, 30.0, 45.0] and main[2]["second"]
    assert match.merge_spans([(10, 12), (12.5, 14), (30, 31)]) == [(10, 14), (30, 31)]
    assert match.court_empty({"on_court": 1.0, "on_court_far": 6.0}) is False   # 반대편엔 선수들이 있다
    assert match.court_empty({"on_court": 1.0, "on_court_far": 0.0})
    assert match.court_empty({"on_court": 1.0}) and not match.court_empty({})


def test_score_fix_saved_as_match_truth(tmp_path, monkeypatch):
    """고친 랠리·점수 → 경기 정답(_labels/match-작업.json). 처음 자동 결과와 비교한 오차를 코치 화면에 보여 준다."""
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    c = TestClient(server.create_app(data_dir=tmp_path / "d"))
    r = c.post("/api/uploads", json={"filename": "set1.mp4", "size": 0, "stream": True, "kind": "match",
                                     "match": {"us": "새싹", "them": "번개", "our_side": "far", "set_no": 1}})
    up = r.json()["upload_id"]
    c.put(f"/api/uploads/{up}?offset=0", content=b"x" * 1000)
    c.post(f"/api/uploads/{up}/complete", json={"size": 1000})
    wait_done(c, up)
    # 이름만 바꾸면 정답이 아니다
    c.post(f"/api/jobs/{up}/match", json={"settings": {"them": "천둥"}})
    wait_done(c, up)
    assert c.app.state.labels.get(f"match-{up}") is None
    r = c.post(f"/api/jobs/{up}/match", json={"overrides": {"0": "them", "2": "skip"}, "keep_video": True})
    assert r.status_code == 200 and r.json()["video_kept"]
    wait_done(c, up)
    rec = c.app.state.labels.get(f"match-{up}")
    assert rec["kind"] == "match" and rec["auto"]["sets"]
    t = rec["truth"]["rallies"]
    assert [x["point"] for x in t] == ["them", None]            # 랠리 아님(2번)은 빠지고, 마지막 랠리는 득점 팀 모름
    assert t[1]["serve"] == "them" and t[1]["side"] == "near"    # 앞 랠리를 딴 팀이 서브, 상대 코트 = 가까운 쪽
    for _ in range(50):
        if (c.app.state.labels.get(f"match-{up}") or {}).get("video"):
            break
        time.sleep(0.05)
    lab = c.get("/api/coach/labels").json()
    assert lab["count"] == 0 and len(lab["matches"]) == 1        # 장면 정답과 따로 센다
    m = lab["matches"][0]
    assert m["job_id"] == up and m["eval"]["point_bad"] and "랠리" in m["line"]
    s = lab["match_samples"][0]
    assert s["truth"] == rec["truth"] and s["settings"]["our_side"] == "far" and s["checked_by"] == "user"


def test_end_whistle_heard_as_serve_within_cycle():
    w = [{"t": 10.0, "kind": "serve"}, {"t": 16.5, "kind": "serve"}, {"t": 26.0, "kind": "serve"},
         {"t": 41.0, "kind": "end"}, {"t": 50.0, "kind": "serve"}]          # 26: 서브 범실 뒤 10초 만의 진짜 서브
    out = match.fix_serve_whistles(w)
    assert [x["kind"] for x in out] == ["serve", "end", "serve", "end", "serve"] and out[1]["was"] == "serve"


def test_whistles_alternate_end_then_serve():
    """끝·서브 호루라기는 번갈아 나온다: 길게 분 끝 호루라기와 짧게 분 서브 호루라기가 서로 바뀌어 들린 경우."""
    mk = lambda t, kind, dur: {"t": t, "kind": kind, "dur": dur}
    base = [mk(20.0 * k, "serve", 0.55 + 0.05 * (k % 3)) for k in range(6)]      # 이 주심의 보통 서브(0.55~0.65초)
    ends = [mk(20.0 * k + 12, "end", 0.12) for k in range(4)]                     # 보통 끝(0.12초)
    swap = [mk(140.0, "serve", 0.29),     # 랠리 끝인데 서브로 들림
            mk(156.5, "end", 0.34),       # 서버가 늦게 나와 짧게 분 서브 허락
            mk(188.8, "end", 0.08),       # 랠리 끝
            mk(197.9, "serve", 0.72),     # 다음 서브
            mk(212.2, "serve", 0.32),     # 랠리 끝(서브로 들림): 다음 서브와 8초 차이
            mk(220.5, "serve", 1.01)]
    out = match.fix_serve_whistles(base + ends + swap)
    kinds = {w["t"]: w["kind"] for w in out}
    assert [kinds[t] for t in (140.0, 156.5, 188.8, 197.9, 212.2, 220.5)] == \
        ["end", "serve", "end", "serve", "end", "serve"]
    assert all(kinds[w["t"]] == "serve" for w in base) and all(kinds[w["t"]] == "end" for w in ends)
    # 끝 호루라기를 못 들어 서브만 이어져도(20초 간격) 서브는 서브로 둔다
    only = [mk(20.0 * k, "serve", 0.45 + 0.1 * (k % 2)) for k in range(8)] + [mk(200.0, "end", 0.1), mk(230, "end", 0.15),
                                                                               mk(260, "end", 0.12)]
    assert all(w["kind"] == "serve" for w in match.fix_serve_whistles(only) if w["t"] < 160)
    # 끝 호루라기 3초 뒤 긴 호루라기, 그 뒤 2분 동안 호루라기 없음: 서브 허락이 아니라 작전 타임·교체 호루라기
    pause = base + ends + [mk(112.0, "end", 0.13), mk(115.1, "serve", 0.9), mk(240.0, "serve", 0.53), mk(252.0, "end", 0.1)]
    assert {w["t"]: w["kind"] for w in match.fix_serve_whistles(pause)}[115.1] == "other"


def test_long_pause_with_full_court_is_not_warmup():
    full = [{"on_court": 11} for _ in range(10)]
    few = [{"on_court": 4} for _ in range(5)]
    assert not match.looks_warmup(full[:4], full + few) and match.looks_warmup(few, full + few)
    assert match.looks_warmup(full[:2], full)            # 사람 수를 셀 수 없으면 예전처럼 몸풀기로 본다


def test_long_ball_play_without_whistle_is_not_a_rally():
    w = [{"t": 10.0 + 20 * k, "kind": "serve"} for k in range(4)]
    mk = lambda i, s, e, n, heard: {"id": i, "start": s, "end": e, "flights": n,
                                    "heard": {"serve": heard, "end": False}}
    r = [mk(0, 11, 20, 8, True), mk(1, 31, 40, 9, True), mk(2, 46, 107, 66, False),   # 61초 공 놀이(공기압 재기)
         mk(3, 145, 158, 20, False), mk(4, 161, 170, 9, True)]                          # 13초: 호루라기 못 들은 랠리
    r[2]["start"], r[2]["end"] = 46, 107
    r.insert(3, mk(5, 125, 135, 9, True))
    out = match.mark_quiet(r, w)
    assert out == {"2": "skip"} and r[4].get("no_whistle")


def test_ball_play_after_quiet_play_stays_quiet():
    w = [{"t": 200.0 + 20 * k, "kind": "serve"} for k in range(4)]
    mk = lambda i, s, e, n, heard: {"id": i, "start": s, "end": e, "flights": n,
                                    "heard": {"serve": heard, "end": False}}
    r = [mk(0, 10, 20, 8, True), mk(1, 60, 90, 20, False),       # 경기 전 공 놀이(호루라기 없음)
         mk(2, 96, 114, 18, False), mk(3, 201, 210, 9, True)]    # 그 바로 뒤 공 놀이도 랠리 아님
    assert match.mark_quiet(r, w) == {"1": "skip", "2": "skip"}


def test_empty_court_for_a_minute_ends_the_set_even_if_score_is_off():
    """코트가 1분 넘게 비면(세트 사이 코트 교대) 점수가 세트 끝이 아니어도 세트를 나누고 확인 필요로 표시한다.
    1분이 안 되게 빈 작전 타임은 세트를 나누지 않는다."""
    rallies, t = [], 0.0

    def add(side, n, gap=20.0):
        nonlocal t
        for _ in range(n):
            rallies.append({"id": len(rallies), "start": t, "end": t + 8, "serve_side": side})
            t += 8 + gap

    add("near", 14)                        # 1세트: 랠리를 놓쳐 14:0 에서 끝난 것처럼 보임(실제는 21점)
    brk0 = t
    t += 150
    add("near", 12)                        # 2세트
    to0 = t
    t += 40
    add("far", 5)
    empty = [[brk0 + 5, brk0 + 120], [to0 + 3, to0 + 33]]
    sc = match.score_rallies(rallies, "near", empty=empty)
    sets = match.sets_of(sc)
    assert [x["no"] for x in sets] == [1, 2] and sets[0]["forced"] and sc[14]["before"] == [0, 0]
    assert {x["set"] for x in match.score_rallies(rallies, "near")} == {1}     # 코트가 빈 걸 모르면 안 나뉨


def _kit_rallies(kits, gaps):
    """kits: 랠리마다 카메라 쪽 유니폼 색, gaps: 랠리 뒤 쉬는 시간(초)."""
    out, t = [], 0.0
    for i, (k, g) in enumerate(zip(kits, gaps)):
        out.append({"id": i, "start": t, "end": t + 8, "serve_side": "near", "kit": k})
        t += 8 + g
    return out


def test_kit_swaps_finds_court_change_by_uniform_colour():
    """카메라 쪽 팀 유니폼(흰색 ↔ 남색)이 바뀐 곳이 코트 교대. 한 랠리만 색이 튀어도(사람이 가림) 교대가 아니다."""
    dark, white = [60, 128, 125], [222, 127, 130]
    kits = [dark] * 12 + [white] * 12
    kits[5] = white                                    # 카메라 앞을 흰 옷 심판이 지나감
    gaps = [15.0] * 24
    gaps[11] = 70.0
    sw = match.kit_swaps(_kit_rallies(kits, gaps))
    assert len(sw) == 1 and sw[0][2] == "kit" and sw[0][0] == 11 * 23 + 8
    # 두 팀 다 검은 옷: 아무것도 찾지 않는다
    near_same = [[55 + (i % 3) * 4, 128, 126] for i in range(24)]
    assert match.kit_swaps(_kit_rallies(near_same, gaps)) == []
    # 바로 이어진 랠리 사이(쉬는 시간 없음)는 교대가 아니다
    gaps2 = [15.0] * 24
    assert match.kit_swaps(_kit_rallies([dark] * 12 + [white] * 12, gaps2)) == []


def test_uniform_swap_splits_set_even_if_pause_is_short():
    """유니폼이 바뀌면 쉬는 시간이 1분이 안 돼도 세트 사이. 마지막 세트 8점 코트 교대는 세트를 나누지 않는다."""
    rallies, t = [], 0.0

    def add(side, n, gap=20.0):
        nonlocal t
        for _ in range(n):
            rallies.append({"id": len(rallies), "start": t, "end": t + 8, "serve_side": side})
            t += 8 + gap

    add("near", 19)                        # 1세트: 랠리 두 개를 놓쳐 19:0에서 끝난 것처럼 보임
    b0 = t
    t += 25
    add("far", 10)
    sw = [[b0 - 20 + 8, b0 + 25, "kit"]]
    sc = match.score_rallies(rallies, "near", empty=sw)
    sets = match.sets_of(sc)
    assert [x["no"] for x in sets] == [1, 2] and sets[0]["forced"] and sc[19]["before"] == [0, 0]
    assert {x["set"] for x in match.score_rallies(rallies, "near")} == {1}
    # 마지막 세트(15점) 7:0에서 유니폼이 바뀜 = 8점 코트 교대: 세트는 그대로
    rallies, t = [], 0.0
    add("near", 8)
    b0 = t
    t += 25
    add("near", 4)
    sc = match.score_rallies(rallies, "near", target=15, first_set=3, empty=[[b0 - 20, b0 + 25, "kit"]])
    assert {x["set"] for x in sc} == {3}
    assert match.empty_between([[10, 30, "kit"]], 9, 31) and not match.empty_between([[10, 30]], 9, 31)


def test_known_set_count_prefers_court_change_over_longer_pause():
    rallies, t = [], 0.0

    def add(side, n, gap=20.0):
        nonlocal t
        for _ in range(n):
            rallies.append({"id": len(rallies), "start": t, "end": t + 8, "serve_side": side})
            t += 8 + gap

    add("near", 20)
    pause0 = t
    t += 130                               # 심판 합의·부상으로 길게 섰지만 선수들은 코트에
    add("near", 16)
    brk0 = t
    t += 100                               # 세트 사이: 코트가 빔
    add("far", 20)
    sc = match.score_rallies(rallies, "near", n_sets=2, empty=[[brk0 + 4, brk0 + 90]])
    assert [s["id"] for s in sc if s.get("set_end")] == [35] and pause0 > 0


def test_warmup_cut_after_one_minute_when_people_counted():
    rallies, t = [], 0.0

    def add(side, n, people, gap=20.0):
        nonlocal t
        for _ in range(n):
            rallies.append({"id": len(rallies), "start": t, "end": t + 8, "serve_side": side, "on_court": people})
            t += 8 + gap

    add("far", 5, 4)                       # 몸풀기: 코트에 몇 명만
    t += 70                                # 1분 남짓 쉬고 경기 시작
    add("near", 10, 12)
    sc = match.score_rallies(rallies, "near")
    assert all(s["warmup"] for s in sc[:5]) and sc[5]["before"] == [0, 0]
    for r in rallies:
        r.pop("on_court")                  # 사람 수를 모르면 예전처럼 100초는 쉬어야 몸풀기로 본다
    assert not any(s.get("warmup") for s in match.score_rallies(rallies, "near"))


def test_set_end_trims_most_fake_rally_before_court_change():
    """코트 교대 직전 랠리가 세트의 마지막 득점이어야 한다: 그보다 먼저 21점이 되면 가장 가짜 같은 랠리
    (끝 호루라기 없이 앞 랠리 끝나고 5초 만에 시작)부터 빼고, 진짜 랠리(호루라기 둘 다)는 남긴다."""
    winners = ["near", "far"] * 18 + ["near", "near", "near"]          # 우리(near) 21 : 18, 마지막 득점에 세트 끝
    sides = ["near"] + winners[:-1]
    rallies = []
    t = 0.0
    for k, sd in enumerate(sides):
        rallies.append({"id": k, "start": t, "end": t + 8, "serve_side": sd, "flights": 10, "sure": True,
                        "heard": {"serve": True, "end": True}})
        t += 25
        if k == 10:                         # 득점 뒤 코트 옆 공 이동: 앞 랠리 끝나고 5초 만에 '서브'
            rallies.append({"id": 99, "start": rallies[-1]["end"] + 5, "end": rallies[-1]["end"] + 11,
                            "serve_side": "near", "flights": 8, "sure": True, "heard": {"serve": True, "end": False}})
    brk = rallies[-1]["end"]
    for k in range(5):                      # 2세트
        rallies.append({"id": 200 + k, "start": brk + 120 + 25 * k, "end": brk + 128 + 25 * k, "serve_side": "far",
                        "flights": 10, "sure": True, "heard": {"serve": True, "end": True}})
    res = {"settings": {"our_side": "near", "set_no": None}, "rallies": rallies, "overrides": {},
           "empty": [[brk + 5, brk + 100]]}
    before = match.score_match(json.loads(json.dumps(res)))
    assert any(s["after_end"] for s in before["score"] if s["set"] == 1)     # 가짜 때문에 교대 전에 세트가 끝남
    assert match.trim_set_ends(res) == [99]
    assert res["overrides"]["99"] == "skip" and res["rallies"][11]["set_trim"]
    assert res["sets"][0]["final"] == [21, 18]
    assert not any(s["after_end"] for s in res["score"] if s["set"] == 1)
    assert match.trim_set_ends(res) == []                                   # 다시 해도 그대로


def test_drop_unheard_only_when_whistles_are_reliable():
    def rally(i, serve=True, end=True, no_whistle=False):
        r = {"id": i, "start": i * 30.0, "end": i * 30.0 + 10, "serve_side": "near", "sure": True, "flights": 12,
             "heard": {"serve": serve, "end": end}}
        if no_whistle:
            r["no_whistle"] = True
        return r
    good = [rally(i) for i in range(12)] + [rally(20, serve=False, end=False, no_whistle=True)]
    res = {"rallies": good, "overrides": {}}
    assert match.drop_unheard(res) == [20]
    assert res["overrides"]["20"] == "skip" and good[-1]["unheard_skip"]
    assert match.drop_unheard(res) == []          # 두 번 해도 그대로
    # 서브 호루라기를 자주 못 듣는 영상: 호루라기 없는 긴 랠리는 그대로 둔다
    poor = [rally(i, serve=i % 3 != 0) for i in range(12)] + [rally(20, serve=False, end=False, no_whistle=True)]
    res = {"rallies": poor, "overrides": {}}
    assert match.drop_unheard(res) == [] and res["overrides"] == {}


def test_drop_pre_match_scenes_before_serve_rhythm():
    def rally(i, t, dur=8.0, serve=True, end=True):
        return {"id": i, "start": t, "end": t + dur, "serve_side": "near", "sure": True, "flights": 8,
                "heard": {"serve": serve, "end": end}}
    match_rallies = [rally(10 + k, 180.0 + 25 * k) for k in range(20)]
    # 몸풀기: 띄엄띄엄, 끝 호루라기 없음 → 경기 시작(3:00) 50초 넘게 앞이라 뺀다
    pre = [rally(1, 16.0, dur=48.0, end=False), rally(2, 103.0, end=False), rally(3, 111.0, end=False)]
    res = {"rallies": pre + match_rallies, "overrides": {}}
    assert match.drop_pre_match(res) == [1, 2, 3]
    assert res["overrides"]["1"] == "skip" and pre[0]["pre_match"]
    assert match.drop_pre_match(res) == []          # 두 번 해도 그대로
    # 앞 장면에 서브·끝 호루라기가 다 들렸으면 경기 첫 점일 수 있다(첫 점 뒤 작전 타임·놓친 랠리): 그대로 둔다
    pre = [rally(1, 120.0)]
    res = {"rallies": pre + match_rallies, "overrides": {}}
    assert match.drop_pre_match(res) == [] and res["overrides"] == {}
    # 경기 중에 찍기 시작한 영상: 처음부터 흐름이 이어지면 뺄 것이 없다
    res = {"rallies": [rally(k, 25.0 * k, end=False) for k in range(10)], "overrides": {}}
    assert match.drop_pre_match(res) == []
    # 경기 시작 앞에 충분히 쉬지 않았으면(경기 중 잠깐 끊긴 것) 그대로 둔다
    pre = [rally(1, 150.0, end=False)]
    res = {"rallies": pre + match_rallies, "overrides": {}}
    assert match.drop_pre_match(res) == []


def test_crowd_sides_splits_receive_and_block_formations():
    from volleycoach.match import crowd_sides

    rallies, crowd = [], []
    for k in range(12):
        far = k % 3 == 0                      # 상대 서브: 카메라 앞에 큰 사람(리시브 대형) 여럿
        big = 5 if far else 2
        rallies.append({"id": k, "start": 10.0 * k, "heard": {"serve": True}, "serve_side": "near", "sure": False})
        crowd.append([[0.3] * big + [0.1] * (14 - big)] * 3)
    assert crowd_sides(rallies, crowd)
    assert [r["serve_side"] for r in rallies] == ["far" if k % 3 == 0 else "near" for k in range(12)]
    assert all(r["sure"] for r in rallies)


def test_crowd_sides_leaves_sides_when_no_difference():
    from volleycoach.match import crowd_sides

    rallies = [{"id": k, "start": k, "heard": {"serve": True}, "serve_side": "far", "sure": True} for k in range(10)]
    assert not crowd_sides(rallies, [[[0.3, 0.3, 0.1, 0.1]] * 3 for _ in range(10)])
    assert all(r["serve_side"] == "far" for r in rallies)


def test_early_timeout_with_serve_whistles_is_not_warmup():
    from volleycoach import match as M

    def rallies(heard):
        out, t = [], 0.0
        for i in range(30):
            if i == 8:
                t += 120                        # 경기 초반 긴 휴식(작전 타임 등)
            out.append({"id": i, "start": t, "end": t + 8, "serve_side": "near", "heard": {"serve": heard, "end": False}})
            t += 20
        return out
    game = M.score_rallies(rallies(True), "near")           # 사람 수 모름 + 서브 호루라기가 들림 → 경기
    assert not any(s.get("warmup") for s in game)
    warm = M.score_rallies(rallies(False), "near")          # 호루라기 없는 앞부분은 예전처럼 몸풀기
    assert all(s.get("warmup") for s in warm[:8]) and not warm[8].get("warmup")


def test_align_points_skips_fakes_and_sets():
    """득점 순서를 알면: 서브 쪽이 맞는 랠리와 짝짓고, 짝 없는 랠리(작전 타임·공 이동)는 빼고, 세트 시작을 정한다."""
    seq1 = ["us", "us", "them", "us", "them", "them"] * 3 + ["us"] * 3   # 12:9 같은 순서(점수는 상관없음)
    seq2 = ["them", "us", "us", "them"] * 4
    sides = []                                      # 1세트 우리=near, 2세트 우리=far(코트 교대)
    for si, seq in enumerate((seq1, seq2)):
        ours = "near" if si == 0 else "far"
        other = "far" if ours == "near" else "near"
        sides += [ours] + [ours if p == "us" else other for p in seq[:-1]]
    rallies = _set_of(sides)
    fake = {"id": 99, "start": rallies[7]["start"] + 9, "end": rallies[7]["start"] + 11, "serve_side": "far",
            "flights": 2, "sure": True, "heard": {"serve": False}}
    rallies = rallies[:8] + [fake] + rallies[8:]
    res = {"settings": {"our_side": "near", "set_no": None}, "rallies": rallies, "overrides": {}}
    out = match.align_points(res, [seq1, seq2])
    assert out["overrides"]["99"] == "skip" and out["missing"] == 0 and out["skipped"] == 1
    assert out["set_starts"] == [len(seq1)]
    res["overrides"] = out["overrides"]
    res["settings"].update(set_starts=out["set_starts"], sets_total=2, points=[seq1, seq2])
    match.score_match(res)
    want = [[seq.count("us"), seq.count("them")] for seq in (seq1, seq2)]
    assert [s["final"] for s in res["sets"]] == want


def test_align_points_set_start_skips_glued_fragment_after_break():
    """세트 사이 쉰 뒤 바로 다음 장면에 붙은 조각(서브 전 공 튀기기)이 아니라 진짜 첫 랠리를 세트 첫 점으로 잡는다."""
    seq1 = ["us", "them", "us", "us", "them", "us"] * 2
    seq2 = ["them", "us", "us", "them", "us", "us"] * 2
    s1 = ["near"] + ["near" if p == "us" else "far" for p in seq1[:-1]]
    s2 = ["far"] + ["far" if p == "us" else "near" for p in seq2[:-1]]        # 2세트는 코트 교대로 우리=far
    r1 = _set_of(s1)
    t2 = r1[-1]["end"] + 150.0                                                 # 세트 사이 쉰 시간
    r2 = _set_of(s2, start=t2)
    for k, r in enumerate(r2):
        r["id"] = 100 + k
    for r in r1 + r2:
        r["heard"] = {"serve": True, "end": True}
    frag = {"id": 99, "start": t2 - 11.0, "end": t2 - 0.5, "serve_side": s2[0], "flights": 10, "sure": True,
            "heard": {"serve": True, "end": True}}
    res = {"settings": {"our_side": "near", "set_no": None}, "rallies": r1 + [frag] + r2, "overrides": {}}
    assert match.align_points(res, [seq1, seq2])["set_starts"] == [100]
    old = match.ALIGN_SET_GLUE
    try:
        match.ALIGN_SET_GLUE = 0.0                 # 붙은 조각을 따지지 않으면 조각을 세트 첫 점으로 잡는다
        assert match.align_points(res, [seq1, seq2])["set_starts"] == [99]
    finally:
        match.ALIGN_SET_GLUE = old


def test_drop_timeout_calls_after_end_whistle():
    """랠리 끝 호루라기 바로 뒤(9초 안)의 호루라기로 시작했고 끝 호루라기 없이 30초 넘게 쉬면 작전 타임 장면으로 뺀다."""
    rallies = _set_of(["near"] * 6)                        # 0, 20, 40, ... 초에 시작
    for r in rallies:
        r["heard"] = {"serve": True, "end": True}
    W = []
    for r in rallies:
        W += [{"t": r["start"] - 1.0, "kind": "serve"}, {"t": r["end"] + 0.5, "kind": "end"}]
    to = {"id": 50, "start": rallies[2]["end"] + 5.0, "end": rallies[2]["end"] + 11.0, "serve_side": "far",
          "flights": 6, "sure": True, "heard": {"serve": True, "end": False}}
    W.append({"t": to["start"] - 0.5, "kind": "serve"})     # 끝 호루라기 4초 뒤 = 작전 타임 신호
    later = rallies[3:]
    for r in later:                                          # 작전 타임 30초 넘게 쉼
        r["start"] += 45.0; r["end"] += 45.0
    W = [{**w, "t": w["t"] + 45.0} if w["t"] > to["end"] + 1 else w for w in W]
    res = {"rallies": rallies[:3] + [to] + later, "whistles": sorted(W, key=lambda w: w["t"]), "overrides": {}}
    assert match.drop_timeout_calls(res) == [50]
    assert res["overrides"]["50"] == "skip" and to["timeout_call"]
    assert match.drop_timeout_calls(res) == []               # 다시 해도 그대로
    res2 = json.loads(json.dumps(res)); res2["overrides"] = {}
    res2["whistles"].append({"t": res2["rallies"][3]["end"] + 1.0, "kind": "end"})
    assert match.drop_timeout_calls(res2) == []              # 끝나자마자 끝 호루라기가 울렸으면 진짜 랠리
    res3 = json.loads(json.dumps(res)); res3["overrides"] = {}
    for r in res3["rallies"][4:]:
        r["start"] -= 40.0; r["end"] -= 40.0                 # 쉬지 않고 바로 이어지면 서브 신호였다
    assert match.drop_timeout_calls(res3) == []


def test_align_points_fills_missed_points():
    """앱이 못 찾은 랠리가 있어도: 그 득점을 앞뒤 랠리에 붙여 넣어 뒤 점수가 밀리지 않는다."""
    seq = ["us", "them", "them", "us", "us", "us", "them", "us", "them", "them", "us", "us"] * 2
    sides = ["near"] + ["near" if p == "us" else "far" for p in seq[:-1]]
    rallies = _set_of(sides)
    gone = {5, 6, 17}                              # 이 랠리들은 앱이 못 찾았다(서브 쪽이 바뀌는 곳 포함)
    kept = [r for k, r in enumerate(rallies) if k not in gone]
    res = {"settings": {"our_side": "near", "set_no": None}, "rallies": kept, "overrides": {}}
    old_miss = match.ALIGN_MISS
    try:
        match.ALIGN_MISS = 0.5                     # 시험용: 랠리가 아주 적어서 못 찾은 득점으로 두기 쉽게
        out = match.align_points(res, [seq])
    finally:
        match.ALIGN_MISS = old_miss
    assert out["missing"] == len(gone)
    res["overrides"] = out["overrides"]
    res["settings"].update(set_starts=out["set_starts"], sets_total=1, points=[seq], missed=out["missed"])
    match.score_match(res)
    assert res["sets"][0]["final"] == [seq.count("us"), seq.count("them")]
    want, us, them = {}, 0, 0                      # 랠리마다 정답 점수
    for k, p in enumerate(seq):
        us, them = us + (p == "us"), them + (p == "them")
        want[k] = [us, them]
    got = {r["id"]: r["after"] for r in res["score"]}
    # 못 찾은 랠리 바로 앞은 어느 득점이 빠졌는지 영상만으로 가릴 수 없을 때가 있다. 그 뒤로는 점수가 밀리지 않는다
    assert all(got[k] == want[k] for k in range(max(gone) + 1, len(seq)))
    assert all(got[k] == want[k] for k in range(min(gone) - 1))


def test_score_rallies_missed_points_change_server():
    """못 찾은 득점 뒤 랠리의 서브 팀은 그 득점을 낸 팀."""
    rallies = _set_of(["near", "near", "far"])
    sc = match.score_rallies(rallies, "near", {"0": "us", "1": "them", "2": "them"},
                             missed={"before": {"1": ["us", "them"]}, "after": {"2": ["us"]}})
    assert [r["after"] for r in sc] == [[1, 0], [2, 2], [3, 3]]
    assert sc[1]["server"] == "them" and sc[1]["missed_before"] == ["us", "them"] and sc[2]["missed_after"] == ["us"]


def test_whistle_rallies_only_between_unseen_whistles():
    """서브 → 끝 호루라기 사이에 랠리가 없을 때만 후보(공을 못 본 랠리)."""
    rallies = [{"start": 10.0, "end": 18.0}]
    ws = [{"t": 8.0, "kind": "serve"}, {"t": 18.5, "kind": "end"},
          {"t": 40.0, "kind": "serve"}, {"t": 47.0, "kind": "end"},
          {"t": 60.0, "kind": "serve"}, {"t": 100.0, "kind": "end"}]       # 너무 길면(작전 타임) 아님
    out = match.whistle_rallies(rallies, ws)
    assert [(r["start"], r["end"]) for r in out] == [(43.0, 47.0)] and out[0]["whistle_only"]


def test_learn_sides_from_people_layout():
    """서브 쪽에 따라 선수 배치가 다르면: 득점 순서로 안 서브 쪽으로 배워, 공으로 잘못 본 서브 쪽도 바로잡는다."""
    rng = np.random.default_rng(0)
    A, labels = [], {}
    for k in range(40):
        near = k % 3 != 0
        big = [[0.6, 0.5, 0.1, 0.35]] if near else [[0.2, 0.6, 0.1, 0.3], [0.5, 0.6, 0.1, 0.3]]   # 배치가 다르다
        frames = [big + [[float(rng.uniform(0, 0.9)), 0.3, 0.05, 0.1]] for _ in range(3)]
        wrong = k % 5 == 0                         # 공으로 본 서브 쪽이 틀린 랠리
        A.append({"id": k, "serve_side": ("far" if near else "near") if wrong else ("near" if near else "far"),
                  "people": frames})
        if k % 4:                                  # 득점 순서로 서브 쪽을 아는 랠리(나머지는 모름)
            labels[k] = "near" if near else "far"
    p = match.learn_sides(A, labels, {k: 0.5 for k in range(40)})
    assert p is not None
    assert all((p[k] > 0.5) == (k % 3 != 0) for k in range(40))
    assert match.learn_sides([{k: v for k, v in a.items() if k != "people"} for a in A], labels, {}) is None


def test_points_endpoint(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    c = TestClient(server.create_app(data_dir=tmp_path / "d", archive_dir=tmp_path / "a"))
    up = c.post("/api/uploads", json={"filename": "s.mp4", "size": 0, "stream": True, "kind": "match",
                                      "match": {"our_side": "near"}}).json()["upload_id"]
    c.put(f"/api/uploads/{up}?offset=0", content=b"x" * 10)
    c.post(f"/api/uploads/{up}/complete", json={"size": 10})
    wait_done(c, up)
    r = c.post(f"/api/jobs/{up}/points", json={"points": [["us", "us"]]})
    assert r.status_code == 200
    b = r.json()
    assert set(b) >= {"overrides", "set_starts", "missing", "skipped"}
    assert c.post(f"/api/jobs/{up}/points", json={"points": [["us", "x"]]}).status_code == 400
    assert c.post(f"/api/jobs/{up}/points", json={"points": []}).status_code == 400
    r = c.post(f"/api/jobs/{up}/match", json={"settings": {"points": [["us", "us"]], "set_starts": b["set_starts"]},
                                              "overrides": b["overrides"]})
    assert r.status_code == 200
    assert wait_done(c, up)["match"]["settings"]["points"] == [["us", "us"]]
    bad = c.post(f"/api/jobs/{up}/match", json={"settings": {"missed": {"before": {"x": ["us"]}}}, "overrides": {}})
    assert bad.status_code == 400
    r = c.post(f"/api/jobs/{up}/match", json={"settings": {"points": [["us", "us"]], "missed": {"before": {"0": ["us"]}},
                                                           "second_serve": True}, "overrides": b["overrides"]})
    assert r.status_code == 200
    st = wait_done(c, up)["match"]["settings"]
    assert st["missed"] == {"before": {"0": ["us"]}, "after": {}} and st["second_serve"] is True


def test_set_segments_split_at_longest_pauses():
    rallies, t = [], 0.0
    for k in range(20):
        if k == 9:
            t += 150                              # 세트 사이 코트 교대
        elif k in (4, 15):
            t += 60                               # 작전 타임
        rallies.append({"start": t, "end": t + 8})
        t += 20
    assert match.set_segments(rallies, 2) == [list(range(9)), list(range(9, 20))]
    assert match.set_segments(rallies, None) == [list(range(20))]
    assert match.set_segments(rallies, 1) == [list(range(20))]


def _layout_match(n=16, wrong=(3, 7)):
    """먼 쪽 서브(k%3==0)면 카메라 앞에 큰 사람들이 리시브 대형, 가까운 쪽 서브면 오른쪽에 모여 블로킹 준비."""
    rallies = []
    for k in range(n):
        far = k % 3 == 0
        if far:
            people = [[0.1, 0.6, 0.05, 0.3], [0.25, 0.62, 0.05, 0.28], [0.4, 0.6, 0.05, 0.3], [0.5, 0.3, 0.02, 0.1]]
        else:
            people = [[0.7, 0.45, 0.04, 0.16], [0.75, 0.46, 0.04, 0.16], [0.8, 0.45, 0.04, 0.17], [0.5, 0.3, 0.02, 0.1]]
        side = "far" if far else "near"
        if k in wrong:                            # 앱이 공으로 잘못 본 서브 쪽
            side = "near" if far else "far"
        rallies.append({"id": k, "start": 20.0 * k, "end": 20.0 * k + 8, "serve_side": side, "sure": False,
                        "heard": {"serve": True}, "people": [people] * 3})
    return {"settings": {"our_side": "near", "sets_total": None}, "rallies": rallies, "overrides": {}}


def test_layout_groups_and_answer_fix_sides():
    res = _layout_match()
    groups = match.layout_groups(res)
    assert len(groups) == 1
    g = groups[0]
    truth = {k: "far" if k % 3 == 0 else "near" for k in range(16)}
    ask_side = truth[g["ask"]]
    assert all(truth[i] == ask_side for i in g["a"]) and all(truth[i] != ask_side for i in g["b"])
    res["layout"] = groups
    assert match.with_layout(res) is res          # 답하기 전에는 그대로
    res["settings"]["layout_answers"] = {str(g["ask"]): ask_side}
    out = match.with_layout(res)
    assert [r["serve_side"] for r in out["rallies"]] == [truth[k] for k in range(16)]
    assert res["rallies"][3]["serve_side"] == "near"          # 원래 결과는 그대로 둔다
    match.score_match({**res, "target": 21})
    assert out["rallies"][3]["by_layout"] and out["rallies"][3]["sure"]


def test_layout_groups_skip_videos_with_court_corners_and_unclear_sets():
    res = _layout_match()
    res["settings"]["court"] = [[0, 0], [1, 0], [1, 1], [0, 1]]
    assert match.layout_groups(res) == []         # 코트 모서리가 있으면 대형으로 이미 정한다
    res = _layout_match()
    rng = np.random.default_rng(1)
    for r in res["rallies"]:                      # 배치가 고르게 퍼져 두 무리로 안 갈리면 묻지 않는다
        r["people"] = [[[float(np.clip(rng.normal(0.5, 0.15), 0, 0.95)), 0.3, 0.02, float(rng.uniform(0.08, 0.2))]
                        for _ in range(4)]] * 3
    assert match.layout_groups(res) == []


def test_layout_answers_setting(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    c = TestClient(server.create_app(data_dir=tmp_path / "d", archive_dir=tmp_path / "a"))
    up = c.post("/api/uploads", json={"filename": "s.mp4", "size": 0, "stream": True, "kind": "match",
                                      "match": {"our_side": "near"}}).json()["upload_id"]
    c.put(f"/api/uploads/{up}?offset=0", content=b"x" * 10)
    c.post(f"/api/uploads/{up}/complete", json={"size": 10})
    wait_done(c, up)
    for bad in ({"x": "near"}, {"1": "left"}, ["near"]):
        r = c.post(f"/api/jobs/{up}/match", json={"settings": {"layout_answers": bad}, "overrides": {}})
        assert r.status_code == 400
    r = c.post(f"/api/jobs/{up}/match", json={"settings": {"layout_answers": {"3": "far"}}, "overrides": {}})
    assert r.status_code == 200
    assert wait_done(c, up)["match"]["settings"]["layout_answers"] == {"3": "far"}


def _guess_match(fake_split: bool):
    """두 세트(21:0, 21:0) 영상. fake_split이면 1세트 끝 무렵에도 긴 쉼이 있다(쉬는 시간 규칙이 헷갈리는 경우)."""
    rallies, t, k = [], 0.0, 0
    for s in range(2):
        for j in range(21):
            rallies.append({"id": k, "start": t, "end": t + 8, "serve_side": "near" if s == 0 else "far", "sure": True})
            k += 1
            t += 20 if not (fake_split and s == 0 and j == 16) else 130
        t += 150                                   # 세트 사이
    return {"settings": {"our_side": "near", "set_no": None, "sets_total": None}, "rallies": rallies, "overrides": {}}


def test_guess_sets_only_when_much_better():
    res = _guess_match(False)
    assert match.guess_sets(res) is None           # 쉬는 시간 규칙으로 이미 두 세트가 맞게 나뉜다
    res["settings"]["sets_total"] = 2
    assert match.guess_sets(res) is None           # 사용자가 알려 준 세트 수는 그대로
    res = _guess_match(True)
    # 1세트 17:0에서 길게 쉼(작전 타임): 쉬는 시간 규칙은 세트 끝 가까운 점수라 여기서 세트를 자른다
    base = match.score_match({**res, "settings": dict(res["settings"])})
    assert [x["final"] for x in base["sets"]] != [[21, 0], [21, 0]]
    assert match.guess_sets(res) == 2
    res["settings"]["sets_total"] = 2
    assert [x["final"] for x in match.score_match(res)["sets"]] == [[21, 0], [21, 0]]


def test_receive_record_saves_without_rerender(tmp_path, monkeypatch):
    """명단·리시브 기록만 바꾸면 점수와 모음 영상은 그대로 두고 저장만 한다."""
    calls = []
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", lambda *a, **k: calls.append(1) or fake_rerender(*a, **k))
    c = TestClient(server.create_app(data_dir=tmp_path / "d", archive_dir=tmp_path / "a"))
    up = c.post("/api/uploads", json={"filename": "s.mp4", "size": 0, "stream": True, "kind": "match",
                                      "match": {"our_side": "near"}}).json()["upload_id"]
    c.put(f"/api/uploads/{up}?offset=0", content=b"x" * 10)
    c.post(f"/api/uploads/{up}/complete", json={"size": 10})
    first = wait_done(c, up)["match"]
    n0 = len(calls)
    for bad in ({"roster": [{"no": 120}]}, {"roster": [{"no": "7"}]}, {"receives": {"x": 7}},
                {"receives": {"1": 100}}, {"receives": [7]}):
        assert c.post(f"/api/jobs/{up}/match", json={"settings": bad, "overrides": {}}).status_code == 400
    body = {"settings": {**first["settings"], "roster": [{"no": 7, "name": "김효경"}, {"no": 7, "name": "중복"}, {"no": 2}],
                         "receives": {"1": 7, "2": -1}}, "overrides": first.get("overrides") or {}}
    r = c.post(f"/api/jobs/{up}/match", json=body)
    assert r.status_code == 200 and r.json().get("notes_only") and not r.json()["rerender"]
    got = wait_done(c, up)["match"]
    assert len(calls) == n0                        # 모음 영상은 다시 만들지 않았다
    assert got["settings"]["roster"] == [{"no": 7, "name": "김효경"}, {"no": 2, "name": ""}]
    assert got["settings"]["receives"] == {"1": 7, "2": -1}
    assert got["score"] == first["score"]
    # 점수를 바꾸면 예전처럼 다시 만든다
    r = c.post(f"/api/jobs/{up}/match", json={**body, "overrides": {"1": "us"}})
    assert r.json()["rerender"]
    wait_done(c, up)
    assert len(calls) == n0 + 1


def test_frame_at_and_endpoint(tmp_path, monkeypatch):
    import shutil
    import subprocess

    import pytest
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg 없음")
    src = tmp_path / "src.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30:duration=4",
                    "-c:v", "libx264", str(src)], check=True)
    out = tmp_path / "f.jpg"
    assert match.frame_at(src, 2.0, out)
    import cv2
    assert cv2.imread(str(out)).shape[1] == 720            # 긴 변 720
    assert not match.frame_at(src, 99.0, tmp_path / "no.jpg")
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    c = TestClient(server.create_app(data_dir=tmp_path / "d", archive_dir=tmp_path / "a"))
    data = src.read_bytes()
    up = c.post("/api/uploads", json={"filename": "s.mp4", "size": 0, "stream": True, "kind": "match",
                                      "match": {"our_side": "near"}}).json()["upload_id"]
    c.put(f"/api/uploads/{up}?offset=0", content=data)
    c.post(f"/api/uploads/{up}/complete", json={"size": len(data)})
    wait_done(c, up)
    r = c.get(f"/api/jobs/{up}/frame?t=1.5")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content[:2] == b"\xff\xd8"
    assert c.get(f"/api/jobs/{up}/frame?t=-1").status_code == 400
    assert c.get(f"/api/jobs/{up}/frame?t=50").status_code == 404
    # 리시브 장면 반복 보기용 작은 영상: 원본 구간을 잘라 주고, 같은 구간은 다시 쓴다
    r = c.get(f"/api/jobs/{up}/clip?src=source.mp4&a=0.5&b=2.5")
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4" and b"ftyp" in r.content[:32]
    import cv2 as _cv2
    clips = list((tmp_path / "d" / "clipcache").glob("*.mp4"))
    assert len(clips) == 1
    cap = _cv2.VideoCapture(str(clips[0]))
    n, h = cap.get(_cv2.CAP_PROP_FRAME_COUNT), cap.get(_cv2.CAP_PROP_FRAME_HEIGHT)
    cap.release()
    assert 55 <= n <= 65 and h == 720                       # 2초 x 30fps, 높이 720
    assert c.get(f"/api/jobs/{up}/clip?src=source.mp4&a=0.5&b=2.5").status_code == 200
    assert len(list((tmp_path / "d" / "clipcache").glob("*.mp4"))) == 1
    assert c.get(f"/api/jobs/{up}/clip?src=source.mp4&a=3&b=1").status_code == 400
    assert c.get(f"/api/jobs/{up}/clip?src=source.mp4&a=0&b=60").status_code == 400
    assert c.get(f"/api/jobs/{up}/clip?src=../x.mp4&a=0&b=1").status_code == 404


def _js_funcs(*names):
    """app.js에서 이름난 최상위 함수 소스만 꺼낸다(node로 따로 시험)."""
    import re
    src = (Path(server.__file__).parent / "web" / "app.js").read_text("utf-8")
    out = []
    for n in names:
        i = re.search(rf"^function {n}\(", src, re.M).start()
        depth, j = 0, src.index("{", i)
        while True:
            depth += {"{": 1, "}": -1}.get(src[j], 0)
            j += 1
            if depth == 0:
                break
        out.append(src[i:j])
    return "\n".join(out)


def test_receive_helpers_js():
    import shutil
    import subprocess

    import pytest
    if not shutil.which("node"):
        pytest.skip("node 없음")
    code = _js_funcs("receiveContact", "suggestReceiver", "receiveStats", "parseRoster") + r"""
const eq = (a, b, m) => { if (JSON.stringify(a) !== JSON.stringify(b)) { console.error(m, JSON.stringify(a), JSON.stringify(b)); process.exit(1); } };
eq(parseRoster("7 김효경, 2번 박준홍，#85 이병호, 7 중복, 이름만"), [{no:7,name:"김효경"},{no:2,name:"박준홍"},{no:85,name:"이병호"}], "roster");
const fl = [[10.0, 10.9, .5, .2, 30], [11.0, 11.6, .3, .7, 40], [20, 21, .1, .1, 9]];
eq(receiveContact({start: 9.5, end: 15}, fl), {t: 11.0, pos: [.3, .7]}, "contact");
eq(receiveContact({start: 9.5, end: 10.95}, fl.slice(0, 1)), {t: 10.9, pos: null}, "serve only");
eq(receiveContact({start: 30, end: 35}, fl), {t: 31.5, pos: null}, "no flight");
const known = [{s:{our:"near",winner:"us"}, c:{pos:[.3,.7]}, no:7}, {s:{our:"far",winner:"them"}, c:{pos:[.31,.7]}, no:9},
  {s:{our:"near",winner:"them"}, c:{pos:[.8,.7]}, no:2}, {s:{our:"near",winner:"them"}, c:{pos:null}, no:-1}];
eq(suggestReceiver({pos:[.32,.69]}, "near", known), 7, "near spot");
eq(suggestReceiver({pos:[.32,.69]}, "far", known), 9, "other side uses its own answers");
eq(suggestReceiver({pos:[.55,.2]}, "near", known), null, "too far");
eq(receiveStats(known), [{no:2,n:1,won:0},{no:7,n:1,won:1},{no:9,n:1,won:0},{no:-1,n:1,won:0}], "stats");
console.log("ok");
"""
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stderr


def test_receive_targets_and_picks_endpoint(tmp_path, monkeypatch):
    """앱의 픽: 상대 서브 랠리만 골라 짐작하고, 이미 분석한 경기에도 나중에 붙일 수 있다."""
    seen = []
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    monkeypatch.setattr(server, "pick_receivers", lambda video, rallies: seen.append(rallies) or
                        {"picks": {str(r["id"]): {"t": r["start"] + 1, "pos": None, "pick": 7, "how": "test"} for r in rallies},
                         "spots": {}})
    c = TestClient(server.create_app(data_dir=tmp_path / "d", archive_dir=tmp_path / "a"))
    up = c.post("/api/uploads", json={"filename": "s.mp4", "size": 0, "stream": True, "kind": "match",
                                      "match": {"our_side": "near"}}).json()["upload_id"]
    c.put(f"/api/uploads/{up}?offset=0", content=b"x" * 10)
    c.post(f"/api/uploads/{up}/complete", json={"size": 10})
    got = wait_done(c, up)["match"]
    them = [x["id"] for x in got["score"] if x["server"] == "them" and not x.get("after_end")]
    assert [r["id"] for r in seen[0]] == them and all(r["our"] in ("near", "far") for r in seen[0])
    assert set(got["receive_picks"]["picks"]) == {str(i) for i in them}
    # 나중에 다시 만들기(원본이 남아 있을 때)
    r = c.post(f"/api/jobs/{up}/receive-picks")
    assert r.status_code == 200 and r.json()["pending"]
    for _ in range(100):
        m = c.get(f"/api/jobs/{up}").json()["match"]
        if not m.get("receive_picks_pending"):
            break
        time.sleep(0.05)
    assert len(seen) == 2 and m["receive_picks"]["picks"]


def test_pick_receivers_skips_unreadable_video(tmp_path):
    from volleycoach import receivepick
    bad = tmp_path / "x.mp4"
    bad.write_bytes(b"x" * 10)
    assert receivepick.pick_receivers(bad, [{"id": 1, "start": 1, "end": 5, "our": "near"}]) == {"picks": {}, "spots": {}}
    assert receivepick.pick_receivers(bad, []) == {"picks": {}, "spots": {}}


def test_receive_answers_saved_as_label_with_app_picks(tmp_path, monkeypatch):
    """리시브만 고쳐 저장해도 코치 답과 앱의 픽을 정답 데이터로 남긴다(앱의 픽을 고치는 데 쓴다)."""
    monkeypatch.setattr(server, "analyze_match", fake_analyze_match)
    monkeypatch.setattr(server, "match_rerender", fake_rerender)
    monkeypatch.setattr(server, "pick_receivers", lambda video, rallies: {
        "picks": {str(r["id"]): {"t": r["start"] + 1, "pos": None, "pick": 7, "how": "kink+spot", "sure": True} for r in rallies},
        "spots": {}})
    saved = {}
    app = server.create_app(data_dir=tmp_path / "d", archive_dir=tmp_path / "a")
    monkeypatch.setattr(app.state.labels, "save", lambda k, v: saved.__setitem__(k, v))
    c = TestClient(app)
    up = c.post("/api/uploads", json={"filename": "s.mp4", "size": 0, "stream": True, "kind": "match",
                                      "match": {"our_side": "near"}}).json()["upload_id"]
    c.put(f"/api/uploads/{up}?offset=0", content=b"x" * 10)
    c.post(f"/api/uploads/{up}/complete", json={"size": 10})
    m = wait_done(c, up)["match"]
    rid = next(iter(m["receive_picks"]["picks"]))
    r = c.post(f"/api/jobs/{up}/match", json={"settings": {**m["settings"], "receives": {rid: 7}}, "overrides": {}})
    assert r.status_code == 200
    lab = saved[f"match-{up}"]
    assert lab["settings"]["receives"] == {rid: 7} and lab["receive_picks"]["picks"][rid]["sure"]
