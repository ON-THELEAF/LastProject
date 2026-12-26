"""요청 크기 제한: 몸통을 읽기 전에 크기를 보고, 거절할 때는 한도 안의 몸통만 버린다."""
import http.client
import json
import socket
import time

import pytest

from test_browser_save import site  # noqa: F401
import web_app
from web_app import MAX_JSON, MAX_UPLOAD


def raw(site, name, length, body=b"", **headers):
    """머리글을 직접 적어 보낸다(몸통 없이도). -> (응답 번호, JSON)."""
    c = http.client.HTTPConnection("127.0.0.1", site.port, timeout=10)
    c.putrequest("POST", f"/api/{name}")
    for k, v in {"X-BD": "1", "Content-Length": length, **headers}.items():
        if v is not None:
            c.putheader(k, str(v))
    c.endheaders(body or None)
    r = c.getresponse()
    data = json.loads(r.read())
    c.close()
    return r.status, data


@pytest.mark.parametrize("name,length,code", [
    ("upload", MAX_UPLOAD + 1, 413), ("status", MAX_JSON + 1, 413),
    ("status", "-1", 400), ("status", "abc", 400), ("status", "1_0", 400), pytest.param("status", "9" * 5000, 400, id="긴 숫자"), ("status", None, 411)])
def test_bad_sizes_are_refused_before_reading(site, name, length, code):
    status, body = raw(site, name, length)
    assert status == code and body["error"]


def test_upload_too_big_says_why(site):
    assert raw(site, "upload", MAX_UPLOAD + 1)[1]["error"] == "파일이 너무 커요(50MB까지 넣을 수 있어요)"


@pytest.mark.parametrize("name,headers,code", [("nope", {}, 404), ("_uploaded", {}, 404), ("status", {"X-BD": "0"}, 403)])
def test_refused_request_reads_the_body_first(site, name, headers, code):
    big = b"x" * (5 * 2**20)
    status, body = raw(site, name, len(big), big, **headers)
    assert status == code and body["error"]


@pytest.mark.parametrize("name,length", [("upload", MAX_UPLOAD + 1), ("nope", MAX_JSON + 1), ("status", "abc"), ("status", None)])
def test_refused_request_never_reads_past_the_limit(site, name, length):
    """몸통을 보내지 않았는데 답이 오면 읽으려 하지 않은 것."""
    status, body = raw(site, name, length, **{"X-BD": "0"})
    assert status == 403 and body["error"]


def test_exact_limit_passes_and_one_more_byte_does_not(site):
    status, body = raw(site, "upload", MAX_UPLOAD, b"x" * MAX_UPLOAD, **{"X-Batch": "b", "X-Name": "a.pdf"})
    assert status == 200 and web_app.Path(body["ok"]).stat().st_size == MAX_UPLOAD
    status, body = raw(site, "form_names", MAX_JSON, b"{}".ljust(MAX_JSON))
    assert status == 200 and "ok" in body
    assert raw(site, "upload", MAX_UPLOAD + 1)[0] == raw(site, "status", MAX_JSON + 1)[0] == 413


@pytest.mark.parametrize("length", [None, 2])
def test_chunked_request_is_411(site, length):
    status, body = raw(site, "status", length, **{"Transfer-Encoding": "chunked"})
    assert status == 411 and body["error"]


# ── 소켓 제한 시간 ──
def test_stalled_connections_are_cut_after_60_seconds():
    assert web_app.Handler.timeout == 60


def test_work_longer_than_the_timeout_still_replies(site, monkeypatch):
    monkeypatch.setattr(web_app.Handler, "timeout", 0.3)
    monkeypatch.setattr(site.api, "status", lambda: time.sleep(1) or "끝", raising=False)
    assert raw(site, "status", 2, b"{}") == (200, {"ok": "끝"})


def test_slow_but_steady_upload_is_not_cut(site, monkeypatch):
    monkeypatch.setattr(web_app.Handler, "timeout", 0.5)
    with socket.create_connection(("127.0.0.1", site.port), timeout=10) as s:
        s.sendall(b"POST /api/upload HTTP/1.1\r\nHost: 127.0.0.1\r\nX-BD: 1\r\nX-Name: a.pdf\r\nContent-Length: 1000\r\n\r\n")
        for _ in range(10):       # 모두 1.5초: 제한 시간보다 길지만 계속 온다
            time.sleep(0.15)
            s.sendall(b"x" * 100)
        r = http.client.HTTPResponse(s)
        r.begin()
        assert web_app.Path(json.loads(r.read())["ok"]).stat().st_size == 1000


@pytest.mark.parametrize("sent", [
    b"",                                                                                  # 연결만 해 둠
    b"POST /api/status HTTP/1.1\r\nHost: 127.0.0.1\r\n",                                  # 머리글에서 멈춤
    b"POST /api/upload HTTP/1.1\r\nHost: 127.0.0.1\r\nX-BD: 1\r\nContent-Length: 9\r\n\r\nxx",   # 몸통에서 멈춤
    b"POST /api/nope HTTP/1.1\r\nHost: 127.0.0.1\r\nX-BD: 1\r\nContent-Length: 9\r\n\r\nxx"])    # 버리다가 멈춤
def test_stalled_connection_is_cut_quietly(site, monkeypatch, capfd, sent):
    monkeypatch.setattr(web_app.Handler, "timeout", 0.3)
    with socket.create_connection(("127.0.0.1", site.port), timeout=10) as s:
        s.sendall(sent)
        assert s.recv(100) == b""      # 서버가 끊었다(10초 안에 안 끊으면 TimeoutError)
    assert capfd.readouterr().err == ""
