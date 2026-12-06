"""큰 영상 직접 주소: 서명이 맞으면 쿠키 없이 구간 응답, 틀리면 403."""
import os
import urllib.parse

from fastapi.testclient import TestClient

from volleycoach import server

JID = "0123456789abcdef0123456789abcdef"


def test_signed_direct_media(tmp_path, monkeypatch):
    monkeypatch.delenv("K_SERVICE", raising=False)
    monkeypatch.delenv("VOLLEYCOACH_DIRECT_URL", raising=False)
    server._DIRECT.clear()
    app = server.create_app(data_dir=tmp_path / "d", archive_dir=tmp_path / "a", access_code="1234")
    (tmp_path / "a" / JID).mkdir(parents=True)
    data = os.urandom(10_000_000)
    (tmp_path / "a" / JID / "highlight.mp4").write_bytes(data)
    gate = server.AccessGate("1234")
    import time
    exp = int(time.time()) + 3600
    q = urllib.parse.urlencode({"exp": exp, "sig": gate.sign(JID, "highlight.mp4", exp), "v": 1})
    c = TestClient(app)
    r = c.get(f"/api/m/{JID}/highlight.mp4?{q}", headers={"Range": "bytes=0-1023"})
    assert r.status_code == 206 and r.content == data[:1024]
    assert r.headers["access-control-allow-origin"] == "*"
    assert "Content-Range" in r.headers["access-control-expose-headers"]
    r = c.get(f"/api/m/{JID}/highlight.mp4?{q}", headers={"Range": "bytes=0-"})
    assert r.status_code == 206 and len(r.content) == server.MEDIA_CHUNK
    bad = q.replace("sig=", "sig=0")
    assert c.get(f"/api/m/{JID}/highlight.mp4?{bad}").status_code == 403
    old = urllib.parse.urlencode({"exp": 10, "sig": gate.sign(JID, "highlight.mp4", 10)})
    assert c.get(f"/api/m/{JID}/highlight.mp4?{old}").status_code == 403
    assert c.get(f"/api/jobs/{JID}/media/highlight.mp4").status_code == 401   # 앱 주소는 여전히 쿠키 필요
