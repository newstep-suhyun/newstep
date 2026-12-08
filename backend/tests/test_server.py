"""웹 서버 테스트: 실제 자세 인식 대신 가짜 분석으로 업로드→진행→결과 흐름을 확인."""

import json
import time
from dataclasses import replace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from volleycoach import server
from volleycoach.annotate import save_keyframes
from volleycoach.report import build_report, moment_frames, save_pose
from volleycoach.spike import analyze_spike

from .synthetic import make_spike


def fake_find(video, out, on_progress=None, target=None):
    out.mkdir(parents=True, exist_ok=True)
    data = video.read_bytes()
    if b"broken" in data:
        raise ValueError("영상에서 프레임을 읽지 못했습니다.")
    n = 3 if b"crowd" in data else 1
    for i in range(1, n + 1):
        (out / f"cand_{i}.jpg").write_bytes(b"jpg")
    (out / "scene_1.jpg").write_bytes(b"jpg")
    guess = {"skill": "serve", "name": "서브", "fits": ["serve"], "reason": "서브 동작"} if b"serve" in data else None
    return {"candidates": [{"n": i, "image": f"cand_{i}.jpg", "time_sec": 1.0, "recommended": i == 1, "jump": 0.5}
                           for i in range(1, n + 1)],
            "scenes": [{"image": "scene_1.jpg", "frame": 12, "time_sec": 0.4}], "guess": guess}


def fake_analyze(video, out, choice=0, chosen_by_user=False, on_progress=None, point=None, precise=False,
                 skill="spike", moments=None, focus=None):
    if point and point[1] == 0.99 or (precise and point and point[1] == 0.77):   # 선수를 놓친 경우 흉내
        raise ValueError("선수를 충분히 따라가지 못했습니다.")
    seq = make_spike(good=False)
    fixed = moment_frames(moments, seq)
    seq = replace(seq, moments=fixed)
    a = analyze_spike(seq)
    frames = [np.full((seq.height, seq.width, 3), 90, np.uint8) for _ in range(len(seq))]
    report = build_report(a, seq, save_keyframes(frames, seq, a, out))
    report["choice"] = choice
    report["point"] = point
    report["precise"] = precise
    report["skill"] = skill
    report["corrected"] = sorted(fixed)
    report["pick"] = {"t": 1.0, "x": 0.5, "y": 0.5}
    report["focus"] = focus
    save_pose(out, seq)
    (out / "detections.pkl").write_bytes(b"x")
    (out / "motion.mp4").write_bytes(bytes(range(256)) * 4)
    report["motion"] = {"file": "motion.mp4", "fps": 30.0, "frames": 80, "duration": 2.67}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False), "utf-8")
    on_progress and on_progress("완료", 1.0)
    return report


def use_fakes(monkeypatch):
    monkeypatch.setattr(server, "find_players", fake_find)
    monkeypatch.setattr(server, "analyze_player", fake_analyze)


@pytest.fixture
def client(tmp_path, monkeypatch):
    use_fakes(monkeypatch)
    return TestClient(server.create_app(data_dir=tmp_path))


def wait(client, job_id, pick=True):
    for _ in range(100):
        body = client.get(f"/api/jobs/{job_id}").json()
        if pick and body["state"] == "choose":           # 선수 선택 화면: 추천(0번) 선수 선택
            assert body["candidates"] and body["scenes"]
            client.post(f"/api/jobs/{job_id}/choose", json={"candidate": 0})
            continue
        if body["state"] in ("done", "error"):
            return body
        time.sleep(0.05)
    raise AssertionError("timeout")


def test_upload_analyze_and_fetch_result(client, tmp_path):
    r = client.post("/api/analyze", files={"video": ("spike.mp4", b"fake video", "video/mp4")})
    assert r.status_code == 200
    job = r.json()["job_id"]
    body = wait(client, job)
    assert body["state"] == "done"
    assert body["coach"]["source"] == "template" and body["coach"]["improvements"]
    name = body["report"]["images"]["contact"]
    img = client.get(f"/api/jobs/{job}/images/{name}")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    assert body["can_reanalyze"]                                       # 다시 분석용으로 잠시 보관
    server.REANALYZE_TTL, ttl = -1, server.REANALYZE_TTL
    try:
        client.app.state.jobs.cleanup()
    finally:
        server.REANALYZE_TTL = ttl
    assert not list((tmp_path / "jobs" / job).glob("input.*"))      # 보관 시간이 지나면 원본 영상 삭제
    assert client.get(f"/api/jobs/{job}").json()["can_reanalyze"] is False
    assert client.post(f"/api/jobs/{job}/reanalyze").status_code == 410


def test_bad_video_reports_error(client):
    job = client.post("/api/analyze", files={"video": ("x.mp4", b"broken", "video/mp4")}).json()["job_id"]
    body = wait(client, job)
    assert body["state"] == "error" and "프레임" in body["error"]


def test_rejects_non_video_and_bad_paths(client):
    r = client.post("/api/analyze", files={"video": ("a.txt", b"hello", "text/plain")})
    assert r.status_code == 400 and "영상" in r.json()["error"]
    assert client.get("/api/jobs/../../etc").status_code == 404
    assert client.get("/api/jobs/" + "0" * 32).status_code == 404
    assert client.get("/api/jobs/" + "0" * 32 + "/images/..%2Freport.json").status_code == 404


def test_serves_web_app(client):
    r = client.get("/")
    assert r.status_code == 200 and "배구 코치" in r.text
    assert client.get("/manifest.webmanifest").status_code == 200


def chunked_upload(client, data: bytes, chunk: int = 4):
    r = client.post("/api/uploads", json={"filename": "spike.mov", "size": len(data)})
    assert r.status_code == 200, r.text
    uid = r.json()["upload_id"]
    off = 0
    while off < len(data):
        r = client.put(f"/api/uploads/{uid}?offset={off}", content=data[off:off + chunk])
        assert r.status_code == 200, r.text
        off = r.json()["received"]
    return uid, client.post(f"/api/uploads/{uid}/complete")


def test_chunked_upload_with_resume(client):
    data = b"fake video bytes 123"
    r = client.post("/api/uploads", json={"filename": "a.mp4", "size": len(data)})
    uid = r.json()["upload_id"]
    assert client.put(f"/api/uploads/{uid}?offset=0", content=data[:8]).json()["received"] == 8
    # 같은 조각을 다시 보내면(재시도) 현재 위치를 알려 준다
    r = client.put(f"/api/uploads/{uid}?offset=0", content=data[:8])
    assert r.status_code == 409 and r.json()["received"] == 8
    # 다 올리기 전에 완료하면 거절
    assert client.post(f"/api/uploads/{uid}/complete").status_code == 400
    client.put(f"/api/uploads/{uid}?offset=8", content=data[8:])
    job = client.post(f"/api/uploads/{uid}/complete").json()["job_id"]
    assert wait(client, job)["state"] == "done"


def test_chunked_upload_limits(client):
    assert client.post("/api/uploads", json={"filename": "a.exe", "size": 10}).status_code == 400
    assert client.post("/api/uploads", json={"filename": "a.mp4", "size": 10**12}).status_code == 413
    uid = client.post("/api/uploads", json={"filename": "a.mp4", "size": 4}).json()["upload_id"]
    assert client.put(f"/api/uploads/{uid}?offset=0", content=b"12345").status_code == 400
    assert client.get(f"/api/jobs/{uid}").status_code == 404     # 업로드 중인 건 결과 아님


def test_access_code(tmp_path, monkeypatch):
    use_fakes(monkeypatch)
    c = TestClient(server.create_app(data_dir=tmp_path, access_code="spike2026"))
    assert c.get("/api/session").json() == {"needs_code": True, "ok": False, "max_upload_mb": 200, "match_max_mb": 1500, "direct_max_mb": 0, "archive": False}
    assert c.post("/api/uploads", json={"filename": "a.mp4", "size": 4}).status_code == 401
    assert c.post("/api/analyze", files={"video": ("a.mp4", b"x", "video/mp4")}).status_code == 401
    assert c.post("/api/login", json={"code": "wrong"}).status_code == 401
    assert c.post("/api/login", json={"code": "spike2026"}).status_code == 200
    assert c.get("/api/session").json()["ok"] is True
    uid, r = chunked_upload(c, b"fake video")
    assert r.status_code == 200 and wait(c, r.json()["job_id"])["state"] == "done"
    # 다른 기기(쿠키 없음)는 결과·이미지 접근 불가
    other = TestClient(c.app)
    assert other.get(f"/api/jobs/{uid}").status_code == 401
    assert other.get(f"/api/jobs/{uid}/images/contact.jpg").status_code == 401
    assert other.get("/").status_code == 200      # 화면 자체는 열림 (코드 입력 화면)


def test_login_rate_limit(tmp_path):
    c = TestClient(server.create_app(data_dir=tmp_path, access_code="abc"))
    codes = [c.post("/api/login", json={"code": "x"}).status_code for _ in range(12)]
    assert codes[-1] == 429


def test_archive_keeps_results_after_restart(tmp_path, monkeypatch):
    use_fakes(monkeypatch)
    archive = tmp_path / "archive"
    c = TestClient(server.create_app(data_dir=tmp_path / "a", archive_dir=archive))
    job = c.post("/api/analyze", files={"video": ("s.mp4", b"fake", "video/mp4")}).json()["job_id"]
    first = wait(c, job)
    assert (archive / job / "report.json").exists() and (archive / job / "coach.json").exists()

    # 서버가 꺼지면서 임시 폴더가 사라진 상황: 새 서버(빈 작업 폴더)에서도 결과가 보여야 함
    c2 = TestClient(server.create_app(data_dir=tmp_path / "b", archive_dir=archive))
    body = c2.get(f"/api/jobs/{job}").json()
    assert body["state"] == "done" and body["coach"] == first["coach"]
    name = body["report"]["images"]["contact"]
    assert c2.get(f"/api/jobs/{job}/images/{name}").status_code == 200
    assert c2.get("/api/session").json()["archive"] is True


def test_choose_player_when_several_people(client, tmp_path):
    job = client.post("/api/analyze", files={"video": ("s.mp4", b"crowd", "video/mp4")}).json()["job_id"]
    for _ in range(100):
        body = client.get(f"/api/jobs/{job}").json()
        if body["state"] == "choose":
            break
        time.sleep(0.05)
    assert body["state"] == "choose" and len(body["candidates"]) == 3
    assert body["candidates"][0]["recommended"]
    assert client.get(f"/api/jobs/{job}/images/cand_2.jpg").status_code == 200
    assert list((tmp_path / "jobs" / job).glob("input.*"))           # 고를 때까지 영상 보관

    assert client.post(f"/api/jobs/{job}/choose", json={"candidate": 7}).status_code == 400
    assert client.post(f"/api/jobs/{job}/choose", json={"candidate": 2}).status_code == 200
    done = wait(client, job)
    assert done["state"] == "done" and done["report"]["choice"] == 2
    assert client.post(f"/api/jobs/{job}/choose", json={"candidate": 0}).status_code == 409


def test_pick_player_by_tapping_scene(client):
    job = client.post("/api/analyze", files={"video": ("s.mp4", b"crowd", "video/mp4")}).json()["job_id"]
    for _ in range(100):
        body = client.get(f"/api/jobs/{job}").json()
        if body["state"] == "choose":
            break
        time.sleep(0.05)
    assert body["scenes"][0]["frame"] == 12
    assert client.post(f"/api/jobs/{job}/choose", json={"frame": 99, "x": 0.5, "y": 0.5}).status_code == 400
    assert client.post(f"/api/jobs/{job}/choose", json={"frame": 12, "x": 1.5, "y": 0.5}).status_code == 400
    assert client.post(f"/api/jobs/{job}/choose", json={"frame": 12, "x": 0.25, "y": 0.6}).status_code == 200
    done = wait(client, job)
    assert done["state"] == "done" and done["report"]["point"] == [12, 0.25, 0.6]


def test_reanalyze_with_precise_model(client):
    job = client.post("/api/analyze", files={"video": ("s.mp4", b"crowd", "video/mp4")}).json()["job_id"]
    for _ in range(100):
        if client.get(f"/api/jobs/{job}").json()["state"] == "choose":
            break
        time.sleep(0.05)
    assert client.post(f"/api/jobs/{job}/choose", json={"frame": 12, "x": 0.3, "y": 0.5}).status_code == 200
    first = wait(client, job)
    assert first["report"]["precise"] is False and first["can_reanalyze"]
    assert client.post(f"/api/jobs/{job}/reanalyze").status_code == 200
    again = wait(client, job)
    assert again["report"]["precise"] is True and again["report"]["point"] == [12, 0.3, 0.5]   # 같은 선수


def test_choose_with_precise_option(client):
    job = client.post("/api/analyze", files={"video": ("s.mp4", b"crowd", "video/mp4")}).json()["job_id"]
    for _ in range(100):
        if client.get(f"/api/jobs/{job}").json()["state"] == "choose":
            break
        time.sleep(0.05)
    client.post(f"/api/jobs/{job}/choose", json={"candidate": 1, "precise": True})
    done = wait(client, job)
    assert done["report"]["precise"] is True and done["report"]["choice"] == 1


def test_motion_video_with_range(client):
    job = client.post("/api/analyze", files={"video": ("s.mp4", b"fake", "video/mp4")}).json()["job_id"]
    body = wait(client, job)
    assert body["report"]["motion"]["file"] == "motion.mp4"
    full = client.get(f"/api/jobs/{job}/media/motion.mp4")
    assert full.status_code == 200 and full.headers["content-type"] == "video/mp4" and len(full.content) == 1024
    part = client.get(f"/api/jobs/{job}/media/motion.mp4", headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == (bytes(range(256)) * 4)[100:200]   # 원하는 장면으로 이동
    assert client.get(f"/api/jobs/{job}/media/..%2Freport.json").status_code == 404


def _to_choose(client):
    job = client.post("/api/analyze", files={"video": ("s.mp4", b"crowd", "video/mp4")}).json()["job_id"]
    for _ in range(100):
        if client.get(f"/api/jobs/{job}").json()["state"] == "choose":
            return job
        time.sleep(0.05)
    raise AssertionError("choose 상태가 안 됨")


def _settle(client, job):
    for _ in range(200):
        st = client.get(f"/api/jobs/{job}").json()
        if st["state"] not in ("queued", "running"):
            return st
        time.sleep(0.05)
    raise AssertionError("끝나지 않음")


def test_lost_player_returns_to_choose(client):
    job = _to_choose(client)
    client.post(f"/api/jobs/{job}/choose", json={"frame": 12, "x": 0.99, "y": 0.5})
    st = _settle(client, job)
    assert st["state"] == "choose" and "따라가지" in st["error"] and st["scenes"]      # 막다른 오류 대신 다시 고르기
    client.post(f"/api/jobs/{job}/choose", json={"frame": 12, "x": 0.3, "y": 0.5})
    done = wait(client, job)
    assert done["state"] == "done" and not done.get("error")


def test_failed_precise_reanalysis_keeps_result(client):
    job = _to_choose(client)
    client.post(f"/api/jobs/{job}/choose", json={"frame": 12, "x": 0.77, "y": 0.5})
    first = wait(client, job)
    assert first["report"]["precise"] is False
    client.post(f"/api/jobs/{job}/reanalyze")
    st = _settle(client, job)
    assert st["state"] == "done" and "따라가지" in st["error"] and st["report"]["precise"] is False


def test_skill_is_chosen_at_upload(client):
    r = client.post("/api/uploads", json={"filename": "s.mp4", "size": 5, "skill": "serve"})
    up = r.json()["upload_id"]
    client.put(f"/api/uploads/{up}?offset=0", content=b"crowd")
    job = client.post(f"/api/uploads/{up}/complete").json()["job_id"]
    done = wait(client, job)
    assert done["skill"] == "serve" and done["report"]["skill"] == "serve"


def test_unknown_skill_rejected(client):
    r = client.post("/api/uploads", json={"filename": "s.mp4", "size": 5, "skill": "dance"})
    assert r.status_code == 400


def test_coach_knowledge_and_feedback_shape_results(tmp_path, monkeypatch):
    use_fakes(monkeypatch)
    archive = tmp_path / "archive"
    c = TestClient(server.create_app(data_dir=tmp_path / "a", archive_dir=archive, access_code="abc",
                                     admin_code="coach1"))
    c.post("/api/login", json={"code": "abc"})
    job = c.post("/api/analyze", files={"video": ("s.mp4", b"v", "video/mp4")}).json()["job_id"]
    body = wait(c, job)
    imp = body["coach"]["improvements"][0]
    assert imp["cause"] and imp["plan"] and {v["kind"] for v in imp["videos"]} == {"search", "shorts"}
    key = imp["key"]

    # 코치 화면: 코드 없이는 못 들어감
    assert c.get("/api/coach/knowledge").status_code == 401
    h = {"x-coach-code": "coach1"}
    kn = c.get("/api/coach/knowledge", headers=h).json()
    assert any(i["key"] == key for cat in kn["catalog"] for i in cat["items"]) and kn["persistent"]
    assert c.post("/api/coach/knowledge", headers=h,
                  json={"key": key, "video_url": "https://evil.example.com/x"}).status_code == 400
    e = c.post("/api/coach/knowledge", headers=h, json={
        "key": key, "note": "착지 때 시선은 앞으로", "video_title": "착지 쇼츠",
        "video_url": "https://youtube.com/shorts/abc123"}).json()
    imp = c.get(f"/api/jobs/{job}").json()["coach"]["improvements"][0]
    assert "착지 때 시선은 앞으로" in imp["coach_notes"]
    assert imp["videos"][0] == {"title": "착지 쇼츠", "url": "https://youtube.com/shorts/abc123", "kind": "coach"}

    # 사용자 평가 → 집계, 내 평가 표시, '맞지 않음'이 쌓이면 참고 안내
    assert c.post(f"/api/jobs/{job}/feedback", json={"key": key, "vote": "meh"}).status_code == 400
    for _ in range(2):      # 같은 카드 재평가는 덮어쓰기
        assert c.post(f"/api/jobs/{job}/feedback", json={"key": key, "vote": "down", "reason": "wrong",
                                                         "note": "착지는 괜찮았어요"}).json()["ok"]
    kn = c.get("/api/coach/knowledge", headers=h).json()
    assert kn["stats"][key]["down"] == 1 and kn["recent"][0]["note"] == "착지는 괜찮았어요"
    assert c.get(f"/api/jobs/{job}").json()["coach"]["improvements"][0]["my_vote"] == "down"
    kv = c.app.state.knowledge
    for j in ("1" * 32, "2" * 32):
        kv.vote(j, key, "down", "wrong")
    kv._stats = None
    assert any("맞지 않다" in n for n in c.get(f"/api/jobs/{job}").json()["coach"]["improvements"][0]["coach_notes"])
    assert (archive / "_knowledge" / "knowledge.json").exists()      # 보관 폴더에 영구 저장

    assert c.delete(f"/api/coach/knowledge/{key}/{e['id']}", headers=h).json()["ok"]
    assert not c.get(f"/api/jobs/{job}").json()["coach"]["improvements"][0]["videos"][0]["kind"] == "coach"


def test_skill_guess_shown_and_skill_changed_when_choosing(client):
    job = client.post("/api/analyze?skill=spike", files={"video": ("s.mp4", b"serve video", "video/mp4")}).json()["job_id"]
    for _ in range(100):
        body = client.get(f"/api/jobs/{job}").json()
        if body["state"] == "choose":
            break
        time.sleep(0.05)
    assert body["skill"] == "spike" and body["guess"]["skill"] == "serve"
    assert client.post(f"/api/jobs/{job}/choose", json={"candidate": 0, "skill": "dance"}).status_code == 400
    assert client.post(f"/api/jobs/{job}/choose", json={"candidate": 0, "skill": "serve"}).json()["ok"]
    body = wait(client, job, pick=False)
    assert body["state"] == "done" and body["skill"] == "serve" and body["report"]["skill"] == "serve"


def test_share_link_shows_result_without_code(tmp_path, monkeypatch):
    use_fakes(monkeypatch)
    c = TestClient(server.create_app(data_dir=tmp_path, access_code="abc"))
    c.post("/api/login", json={"code": "abc"})
    job = c.post("/api/analyze", files={"video": ("s.mp4", b"v", "video/mp4")}).json()["job_id"]
    wait(c, job)
    tok = c.post(f"/api/jobs/{job}/share").json()["token"]
    assert c.post(f"/api/jobs/{job}/share").json()["token"] == tok          # 같은 결과는 같은 링크

    friend = TestClient(c.app)                                              # 코드 없는 다른 사람
    assert friend.get(f"/api/jobs/{job}").status_code == 401
    body = friend.get(f"/api/shared/{tok}").json()
    assert body["report"]["metrics"] and body["coach"]["improvements"]
    name = body["report"]["images"]["contact"]
    assert friend.get(f"/api/shared/{tok}/images/{name}").status_code == 200
    assert friend.get(f"/api/shared/{tok}/media/motion.mp4").status_code == 200
    assert friend.get(f"/api/shared/{tok}/images/..%2Freport.json").status_code == 404
    assert friend.get(f"/api/shared/{'x' * 24}").status_code == 404
    assert friend.post(f"/api/jobs/{job}/share").status_code == 401          # 공유는 코드 있는 사람만

    assert c.delete(f"/api/jobs/{job}/share").json()["ok"]
    assert friend.get(f"/api/shared/{tok}").status_code == 404               # 공유 중지
    assert c.post(f"/api/jobs/{job}/share").json()["token"] != tok


def test_reanalyze_with_another_skill(client):
    job = client.post("/api/analyze?skill=spike", files={"video": ("s.mp4", b"v", "video/mp4")}).json()["job_id"]
    assert wait(client, job)["skill"] == "spike"
    assert client.post(f"/api/jobs/{job}/reanalyze", json={"skill": "dance"}).status_code == 400
    assert client.post(f"/api/jobs/{job}/reanalyze", json={"skill": "toss"}).json()["ok"]
    time.sleep(0.1)
    body = wait(client, job, pick=False)
    assert body["skill"] == "toss" and body["report"]["skill"] == "toss" and not body["report"]["precise"]


def test_upload_with_start_cuts_clip(client, monkeypatch, tmp_path):
    """긴 영상에서 고른 구간: 서버가 그 구간만 잘라 분석하고, 원본은 지우고, 결과에 시작 시각을 남긴다."""
    cuts = []

    def fake_cut(src, dst, start, seconds=15):
        cuts.append((src.name, start))
        dst.write_bytes(b"clip of " + src.read_bytes())
        return dst

    monkeypatch.setattr(server, "cut_clip", fake_cut)
    data = b"long match video"
    r = client.post("/api/uploads", json={"filename": "m.mov", "size": len(data), "start_sec": 200.5})
    uid = r.json()["upload_id"]
    client.put(f"/api/uploads/{uid}?offset=0", content=data)
    job = client.post(f"/api/uploads/{uid}/complete").json()["job_id"]
    body = wait(client, job)
    assert body["state"] == "done" and cuts == [("input.mov", 200.5)]
    assert body["report"]["clip_start"] == 200.5
    files = [f.name for f in (tmp_path / "jobs" / job).glob("input.*")]
    assert files == ["input.mp4"]                                  # 원본(mov)은 지우고 잘린 구간만 보관
    assert client.post("/api/uploads", json={"filename": "m.mp4", "size": 4, "start_sec": -1}).status_code == 400


def test_cut_clip_and_time_based_reading(tmp_path):
    import cv2

    from volleycoach.pose import cut_clip, read_frames

    src = tmp_path / "long.mp4"
    w = cv2.VideoWriter(str(src), cv2.VideoWriter_fourcc(*"mp4v"), 30, (160, 48))
    for i in range(30 * 20):                       # 20초, 흰 상자 위치(8px)가 몇 초인지 표시
        im = np.zeros((48, 160, 3), np.uint8)
        im[:, (i // 30) * 8:(i // 30) * 8 + 8] = 255
        w.write(im)
    w.release()
    out = cut_clip(src, tmp_path / "clip.mp4", 12.0)
    frames, fps, truncated = read_frames(out)
    assert abs(fps - 30) < 0.5 and 7.5 <= len(frames) / fps <= 8.1 and not truncated
    assert int(np.argmax(frames[0][24, :, 0])) // 8 == 12       # 12초 장면부터
    with pytest.raises(ValueError):
        cut_clip(src, tmp_path / "x.mp4", 30.0)
    # fps 정보가 이상한 영상(브라우저에서 자른 webm 등)은 프레임 시각으로 읽는다
    wb = tmp_path / "rec.webm"
    w = cv2.VideoWriter(str(wb), cv2.VideoWriter_fourcc(*"VP80"), 30, (64, 48))
    if w.isOpened():
        for i in range(60):
            w.write(np.full((48, 64, 3), i * 4, np.uint8))
        w.release()
        frames, fps, _ = read_frames(wb)
        assert abs(fps - 30) < 1 and 55 <= len(frames) <= 61


def test_upload_jersey_number_passed_to_finder(client, monkeypatch):
    """찾을 등번호: 숫자 1~2자리만 받고, 선수 찾기에 넘긴다(앞의 0은 뗀다)."""
    seen = []

    def find(video, out, on_progress=None, target=None):
        seen.append(target)
        return fake_find(video, out, on_progress)

    monkeypatch.setattr(server, "find_players", find)
    assert client.post("/api/uploads", json={"filename": "m.mp4", "size": 4, "number": "1a"}).status_code == 400
    assert client.post("/api/uploads", json={"filename": "m.mp4", "size": 4, "number": "123"}).status_code == 400
    uid = client.post("/api/uploads", json={"filename": "m.mp4", "size": 4, "number": "07"}).json()["upload_id"]
    client.put(f"/api/uploads/{uid}?offset=0", content=b"data")
    job = client.post(f"/api/uploads/{uid}/complete").json()["job_id"]
    wait(client, job)
    assert seen == ["7"]


def test_delete_job_removes_everything(tmp_path, monkeypatch):
    """기록 지우기: 결과·영상·공유 링크가 모두 사라지고, 코드 없는 사람은 지울 수 없다."""
    use_fakes(monkeypatch)
    c = TestClient(server.create_app(data_dir=tmp_path, access_code="abc"))
    c.post("/api/login", json={"code": "abc"})
    job = c.post("/api/analyze", files={"video": ("s.mp4", b"v", "video/mp4")}).json()["job_id"]
    wait(c, job)
    tok = c.post(f"/api/jobs/{job}/share").json()["token"]
    assert TestClient(c.app).delete(f"/api/jobs/{job}").status_code == 401
    assert c.delete(f"/api/jobs/{job}").json()["ok"]
    assert not (tmp_path / "jobs" / job).exists()
    assert c.get(f"/api/jobs/{job}").status_code == 404
    assert c.get(f"/api/shared/{tok}").status_code == 404
    assert c.delete(f"/api/jobs/{job}").status_code == 404


def test_user_corrects_contact_and_it_is_saved_as_ground_truth(client, tmp_path):
    job = client.post("/api/analyze", files={"video": ("spike.mp4", b"fake video", "video/mp4")}).json()["job_id"]
    body = wait(client, job)
    ph = body["report"]["phases"]
    fps = body["report"]["video"]["fps"]
    auto = ph["contact"]["time_sec"]
    new = round(auto + 3 / fps, 3)                                   # 세 장면 뒤가 진짜 타점
    assert client.post(f"/api/jobs/{job}/moments", json={"moments": {"nope": 1.0}}).status_code == 400
    assert client.post(f"/api/jobs/{job}/moments", json={"moments": {"contact": 999.0}}).status_code == 400
    r = client.post(f"/api/jobs/{job}/moments", json={"moments": {"contact": new, "landing": None},
                                                      "keep_video": True})
    assert r.status_code == 200 and r.json()["reanalyzing"] and r.json()["video_kept"]
    body = wait(client, job, pick=False)
    assert body["state"] == "done"
    assert abs(body["report"]["phases"]["contact"]["time_sec"] - new) < 1e-6
    assert body["report"]["corrected"] == ["contact"]
    rec = client.app.state.labels.get(job)
    assert rec["moments"] == {"contact": new} and rec["auto"]["contact"] == auto
    for _ in range(50):                                                 # 영상 보관은 따로(스레드) 한다
        if (client.app.state.labels.get(job) or {}).get("video"):
            break
        time.sleep(0.05)
    labels = client.get("/api/coach/labels").json()                    # 코드 없는 개인 PC 실행: 코치 화면 열림
    assert labels["count"] == 1 and labels["errors"]["contact"]["n"] == 1
    assert labels["errors"]["contact"]["early"] == 1.0                 # 자동 장면이 일찍 잡혔다
    sample = labels["samples"][0]
    assert sample["events"]["contact"][0] == new and sample["pick"]["x"] == 0.5
    # 다시 고치면 처음 자동 장면은 그대로 남는다
    client.post(f"/api/jobs/{job}/moments", json={"moments": {"takeoff": ph["takeoff"]["time_sec"]}})
    wait(client, job, pick=False)
    rec = client.app.state.labels.get(job)
    assert rec["auto"]["contact"] == auto


def test_correction_after_video_is_deleted_recomputes_from_saved_pose(client):
    job = client.post("/api/analyze", files={"video": ("spike.mp4", b"fake video", "video/mp4")}).json()["job_id"]
    body = wait(client, job)
    rep = body["report"]
    fps = rep["video"]["fps"]
    new = round(rep["phases"]["contact"]["time_sec"] + 4 / fps, 3)
    old_value = {m["key"]: m["value"] for m in rep["metrics"]}["elbow_contact"]
    server.REANALYZE_TTL, ttl = -1, server.REANALYZE_TTL
    try:
        client.app.state.jobs.cleanup()                              # 1시간이 지나 원본 영상이 지워짐
    finally:
        server.REANALYZE_TTL = ttl
    r = client.post(f"/api/jobs/{job}/moments", json={"moments": {"contact": new}}).json()
    assert r["saved"] and not r["reanalyzing"] and r["recomputed"]
    body = client.get(f"/api/jobs/{job}").json()
    rep2 = body["report"]
    assert abs(rep2["phases"]["contact"]["time_sec"] - new) < 0.006 and rep2["corrected"] == ["contact"]
    assert "contact" in rep2["images_stale"] and "contact" not in rep2["images"]       # 바뀐 장면 사진은 뺀다
    assert rep2["images"].get("takeoff") == rep["images"].get("takeoff")              # 그대로인 장면 사진은 남긴다
    assert {m["key"]: m["value"] for m in rep2["metrics"]}["elbow_contact"] != old_value
    assert rep2["motion"] == rep["motion"] and body["coach"]["improvements"] is not None


def test_another_repetition_can_be_viewed_and_corrected_separately(client):
    """같은 동작을 여러 번 했으면 다른 동작을 골라 자세히 보고, 그 동작의 장면도 따로 고친다."""
    job = client.post("/api/analyze", files={"video": ("spike.mp4", b"fake video", "video/mp4")}).json()["job_id"]
    body = wait(client, job)
    fps = body["report"]["video"]["fps"]
    first = round(body["report"]["phases"]["contact"]["time_sec"] + 2 / fps, 3)
    client.post(f"/api/jobs/{job}/moments", json={"moments": {"contact": first}})
    wait(client, job, pick=False)
    assert client.post(f"/api/jobs/{job}/reanalyze", json={"focus": -5}).status_code == 400
    assert client.post(f"/api/jobs/{job}/reanalyze", json={"focus": 1.5}).json()["ok"]
    body = wait(client, job, pick=False)
    st = client.app.state.jobs.read(job)
    assert body["report"]["focus"] == 1.5 and st["focus"] == 1.5 and not st.get("precise")
    assert abs(body["report"]["phases"]["contact"]["time_sec"] - first) < 0.02       # 고친 장면은 그대로
    # 가짜 분석은 같은 구간을 돌려주므로, 다른 동작의 정답은 따로 저장되는지만 본다
    second = round(first + 1 / fps, 3)
    client.post(f"/api/jobs/{job}/moments", json={"moments": {"landing": second + 0.3}})
    wait(client, job, pick=False)
    rec = client.app.state.labels.get(f"{job}-r15")
    assert rec and rec["focus"] == 1.5 and rec["moments"] == {"landing": round(second + 0.3, 3)}
    sets = client.app.state.jobs.read(job)["moments"]
    assert sets == [{"contact": first, "landing": round(second + 0.3, 3)}]            # 같은 구간이면 한 묶음


def test_moments_for_each_repetition_go_to_their_own_window():
    from volleycoach.report import moment_frames

    seq = make_spike(good=False)
    a, b = seq.offset / seq.fps, (seq.offset + len(seq) + 30) / seq.fps
    assert moment_frames([{"contact": a + 0.5}, {"contact": b}], seq) == {"contact": round((a + 0.5) * seq.fps) - seq.offset}
    assert moment_frames({"contact": b}, seq) == {}
    assert moment_frames(None, seq) == {}
