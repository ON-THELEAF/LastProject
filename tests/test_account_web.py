"""계정 관리(FEAT-035)를 HTTP로, 재설정 명령을 직접 불러 확인한다. 비밀번호와 이름은 모두 가짜."""
import json
import sys
from pathlib import Path

import pytest

import offline
import reset_admin
import web_api
import web_app
from DB import accounts, storage
from test_browser_save import PASSWORD, site  # noqa: F401
from test_login_web import NEED_LOGIN, STAFF_PASSWORD, ask, half_sent, reader, staff, token_of, uploaded  # noqa: F401
from test_split_reading import api, until  # noqa: F401

NEW = "새가짜비밀번호5678"


def error(site, name, cookie=None, **body):  # noqa: F811
    return ask(site, name, cookie, **body)[1]["error"]


def login(site, login_id, password):  # noqa: F811
    return ask(site, "login", "", login_id=login_id, password=password)


def test_answers_never_contain_password_fields(site, staff):  # noqa: F811
    assert ask(site, "add_account", login_id="kim", name="김직원", role="staff", password=NEW)[1] == {"ok": None}
    rows = ask(site, "accounts")[1]["ok"]
    assert [set(r) for r in rows] == [{"id", "login_id", "name", "role"}] * 3
    assert rows[2] == {"id": 3, "login_id": "kim", "name": "김직원", "role": "staff"}
    for name, body in (("set_role", {"id": 3, "role": "admin"}), ("reset_password", {"id": 3, "password": PASSWORD}), ("delete_account", {"id": 3})):
        assert ask(site, name, **body)[1] == {"ok": None}
    assert len(ask(site, "accounts")[1]["ok"]) == 2


@pytest.mark.parametrize("window", ["", "w9"], ids=["같은 창", "다른 창"])
def test_deleting_an_account_stops_its_work(reader, staff, window):  # noqa: F811
    """읽던 작업, 올린 파일, 받지 않은 소식 속 문서 값, 결과의 주인 기록이 남지 않는다. 다른 사람의 것은 그대로다."""
    site, api = reader.site, reader.api  # noqa: F811
    mine = Path(api.save_upload("b", "a.png", b"x"))
    api.results["남의것"] = web_api.Result(1, "x")

    def send(name, **body):
        return json.loads(site(name, body, Cookie=staff, **{"X-BD-Window": window})[1])["ok"]
    files = [json.loads(site("upload", Cookie=staff, **{"X-Batch": "b", "X-Name": n})[1])["ok"] for n in ("a.png", "b.png", "c.png")]
    api.step.release()
    send("read_start", files=files[:1])
    until(lambda: not api.queue)
    send("read_start", files=files[1:2])
    send("read_start", files=files[2:])
    jobs = list(api.queue)
    assert ask(site, "delete_account", id=2)[1] == {"ok": None}
    assert ask(site, "form_names", staff)[0].status == 401
    until(lambda: not api.queue and uploaded() == [mine])
    assert [j.cancelled for j in jobs] == [True, True]
    until(lambda: list(api.results) == ["남의것"] and not api.inbox)


def test_own_password_needs_the_old_one(site, staff):  # noqa: F811
    other = token_of(login(site, "staff", STAFF_PASSWORD)[0])
    assert "8~128자" in error(site, "change_password", staff, old=STAFF_PASSWORD, new="짧다")
    assert error(site, "change_password", staff, old="틀린비밀번호", new=NEW) == accounts.WRONG
    assert ask(site, "change_password", staff, old=STAFF_PASSWORD, new=NEW)[1] == {"ok": None}
    assert ask(site, "form_names", staff)[0].status == 200 and ask(site, "form_names", other)[0].status == 401
    assert "error" in login(site, "staff", STAFF_PASSWORD)[1] and "ok" in login(site, "staff", NEW)[1]
    said = [error(site, "change_password", staff, old="틀린비밀번호", new=PASSWORD) for _ in range(5)]
    assert said == [accounts.WRONG] * 5
    assert error(site, "change_password", staff, old=NEW, new=PASSWORD) == accounts.LOCKED
    assert ask(site, "form_names", staff)[0].status == 200       # 잠겨도 하던 일은 이어서 한다


def test_reset_ends_sessions_and_own_password_is_not_reset_here(site, staff):  # noqa: F811
    assert ask(site, "reset_password", id=2, password=NEW)[1] == {"ok": None}
    assert ask(site, "form_names", staff)[0].status == 401 and "ok" in login(site, "staff", NEW)[1]
    assert "비밀번호 바꾸기" in error(site, "reset_password", id=1, password=NEW)      # 지금 비밀번호를 묻지 않고 바꾸는 길이 되지 않게
    assert "ok" in login(site, "admin", PASSWORD)[1]


def test_last_admin_and_self(site, staff):  # noqa: F811
    for name, body in (("delete_account", {}), ("set_role", {"role": "staff"})):
        assert error(site, name, id=1, **body) == "마지막 관리자는 지우거나 직원으로 바꿀 수 없어요"
    ask(site, "set_role", id=2, role="admin")
    assert ask(site, "set_role", id=1, role="staff")[1] == {"ok": None}
    assert ask(site, "accounts")[0].status == 403 and ask(site, "session")[1]["ok"]["user"]["role"] == "staff"
    ask(site, "set_role", staff, id=1, role="admin")
    assert ask(site, "delete_account", id=1)[1] == {"ok": None}
    assert ask(site, "session")[1]["ok"] == {"user": None, "first": False} and ask(site, "accounts", staff)[0].status == 200


@pytest.mark.parametrize("name,body", [
    ("add_account", {"login_id": "back", "name": "몰래", "role": "admin", "password": NEW}), ("set_role", {"id": 3, "role": "admin"}),
    ("reset_password", {"id": 3, "password": NEW}), ("delete_account", {"id": 1})])
@pytest.mark.parametrize("end", ["지움", "직원으로"])
def test_admin_removed_meanwhile_changes_nothing(site, staff, name, body, end):  # noqa: F811
    """권한을 확인한 뒤 몸통을 늦게 보내는 사이 관리자가 아니게 되면 실행하지 않는다. 서로 동시에 지울 때도 하나만 된다."""
    accounts.set_role(2, "admin")
    accounts.add_account("kim", "김직원", "staff", PASSWORD)
    with half_sent(site, name, json.dumps(body).encode(), Cookie=staff) as finish:
        ask(site, "delete_account", id=2) if end == "지움" else ask(site, "set_role", id=2, role="staff")
        before = accounts.list_accounts()
        assert finish() == (200, {"error": "관리자만 할 수 있어요"})
    assert accounts.list_accounts() == before and "error" in login(site, "kim", NEW)[1]


def test_passwords_are_not_logged_or_answered(site, staff, capsys, caplog, monkeypatch):  # noqa: F811
    secret = "비밀값98765432"
    calls = [("add_account", {"login_id": "admin", "name": "가", "role": "staff", "password": secret}),
             ("add_account", {"login_id": "a", "name": "가", "role": "staff", "password": {"x": secret}}),
             ("add_account", {"login_id": "a", "name": "가", "role": "staff", "password": secret, "더": 1}),
             ("reset_password", {"id": 99, "password": secret}), ("reset_password", {"id": [secret], "password": secret + "\ud800"}),
             ("change_password", {"old": secret, "new": secret}), ("change_password", {"old": PASSWORD, "new": [secret]}), ("change_password", {"old": secret})]
    replies = [site(*c)[1] for c in calls]
    with monkeypatch.context() as m:
        m.setattr(accounts, "_salted", lambda *a: 1 / 0)
        replies += [site(n, b)[1] for n, b in (calls[0], ("reset_password", {"id": 2, "password": secret}), ("change_password", {"old": PASSWORD, "new": secret}))]
    assert all("error" in json.loads(r) for r in replies)
    seen = "".join(capsys.readouterr()) + caplog.text + b"".join(replies).decode()
    assert "ZeroDivisionError" in seen and secret not in seen and PASSWORD not in seen
    assert not [p for p in site.root.rglob("*") if p.is_file() and secret.encode() in p.read_bytes()]


def test_deleting_succeeds_even_if_cleaning_fails(site, staff, monkeypatch, caplog):  # noqa: F811
    def broken(*a, **k):
        raise OSError("김하늘 등본.png")
    monkeypatch.setattr(site.api, "forget_uploads", broken)
    assert ask(site, "delete_account", id=2)[1] == {"ok": None} and len(accounts.list_accounts()) == 1
    assert "OSError" in caplog.text and "김하늘" not in caplog.text


# ── 재설정 명령 ──
def run(monkeypatch, *argv, typed=()):
    """명령을 부르고 (끝난 이유, 비밀번호를 물은 횟수)를 돌려준다."""
    left, asked = list(typed), []
    monkeypatch.setattr(sys, "argv", ["reset_admin.py", *argv])
    monkeypatch.setattr(reset_admin.getpass, "getpass", lambda text: (asked.append(text), left.pop(0))[1])
    try:
        reset_admin.main()
    except SystemExit as err:
        return str(err.code), len(asked)
    return "", len(asked)


def test_reset_command_changes_only_admins(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(accounts.SCRYPT, "n", 2)
    assert "사무소.db" in run(monkeypatch, "admin")[0] and not accounts.db_path().exists()      # 없는 파일을 만들지 않는다
    accounts.prepare()
    accounts.add_account("admin", "김관리", "admin", PASSWORD)
    accounts.add_account("staff", "이직원", "staff", STAFF_PASSWORD)
    before = accounts.db_path().read_bytes()
    for name in ("staff", "없는아이디", "!"):
        why, asked = run(monkeypatch, name)
        assert why and not asked
    assert run(monkeypatch)[0] and NEW not in run(monkeypatch, "admin", NEW)[0]      # 비밀번호를 인자로 받지 않는다
    assert "서로 달라요" in run(monkeypatch, "admin", typed=[NEW, NEW + "x"])[0]
    assert "8~128자" in run(monkeypatch, "admin", typed=["짧다", "짧다"])[0]
    assert accounts.db_path().read_bytes() == before
    token = accounts.login("admin", PASSWORD)
    for _ in range(5):
        with pytest.raises(ValueError):
            accounts.login("admin", "틀린비밀번호")
    assert run(monkeypatch, " Admin ", typed=[NEW, NEW]) == ("", 2)
    assert accounts.session(token) is None and accounts.login("admin", NEW)       # 세션을 끊고 잠금도 푼다
    said = "".join(capsys.readouterr())
    assert "바꿨어요" in said and NEW not in said


def test_reset_command_checks_the_role_again_when_saving(site, staff, monkeypatch):  # noqa: F811
    accounts.set_role(2, "admin")
    monkeypatch.setattr(sys, "argv", ["reset_admin.py", "staff"])
    monkeypatch.setattr(reset_admin.getpass, "getpass", lambda text: (accounts.set_role(2, "staff"), NEW)[1])
    with pytest.raises(SystemExit, match="관리자만"):
        reset_admin.main()
    assert "ok" in login(site, "staff", STAFF_PASSWORD)[1]


def test_reset_command_works_while_the_program_is_on(site, monkeypatch):  # noqa: F811
    assert run(monkeypatch, "admin", typed=[NEW, NEW]) == ("", 2)
    r, body = ask(site, "form_names")
    assert (r.status, body) == NEED_LOGIN and "ok" in login(site, "admin", NEW)[1]


def test_reset_command_uses_the_same_file_as_the_program(monkeypatch):
    """프로그램은 offline이 정한 자리(프로그램 폴더)를 쓰고, 명령은 offline을 부르지 않는다."""
    monkeypatch.delenv("BD_CUSTOM")
    assert storage.custom_path() == offline.app_base() / "새 문서 종류.json"
    assert web_app.accounts is reset_admin.accounts
