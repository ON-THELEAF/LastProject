"""요청 크기 제한: 몸통을 읽기 전에 크기를 보고, 거절할 때는 한도 안의 몸통만 버린다."""
import http.client
import json
import os
import socket
import struct
import time

import pytest

from test_browser_save import site  # noqa: F401
import web_app
from web_app import MAX_JSON, MAX_UPLOAD


def raw(site, name, length, body=b"", **headers):
    """머리글을 직접 적어 보낸다(몸통 없이도). -> (응답 번호, JSON)."""
    c = http.client.HTTPConnection("127.0.0.1", site.port, timeout=10)
    c.putrequest("POST", f"/api/{name}")
    for k, v in {"X-BD": "1", "Cookie": site.cookie, "Content-Length": length, **headers}.items():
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


@pytest.mark.parametrize("name", ["session", "login", "first_admin", "add_account", "reset_password", "change_password"])
def test_functions_without_login_or_with_password_take_only_4kb(site, name):
    status, body = raw(site, name, 4097)
    assert status == 413 and "4KB" in body["error"] and "문서" not in body["error"]
    assert raw(site, name, 4096, b"{}".ljust(4096))[0] == 200
    assert "20MB" in raw(site, "status", MAX_JSON + 1)[1]["error"]


def test_json_limit_is_20mb():
    assert MAX_JSON == 20 * 2**20


def test_the_limit_for_a_name_also_bounds_the_draining(site, monkeypatch):
    """이름마다의 한도는 한 곳: 뒤에 login 한도를 줄이면 거절할 때 읽어 버리는 양도 같이 준다."""
    monkeypatch.setattr(web_app.Handler, "_limit", lambda self, name: 4, raising=False)
    assert raw(site, "status", 5)[0] == 413
    assert raw(site, "status", 5, **{"X-BD": "0"})[0] == 403      # 몸통 없이도 답이 온다 = 읽지 않음


# ── 덜 온 몸통·끊긴 연결 ──
def head(site, name, length, **headers):
    lines = [f"POST /api/{name} HTTP/1.1", "Host: 127.0.0.1", f"Content-Length: {length}",
             *(f"{k}: {v}" for k, v in {"X-BD": "1", "Cookie": site.cookie, **headers}.items())]
    return "\r\n".join(lines).encode() + b"\r\n\r\n"


@pytest.mark.parametrize("name", ["upload", "status"])
def test_short_body_is_not_processed(site, monkeypatch, name):
    called = []
    monkeypatch.setattr(site.api, "save_upload", lambda *a: called.append(a), raising=False)
    monkeypatch.setattr(site.api, "status", lambda: called.append(name), raising=False)
    with socket.create_connection(("127.0.0.1", site.port), timeout=10) as s:
        s.sendall(head(site, name, 1000) + b"{}".ljust(500))
        s.shutdown(socket.SHUT_WR)
        assert s.recv(100) == b""
    assert not called


@pytest.mark.parametrize("name", ["upload", "nope"])      # 몸통 읽기, 버리기
def test_reset_while_reading_the_body_ends_quietly(site, capfd, name):
    s = socket.create_connection(("127.0.0.1", site.port), timeout=10)
    s.sendall(head(site, name, 100_000) + b"x" * 100)
    time.sleep(0.3)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("HH" if os.name == "nt" else "ii", 1, 0))
    s.close()      # RST
    time.sleep(0.5)
    assert capfd.readouterr().err == ""


def test_connection_error_inside_a_feature_is_still_reported(site, monkeypatch):
    def boom():
        raise ConnectionResetError("기능 안의 오류")
    monkeypatch.setattr(site.api, "status", boom, raising=False)
    assert raw(site, "status", 2, b"{}") == (200, {"error": "처리 중 오류: 기능 안의 오류"})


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
        s.sendall(b"POST /api/upload HTTP/1.1\r\nHost: 127.0.0.1\r\nX-BD: 1\r\nX-Name: a.pdf\r\nContent-Length: 1000\r\nCookie: " + site.cookie.encode() + b"\r\n\r\n")
        for _ in range(10):       # 모두 1.5초: 제한 시간보다 길지만 계속 온다
            time.sleep(0.15)
            s.sendall(b"x" * 100)
        r = http.client.HTTPResponse(s)
        r.begin()
        assert web_app.Path(json.loads(r.read())["ok"]).stat().st_size == 1000


@pytest.mark.parametrize("sent", [
    b"",                                                                                  # 연결만 해 둠
    b"POST /api/status HTTP/1.1\r\nHost: 127.0.0.1\r\n",                                  # 머리글에서 멈춤
    b"POST /api/upload HTTP/1.1\r\nHost: 127.0.0.1\r\nX-BD: 1\r\nCookie: @\r\nContent-Length: 9\r\n\r\nxx",   # 몸통에서 멈춤
    b"POST /api/nope HTTP/1.1\r\nHost: 127.0.0.1\r\nX-BD: 1\r\nContent-Length: 9\r\n\r\nxx"])    # 버리다가 멈춤
def test_stalled_connection_is_cut_quietly(site, monkeypatch, capfd, sent):
    monkeypatch.setattr(web_app.Handler, "timeout", 0.3)
    with socket.create_connection(("127.0.0.1", site.port), timeout=10) as s:
        s.sendall(sent.replace(b"@", site.cookie.encode()))
        assert s.recv(100) == b""      # 서버가 끊었다(10초 안에 안 끊으면 TimeoutError)
    assert capfd.readouterr().err == ""
