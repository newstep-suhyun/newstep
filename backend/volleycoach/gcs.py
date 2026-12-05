"""큰 경기 영상을 Cloud Storage로 바로 올리기(서버 메모리를 거치지 않음).

서버가 이어 올리기(resumable) 세션을 열어 주면, 브라우저가 그 주소로 직접 조각을 올린다.
세션을 열 때 사이트 주소(Origin)를 함께 보내야 브라우저에서 그 주소로 올릴 수 있다.
인증은 Cloud Run 서비스 계정 토큰(메타데이터 서버)을 쓰므로 키 파일이 필요 없다.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("VOLLEYCOACH_GCS_API", "https://storage.googleapis.com").rstrip("/")
META = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"
_token: tuple[str, float] | None = None


class GcsError(RuntimeError):
    pass


def token() -> str:
    """서비스 계정 접근 토큰(만료 5분 전까지 재사용). 테스트용으로 VOLLEYCOACH_GCS_TOKEN을 쓸 수 있다."""
    global _token
    if os.environ.get("VOLLEYCOACH_GCS_TOKEN"):
        return os.environ["VOLLEYCOACH_GCS_TOKEN"]
    if _token and _token[1] > time.time() + 300:
        return _token[0]
    req = urllib.request.Request(META, headers={"Metadata-Flavor": "Google"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read())
    except (urllib.error.URLError, OSError) as e:
        raise GcsError("Cloud Storage 인증 토큰을 받지 못했습니다.") from e
    _token = (data["access_token"], time.time() + float(data.get("expires_in", 3000)))
    return _token[0]


def _q(name: str) -> str:
    return urllib.parse.quote(name, safe="")


def _call(method: str, url: str, headers: dict | None = None, data: bytes | None = None, auth: bool = True):
    h = dict(headers or {})
    if auth:
        h["Authorization"] = f"Bearer {token()}"
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()
    except (urllib.error.URLError, OSError) as e:
        raise GcsError("Cloud Storage에 연결하지 못했습니다.") from e


def start_upload(bucket: str, name: str, size: int, origin: str | None, content_type: str = "video/mp4") -> str:
    """이어 올리기 세션 주소. 브라우저는 이 주소로 PUT(Content-Range)해 조각을 올린다."""
    url = f"{API}/upload/storage/v1/b/{_q(bucket)}/o?uploadType=resumable&name={_q(name)}"
    headers = {"Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": content_type,
               "X-Upload-Content-Length": str(size)}
    if origin:
        headers["Origin"] = origin
    status, h, body = _call("POST", url, headers, json.dumps({"name": name, "contentType": content_type}).encode())
    loc = h.get("Location") or h.get("location")
    if status != 200 or not loc:
        raise GcsError(f"업로드 세션을 열지 못했습니다 ({status}). {body[:200]!r}")
    return loc


def received(session: str, size: int) -> int:
    """세션이 지금까지 받은 바이트 수. 다 받았으면 size, 세션이 없어졌으면 -1."""
    status, h, _ = _call("PUT", session, {"Content-Range": f"bytes */{size}", "Content-Length": "0"}, b"", auth=False)
    if status in (200, 201):
        return size
    if status == 308:
        rng = h.get("Range") or h.get("range")
        return int(rng.split("-")[1]) + 1 if rng else 0
    return -1


def object_size(bucket: str, name: str) -> int | None:
    status, _, body = _call("GET", f"{API}/storage/v1/b/{_q(bucket)}/o/{_q(name)}?fields=size")
    if status != 200:
        return None
    return int(json.loads(body)["size"])


def delete(bucket: str, name: str) -> None:
    try:
        _call("DELETE", f"{API}/storage/v1/b/{_q(bucket)}/o/{_q(name)}")
    except GcsError:
        pass


def media(bucket: str, name: str) -> tuple[str, str]:
    """ffmpeg로 바로 읽을 주소와 인증 헤더."""
    return f"{API}/download/storage/v1/b/{_q(bucket)}/o/{_q(name)}?alt=media", f"Authorization: Bearer {token()}\r\n"
