"""로그인(FEAT-035)을 HTTP로 확인한다. 비밀번호와 이름은 모두 가짜."""
import http.client
import json
import logging
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import pytest

import web_api
import web_app
from access import ACCESS
from DB import accounts, storage
from test_browser_save import PASSWORD, site  # noqa: F401
from test_request_limits import head
from test_split_reading import api, read, until  # noqa: F401

STAFF_PASSWORD = "가짜직원비밀번호1"


def ask(site, name, cookie=None, /, **body):
    r, data = site(name, body, **({} if cookie is None else {"Cookie": cookie}))
    return r, json.loads(data)


def token_of(r):
    return r.getheader("Set-Cookie").split(";")[0]


@pytest.fixture
def staff(site):  # noqa: F811
    accounts.add_account("staff", "이직원", "staff", STAFF_PASSWORD)
    return token_of(ask(site, "login", "", login_id="staff", password=STAFF_PASSWORD)[0])


@pytest.fixture
def empty(site):  # noqa: F811
    """계정이 하나도 없는 새 폴더."""
    accounts.db_path().unlink()
    accounts.prepare()
    return site


def test_every_function_needs_login(site):  # noqa: F811
    names = [n for n, who in ACCESS.items() if who != "open"]
    assert len(names) > 20
    for name in names:
        for cookie in ("", "bd_session=", "bd_session=" + "a" * 43, "x=1"):
            r, body = ask(site, name, cookie)
            assert (r.status, body) == (401, {"error": "로그인이 필요해요", "login": True}), name


def test_expired_session_needs_login(site):  # noqa: F811
    with accounts.connect(write=True) as db:
        db.execute("UPDATE sessions SET expires_at = 1")
    assert ask(site, "form_names")[0].status == 401 and ask(site, "session")[1]["ok"] == {"user": None, "first": False}


def test_staff_cannot_call_admin_functions(site, staff):  # noqa: F811
    before = storage.custom_path().read_bytes()
    for name in [n for n, who in ACCESS.items() if who == "admin"]:
        r, body = ask(site, name, staff, name="시험 양식")
        assert r.status == 403 and "관리자" in body["error"] and "login" not in body, name
    assert storage.custom_path().read_bytes() == before
    assert ask(site, "form_names", staff)[1] == {"ok": ["시험 양식"]}


def test_role_is_read_on_every_request(site, staff):  # noqa: F811
    accounts.set_role(2, "admin")
    assert ask(site, "delete_form", staff, name="시험 양식")[1] == {"ok": None}
    accounts.set_role(2, "staff")
    assert ask(site, "delete_form", staff, name="시험 양식")[0].status == 403


def test_cookie_is_httponly_and_strict(site):  # noqa: F811
    r, body = ask(site, "login", "", login_id="admin", password=PASSWORD)
    name, *rest = r.getheader("Set-Cookie").split("; ")
    assert name.startswith("bd_session=") and sorted(rest) == ["HttpOnly", "Path=/", "SameSite=Strict"]
    assert body == {"ok": {"user": {"login_id": "admin", "name": "김관리", "role": "admin"}, "first": False}}       # 토큰은 쿠키에만
    assert ask(site, "session", token_of(r))[1] == body
    assert ask(site, "session", f"다른=값; {token_of(r)}; b=c".encode())[1] == body       # 같은 PC의 다른 프로그램이 둔 쿠키와 섞여도


def test_cookie_without_screen_header_is_refused(site):  # noqa: F811
    for headers in ({"X-BD": ""}, {"Host": "example.com"}):
        for name in ("form_names", "session", "logout"):
            assert site(name, **headers)[0].status == 403
    assert ask(site, "form_names")[0].status == 200


def test_screen_of_another_account_needs_login(site, staff):  # noqa: F811
    """같은 브라우저의 창은 쿠키가 하나다. 앞사람 화면의 요청을 나중에 로그인한 사람 이름으로 처리하지 않는다."""
    for name in ("form_names", "save_unpicked", "cancel_all", "logout"):
        for old in ("admin", ""):
            r, body = site(name, Cookie=staff, **{"X-BD-User": old})
            assert (r.status, json.loads(body)) == NEED_LOGIN, name
    assert site("form_names", Cookie=staff, **{"X-BD-User": "staff"})[0].status == 200       # 앞사람 화면의 로그아웃이 이 세션을 끝내지 않았다
    accounts.add_account("김직원", "김직원", "staff", STAFF_PASSWORD)
    korean = token_of(ask(site, "login", "", login_id="김직원", password=STAFF_PASSWORD)[0])
    assert site("form_names", Cookie=korean, **{"X-BD-User": quote("김직원")})[0].status == 200


def test_kept_login_cookie(site, staff):  # noqa: F811
    r, _ = ask(site, "login", "", login_id="staff", password=STAFF_PASSWORD, keep=True)
    kept = token_of(r)
    assert sorted(r.getheader("Set-Cookie").split("; ")[1:]) == ["HttpOnly", "Max-Age=604800", "Path=/", "SameSite=Strict"]
    r, _ = ask(site, "change_password", kept, old=STAFF_PASSWORD, new="새가짜비밀번호2")
    assert token_of(r) == kept and "Max-Age" not in r.getheader("Set-Cookie")      # 유지를 끝내고 창을 닫으면 사라지는 쿠키로
    r, _ = ask(site, "login", "", login_id="admin", password=PASSWORD, keep=True)
    assert "Max-Age" not in r.getheader("Set-Cookie")


def test_wrong_login_gives_no_cookie_and_locks(site):  # noqa: F811
    for login_id in ("admin", "없는아이디"):
        answers = [ask(site, "login", "", login_id=login_id, password="틀린비밀번호") for _ in range(6)]
        assert [b["error"] for _, b in answers] == [accounts.WRONG] * 5 + [accounts.LOCKED]
        assert {(r.status, r.getheader("Set-Cookie")) for r, _ in answers} == {(200, None)}


def test_first_admin_only_from_this_pc_and_once(empty, monkeypatch):
    new = {"login_id": "boss", "name": "박소장", "password": PASSWORD}
    real = web_app.Handler.setup

    def far(self):
        real(self)
        self.client_address = ("192.168.0.5", 5000)
    with monkeypatch.context() as m:
        m.setattr(web_app.Handler, "setup", far)
        assert ask(empty, "session", "")[1]["ok"] == {"user": None, "first": False}
        assert "프로그램이 켜진 PC" in ask(empty, "first_admin", "", **new)[1]["error"] and not accounts.has_accounts()
    assert ask(empty, "session", "")[1]["ok"] == {"user": None, "first": True}
    r, body = ask(empty, "first_admin", "", **new)
    assert body["ok"]["user"] == {"login_id": "boss", "name": "박소장", "role": "admin"}
    assert ask(empty, "form_names", token_of(r))[0].status == 200      # 만들면 바로 로그인된다
    r, body = ask(empty, "first_admin", "", **{**new, "login_id": "other"})
    assert "이미 계정이" in body["error"] and r.getheader("Set-Cookie") is None and len(accounts.list_accounts()) == 1


def test_logout_ends_session_and_removes_uploads(site):  # noqa: F811
    up = Path(site.api.save_upload("b", "a.png", b"x"))
    other = token_of(ask(site, "login", "", login_id="admin", password=PASSWORD)[0])
    r, body = ask(site, "logout")
    assert body == {"ok": None} and token_of(r) == "bd_session=" and "Max-Age=0" in r.getheader("Set-Cookie")
    assert ask(site, "form_names")[0].status == 401
    assert up.exists() and ask(site, "form_names", other)[0].status == 200       # 같은 계정의 다른 세션이 쓰고 있다
    ask(site, "logout", other)
    until(lambda: not up.exists())


def test_logging_in_again_ends_only_the_replaced_session(site, staff):  # noqa: F811
    """브라우저가 버린 쿠키의 세션이 남아 로그아웃해도 올린 파일이 지워지지 않는 일이 없게. 올린 파일은 지우지 않는다."""
    up = Path(site.api.save_upload("b", "a.png", b"x"))
    new = token_of(ask(site, "login", login_id="admin", password=PASSWORD)[0])
    assert ask(site, "form_names")[0].status == 401 and up.exists()
    ask(site, "login", new, login_id="staff", password=STAFF_PASSWORD)       # 다른 사람이 이어서 로그인
    time.sleep(0.3)
    assert ask(site, "form_names", new)[0].status == 401 and up.exists()      # 앞사람은 로그아웃한 것이 아니다: 다시 로그인해 이어서 한다
    last = token_of(ask(site, "login", "", login_id="admin", password=PASSWORD)[0])
    ask(site, "logout", last)
    until(lambda: not up.exists())


def test_logout_does_not_wait_and_keeps_new_uploads(api, monkeypatch):  # noqa: F811
    """멈추는 데 오래 걸리는 읽기가 있어도 바로 끝나고, 그사이 다시 로그인해 올린 파일은 지우지 않는다."""
    accounts.prepare()
    stop, old = web_app.threading.Event(), Path(read(api, "a.png")[0])
    until(lambda: api.seen)
    monkeypatch.setattr(api.queue[0], "cancel", stop.set)      # 취소가 아직 먹지 않은 읽기
    waiting = read(api, "b.png")
    api.forget_uploads(1)
    assert stop.is_set() and old.exists()       # 읽는 중인 원본을 지우지 않는다
    new = Path(api.save_upload("새것", "c.png", b"x"))
    until(lambda: len(api.queue) == 1)
    api.step.release()
    until(lambda: not old.exists() and not Path(waiting[0]).exists())
    assert new.exists() and not api.inbox       # 받지 않은 소식 속 문서 값도 남기지 않는다


def test_upload_that_cannot_be_removed_is_logged_without_its_name(site, monkeypatch, caplog):  # noqa: F811
    path = Path(site.api.save_upload("b", "김하늘 등본.png", b"x"))
    monkeypatch.setattr(web_api, "RETRY_SECONDS", (0.01, 0.01))
    with open(path, "rb"), caplog.at_level(logging.WARNING):
        with accounts.connect(write=True) as db:
            db.execute("DELETE FROM sessions")
        site.api.forget_uploads(1)
        until(lambda: caplog.records)
    assert "지우지 못" in caplog.text and "김하늘" not in caplog.text


def test_password_and_token_are_not_logged(site, capsys, monkeypatch, caplog):  # noqa: F811
    replies = [site("login", {"login_id": "admin", "password": "틀린비밀번호99"}),
               site("login", {"login_id": "admin", "password": PASSWORD, "더": 1}),
               site("login", {"login_id": {"x": PASSWORD}, "password": [PASSWORD]}),
               site("first_admin", {"login_id": "b", "name": "나", "password": PASSWORD})]
    good, body = site("login", {"login_id": "admin", "password": PASSWORD})
    token = token_of(good).split("=")[1]
    with monkeypatch.context() as m:
        m.setattr(accounts, "login", lambda *a: 1 / 0)
        replies.append(site("login", {"login_id": "admin", "password": PASSWORD}))
        m.setattr(accounts, "connect", lambda *a, **k: 1 / 0)
        broken, data = site("form_names", Cookie=token_of(good))
        assert broken.status == 500 and "error" in json.loads(data)       # 계정을 확인하지 못하면 열어 주지 않는다
    seen = "".join(capsys.readouterr()) + caplog.text + "".join(d.decode() for _, d in replies) + body.decode() + data.decode()
    assert "ZeroDivisionError" in seen
    saved = b"".join(p.read_bytes() for p in site.root.rglob("*") if p.is_file())
    for secret in (PASSWORD, "틀린비밀번호99", token, site.cookie.split("=")[1]):
        assert secret not in seen and secret.encode() not in saved


def test_second_start_only_tells(monkeypatch, tmp_path):
    """두 번째로 켜면 먼저 켠 쪽의 로그인과 올린 원본을 건드리지 않는다."""
    accounts.prepare()
    accounts.add_account("admin", "김관리", "admin", PASSWORD, first=True)
    token, up = accounts.login("admin", PASSWORD), web_api.UPLOADS / "1" / "a.png"
    up.parent.mkdir(parents=True)
    up.write_bytes(b"x")
    told = []
    monkeypatch.setattr(web_app, "DIST", tmp_path)
    (tmp_path / "index.html").write_text("x")
    monkeypatch.setattr(web_app, "find_browser", lambda: "x")
    monkeypatch.setattr(web_app, "tell", told.append)
    monkeypatch.setattr(web_app, "LOCK_WAIT", 0)
    monkeypatch.setattr(web_app.subprocess, "run", lambda *a: pytest.fail("창을 열었다"))
    monkeypatch.setattr(web_app, "lock_paths", lambda: [tmp_path / "켜짐"])
    first = web_app.hold(tmp_path / "켜짐")
    web_app.main()
    assert len(told) == 1 and "이미 켜져 있어요" in told[0] and up.exists() and accounts.session(token)
    first.close()
    again = web_app.hold(tmp_path / "켜짐")      # 앞의 프로그램이 끝나면 켤 수 있다
    assert again
    again.close()


def test_browser_is_told_not_to_offer_saving_passwords(tmp_path):
    prefs = tmp_path / "Default" / "Preferences"
    web_app.no_password_saving(tmp_path)
    prefs.write_text(json.dumps({"남길 것": 1, "profile": {"name": "가"}, "credentials_enable_service": True}), encoding="utf-8")
    web_app.no_password_saving(tmp_path)
    assert json.loads(prefs.read_text(encoding="utf-8")) == {
        "남길 것": 1, "credentials_enable_service": False, "credentials_enable_autosignin": False,
        "profile": {"name": "가", "password_manager_enabled": False}}
    for odd in ("깨짐", "[]", '{"profile": null}', '{"x": "\\ud800"}'):
        prefs.write_text(odd, encoding="utf-8")
        web_app.no_password_saving(tmp_path)
        assert json.loads(prefs.read_text(encoding="utf-8"))["credentials_enable_service"] is False, odd


def test_broken_account_file_stops_before_the_window(site, monkeypatch, tmp_path):  # noqa: F811
    accounts.db_path().write_bytes(b"x" * 5000)
    monkeypatch.setattr(web_app, "DIST", tmp_path)
    (tmp_path / "index.html").write_text("x")
    monkeypatch.setattr(web_app, "find_browser", lambda: "x")
    monkeypatch.setattr(web_app, "make_api", lambda: site.api)
    monkeypatch.setattr(web_app, "start_server", lambda *a: pytest.fail("서버를 열었다"))
    with pytest.raises(SystemExit, match="사무소.db"):
        web_app.main()


@pytest.mark.skipif(os.name != "nt", reason="junction은 Windows에만 있다")
def test_uploads_folder_is_the_real_path_behind_a_link(tmp_path):
    """엔진은 실제 경로를 돌려준다. LOCALAPPDATA가 링크면 올린 경로와 글자가 달라 저장이 거절된다."""
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], check=True, capture_output=True)
    code = f"import sys; sys.path[:0] = {sys.path!r}; import web_api; print(ascii(str(web_api.UPLOADS)))"
    out = subprocess.run([sys.executable, "-c", code], env={**os.environ, "LOCALAPPDATA": str(link)}, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == ascii(str(real.resolve() / "BridgeDocs" / "uploads"))


def test_many_connections_at_once_can_wait(monkeypatch):
    """대기 줄이 기본값 5면 연결이 몰릴 때 끊긴다."""
    monkeypatch.setattr(web_app.Handler, "api", None)
    server = web_app.start_server()
    try:
        assert server.request_queue_size == 128
    finally:
        server.shutdown()
        server.server_close()


# ── 로그아웃과 겹친 요청 ──
@contextmanager
def half_sent(site, name, body, **headers):  # noqa: F811
    """세션 확인을 통과할 만큼만 보내고 멈춘다. 나머지를 보내면 (응답 번호, JSON)을 돌려주는 함수를 준다."""
    with socket.create_connection(("127.0.0.1", site.port), timeout=10) as s:
        s.sendall(head(site, name, len(body), **headers) + body[:len(body) // 2])
        time.sleep(0.3)

        def finish():
            s.sendall(body[len(body) // 2:])
            r = http.client.HTTPResponse(s)
            r.begin()
            return r.status, json.loads(r.read())
        yield finish


def uploaded():
    """지우는 중인 폴더를 훑으면 Windows가 오류를 낸다(예전에 이 시험이 가끔 실패한 까닭): 다시 훑는다."""
    for _ in range(200):
        try:
            return [p for p in web_api.UPLOADS.rglob("*") if p.is_file()]
        except FileNotFoundError:
            time.sleep(0.01)
    raise AssertionError("올린 파일 폴더를 훑지 못했다")


@pytest.fixture
def reader(site, api, monkeypatch):  # noqa: F811
    """진짜 읽기 줄(문서마다 api.step을 풀어야 끝난다)을 HTTP로 부른다."""
    monkeypatch.setattr(web_app.Handler, "api", api)
    return SimpleNamespace(site=site, api=api)


NEED_LOGIN = (401, {"error": "로그인이 필요해요", "login": True})


LATE = (200, {"error": "처리하는 사이에 로그인이 끝났어요 — 다시 해 주세요"})      # login 표시가 없다: 화면이 다시 보내지 않는다


def prepare(api, name):
    """read_start나 reread에 보낼 몸통. reread면 한 번 읽어 둔다."""
    files = [api.save_upload("b", "a.png", b"x")]
    if name == "read_start":
        return {"files": files}
    api.step.release()
    api.read_start(files)
    until(lambda: not api.queue)
    return {"doc": next(e["doc"] for e in api.read_events()["events"] if e["type"] == "done") | {"doc_name": "가짜"}, "form": ""}


def test_upload_finished_after_logout_is_removed(site):  # noqa: F811
    with half_sent(site, "upload", b"x" * 1000, **{"X-Batch": "late", "X-Name": "a.png"}) as finish:
        ask(site, "logout")
        assert finish() == LATE
    until(lambda: not uploaded())


def test_late_upload_does_not_remove_files_of_the_next_login(site):  # noqa: F811
    with half_sent(site, "upload", b"x" * 1000, **{"X-Batch": "late", "X-Name": "a.png"}) as finish:
        ask(site, "logout")
        ask(site, "login", "", login_id="admin", password=PASSWORD)
        new = Path(site.api.save_upload("new", "b.png", b"x"))
        assert finish() == LATE
    assert uploaded() == [new]


def test_late_upload_keeps_other_files_when_someone_else_logged_in(site, staff):  # noqa: F811
    old = Path(site.api.save_upload("b", "a.png", b"x"))
    with half_sent(site, "upload", b"x" * 1000, **{"X-Batch": "b", "X-Name": "b.png"}) as finish:
        ask(site, "login", login_id="staff", password=STAFF_PASSWORD)
        assert finish() == LATE
    time.sleep(0.3)
    assert uploaded() == [old]


@pytest.mark.parametrize("quick", [False, True], ids=["읽는 중", "이미 다 읽음"])
@pytest.mark.parametrize("ends", ["같은 사람이 다시 로그인", "로그아웃", "다른 사람이 로그인"])
@pytest.mark.parametrize("name", ["read_start", "reread"])
def test_reading_whose_session_ended_meanwhile_is_taken_back(reader, staff, monkeypatch, name, ends, quick):
    """맡긴 뒤 답하기 전에 세션이 끝남. 401을 주면 화면이 다시 보내 두 번 읽고, 앞 작업의 소식이 두 번째 읽기를 끝난 것으로 보이게 한다."""
    site, api, body = reader.site, reader.api, prepare(reader.api, name)
    result = Path(body["doc"]["json_path"]) if name == "reread" else None
    before = result and result.read_bytes()
    since, real, jobs = api.read_events()["next"], getattr(api, name), []

    def slow(**k):
        out = real(**k)
        jobs.append(api.queue[-1])
        if quick:
            api.step.release()
            until(lambda: not api.queue) if name == "read_start" else time.sleep(0.2)      # 다시 읽기는 답하기 전에 저장하지 않는다
        if ends == "로그아웃":
            ask(site, "logout")
        else:
            login_id, password = ("admin", PASSWORD) if ends.startswith("같은") else ("staff", STAFF_PASSWORD)
            ask(site, "login", login_id=login_id, password=password)
        return out
    with monkeypatch.context() as m:
        m.setattr(api, name, slow)
        r, answer = ask(site, name, **body)
    assert r.status == 200 and "로그인이 끝났어요" in answer["error"] and "login" not in answer
    until(lambda: not api.queue)
    assert quick or jobs[0].cancelled
    assert not result or result.read_bytes() == before      # 화면에는 옛 값이 남으므로 결과 파일도 바뀌지 않아야 한다
    if ends == "로그아웃":
        return until(lambda: not uploaded())
    assert Path(body.get("files", body.get("doc", {}).get("files"))[0]).exists()       # 다시 로그인해 이어서 쓴다
    new = token_of(ask(site, "login", "", login_id="admin", password=PASSWORD)[0])
    assert ask(site, name, new, **body)[1] == {"ok": 1}
    api.step.release()
    until(lambda: not api.queue)
    got = ask(site, "read_events", new, since=since)[1]["ok"]
    kinds = [e["type"] for e in got["events"]]
    assert not got["gone"] and kinds.count("done") == kinds.count("finished") == 1 and kinds[-1] == "finished"


def test_taking_back_leaves_the_earlier_reading_of_the_window(reader, monkeypatch):
    site, api = reader.site, reader.api
    first = prepare(api, "read_start")
    ask(site, "read_start", **first)
    until(lambda: api.seen)
    real, new = api.read_start, []

    def slow(**k):
        out = real(**k)
        new.append(token_of(ask(site, "login", login_id="admin", password=PASSWORD)[0]))
        return out
    monkeypatch.setattr(api, "read_start", slow)
    second = [api.save_upload("c", "b.png", b"x")]
    assert "error" in ask(site, "read_start", files=second)[1]
    until(lambda: len(api.queue) == 1)
    api.step.release()
    until(lambda: not api.queue)
    events = ask(site, "read_events", new[0], since=0)[1]["ok"]["events"]
    assert [e["doc"]["files"] for e in events if e["type"] == "done"] == [first["files"]]
    assert [e["type"] for e in events].count("finished") == 1


def test_original_held_open_during_logout_is_removed_later(site, staff):  # noqa: F811
    """로그아웃과 겹쳐 시작한 읽기가 원본을 열고 있으면 Windows는 지우지 못한다. 놓은 뒤에 다시 지운다."""
    held, other = Path(site.api.save_upload("b", "a.png", b"x")), Path(site.api.save_upload("c", "b.png", b"x"))
    with open(held, "rb"):
        ask(site, "logout")
        until(lambda: not other.exists())
        ask(site, "login", "", login_id="admin", password=PASSWORD)
        new = Path(site.api.save_upload("d", "c.png", b"x"))      # 그사이 다시 로그인해 올린 것은 지우지 않는다
        time.sleep(0.3)
    until(lambda: not held.exists())
    assert uploaded() == [new]


@pytest.mark.parametrize("busy", ["원본이 열려 있음", "읽기가 아직 멈추지 않음"])
def test_same_batch_sent_again_after_login_is_kept(reader, monkeypatch, busy):
    """화면은 401을 받은 업로드를 다시 로그인한 뒤 같은 묶음과 이름으로 다시 보낸다. 앞의 것을 지우는 중이어도 새것은 남고 한 묶음이다."""
    site, api = reader.site, reader.api

    def send(cookie):
        return [Path(json.loads(site("upload", Cookie=cookie, **{"X-Batch": "b", "X-Name": n})[1])["ok"]) for n in ("a_p1.png", "a_p2.png")]
    old, held = send(site.cookie), None
    if busy.startswith("원본"):
        held = open(old[0], "rb")
    else:
        api.read_start([str(p) for p in old])
        until(lambda: api.seen)
        monkeypatch.setattr(api.queue[0], "cancel", lambda: None)
    try:
        ask(site, "logout")
        if held:
            until(lambda: not old[1].exists())
        new = send(token_of(ask(site, "login", "", login_id="admin", password=PASSWORD)[0]))
    finally:
        held.close() if held else api.step.release()
    until(lambda: not old[0].exists() or old[0] in new)
    time.sleep(1.5)
    assert sorted(uploaded()) == new and not set(new) & set(old)
    assert api.preview_groups([str(p) for p in new]) == [[str(p) for p in new]]


def test_session_that_runs_out_during_a_request_is_not_a_logout(site):  # noqa: F811
    """8시간이 지난 것은 다시 로그인해 이어서 한다. 올린 파일을 지우면 안 된다."""
    with half_sent(site, "upload", b"x" * 1000, **{"X-Batch": "late", "X-Name": "a.png"}) as finish:
        with accounts.connect(write=True) as db:
            db.execute("UPDATE sessions SET expires_at = ?", (time.time(),))
        time.sleep(1)
        assert finish()[0] == 200
    assert len(uploaded()) == 1 and ask(site, "form_names")[0].status == 401


def test_logout_finishes_even_if_cleaning_fails(site, monkeypatch):  # noqa: F811
    cancelled = []
    monkeypatch.setattr(site.api, "forget_uploads", lambda *a: 1 / 0)
    monkeypatch.setattr(site.api, "cancel_all", lambda: cancelled.append(1))
    r, body = ask(site, "logout")
    assert body == {"ok": None} and token_of(r) == "bd_session=" and cancelled == [1]
    assert ask(site, "form_names")[0].status == 401


def test_reread_that_answered_with_an_error_does_not_save(reader, monkeypatch):
    """맡긴 뒤 세션을 확인하다 계정 파일 오류가 나면 화면에는 오류가 보인다: 결과 파일도 그대로여야 한다."""
    site, api, body = reader.site, reader.api, prepare(reader.api, "reread")
    result = Path(body["doc"]["json_path"])
    before = result.read_bytes()

    def broken(self):
        raise accounts.sqlite3.OperationalError("locked")
    monkeypatch.setattr(web_app.Handler, "_logged_out", broken)
    api.step.release()
    assert "error" in ask(site, "reread", **body)[1]
    until(lambda: not api.queue)
    assert result.read_bytes() == before
