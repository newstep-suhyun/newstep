"""웹 서버 테스트: 실제 자세 인식 대신 가짜 분석으로 업로드→진행→결과 흐름을 확인."""

import json
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from volleycoach import server
from volleycoach.annotate import save_keyframes
from volleycoach.report import build_report
from volleycoach.spike import analyze_spike

from .synthetic import make_spike


def fake_analyze(video, out, on_progress=None):
    out.mkdir(parents=True, exist_ok=True)
    if b"broken" in video.read_bytes():
        raise ValueError("영상에서 프레임을 읽지 못했습니다.")
    seq = make_spike(good=False)
    a = analyze_spike(seq)
    frames = [np.full((seq.height, seq.width, 3), 90, np.uint8) for _ in range(len(seq))]
    report = build_report(a, seq, save_keyframes(frames, seq, a, out))
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False), "utf-8")
    on_progress and on_progress("완료", 1.0)
    return report


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "analyze_video", fake_analyze)
    return TestClient(server.create_app(data_dir=tmp_path))


def wait(client, job_id):
    for _ in range(100):
        body = client.get(f"/api/jobs/{job_id}").json()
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
    assert not list((tmp_path / "jobs" / job).glob("input.*"))      # 원본 영상은 삭제됨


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
    assert r.status_code == 200 and "스파이크 코치" in r.text
    assert client.get("/manifest.webmanifest").status_code == 200
