"""계정·세션 저장(FEAT-035). 비밀번호는 모두 지어낸 것이고 DB는 tmp_path에만 만든다."""
import hashlib
import os
import sqlite3
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path

import pytest

from DB import accounts

ROOT = Path(__file__).resolve().parents[1]
PW, NEW_PW = "가짜-비밀번호-1", "가짜-비밀번호-2"
REAL_COST = dict(accounts.SCRYPT)
WRONG = "아이디나 비밀번호가 맞지 않아요. 5번 틀리면 5분 동안 로그인할 수 없어요"
LOCKED = "5번 틀려서 5분 동안 로그인할 수 없어요"
real_scrypt = hashlib.scrypt


@pytest.fixture
def place(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_CUSTOM", str(tmp_path / "새 문서 종류.json"))
    monkeypatch.setattr(accounts, "SCRYPT", {"n": 2, "r": 1, "p": 1})      # 실제 값은 0.2초라 시험이 느려진다
    return tmp_path / "사무소.db"


@pytest.fixture
def db(place):
    accounts.prepare()
    return place


@pytest.fixture
def boss(db):
    return accounts.add_account("boss", "김관리", "admin", PW, first=True)


@pytest.fixture
def scrypts(monkeypatch):
    calls = []
    monkeypatch.setattr(hashlib, "scrypt", lambda *a, **k: (calls.append(k), real_scrypt(*a, **k))[1])
    return calls


def at(t):
    return lambda: t


def error(fn, *a, **k):
    with pytest.raises(ValueError) as e:
        fn(*a, **k)
    return str(e.value)


def wrong(n, login_id="boss", t=1000):
    return [error(accounts.login, login_id, "틀린-비밀번호", now=at(t)) for _ in range(n)]


def sql(path, query, *args):
    con = sqlite3.connect(path)
    try:
        with con:
            return con.execute(query, args).fetchall()
    finally:
        con.close()


def together(*jobs):
    """한꺼번에 시작해 각각의 결과(예외면 문구)를 돌려준다."""
    gate, out = threading.Barrier(len(jobs)), [None] * len(jobs)

    def run(i, job):
        gate.wait()
        try:
            out[i] = job()
        except Exception as err:
            out[i] = str(err)
    threads = [threading.Thread(target=run, args=x) for x in enumerate(jobs)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return out


# ── DB 열기 ──

def test_all_tables_exist_and_audit_cannot_change(db):
    assert {n for n, in sql(db, "SELECT name FROM sqlite_master")} >= {
        "accounts", "sessions", "login_fails", "audit", "audit_no_update", "audit_no_delete"}
    assert sql(db, "PRAGMA user_version") == [(2,)]
    sql(db, "INSERT INTO audit (at, login_id, name, kind, action, target) VALUES ('a','b','c','d','e','f')")
    with pytest.raises(sqlite3.IntegrityError, match="고칠 수 없어요"):
        sql(db, "UPDATE audit SET name='x'")
    with pytest.raises(sqlite3.IntegrityError, match="지울 수 없어요"):
        sql(db, "DELETE FROM audit")


def test_audit_cannot_be_replaced_either(db):
    with accounts.connect(write=True) as con:
        con.execute("INSERT INTO audit (at, login_id, name, kind, action, target) VALUES ('a','b','c','d','e','f')")
    before = sql(db, "SELECT * FROM audit")
    for query in ("REPLACE INTO audit (id, at, login_id, name, kind, action, target) VALUES (1,'a','b','바꿈','d','e','f')",
                  "UPDATE audit SET name = '바꿈'", "DELETE FROM audit"):
        with pytest.raises(sqlite3.IntegrityError, match="변경 기록은"), accounts.connect(write=True) as con:
            con.execute(query)
    assert sql(db, "SELECT * FROM audit") == before
    assert wrong(2, "kim") == [WRONG] * 2           # login_fails의 REPLACE는 그대로 된다
    assert sql(db, "SELECT login_id, fails FROM login_fails") == [("kim", 2)]


def test_reading_does_not_wait_for_a_writer(boss, db):
    token = accounts.login("boss", PW)
    con = sqlite3.connect(db, isolation_level=None)
    try:
        con.execute("BEGIN IMMEDIATE")
        start = time.monotonic()
        assert accounts.session(token) == boss
        assert accounts.list_accounts() == [boss] and accounts.has_accounts()
        assert time.monotonic() - start < 2         # 잠금을 기다리면 10초
    finally:
        con.close()


def test_connect_reads_only_unless_asked_and_rolls_back(boss, db):
    with pytest.raises(sqlite3.OperationalError), accounts.connect() as con:
        con.execute("DELETE FROM accounts")
    with pytest.raises(KeyError), accounts.connect(write=True) as con:
        con.execute("DELETE FROM accounts")
        raise KeyError
    assert accounts.list_accounts() == [boss]
    with pytest.raises(sqlite3.IntegrityError), accounts.connect(write=True) as con:       # foreign_keys=ON
        con.execute("INSERT INTO sessions (token_hash, account_id, expires_at) VALUES ('x', 999, 1)")
    db.rename(db.with_name("닫혔음"))                  # 연결이 남아 있으면 Windows가 막는다


def test_missing_file_is_an_error_not_zero_accounts(boss, db):
    db.unlink()
    for call in (accounts.has_accounts, accounts.list_accounts, lambda: accounts.session("x"), lambda: accounts.login("boss", PW),
                 lambda: accounts.add_account("two", "둘", "admin", PW, first=True)):
        with pytest.raises(sqlite3.OperationalError):
            call()
    assert not db.exists()


def test_folder_name_with_url_characters(place, monkeypatch):
    folder = place.parent / "한 글 #1 %41&mode=ro"
    monkeypatch.setenv("BD_CUSTOM", str(folder / "새 문서 종류.json"))
    accounts.prepare()
    accounts.add_account("boss", "김관리", "admin", PW, first=True)
    assert accounts.has_accounts()
    assert [p.name for p in folder.iterdir()] == ["사무소.db"]
    assert [p.name for p in place.parent.iterdir()] == [folder.name]


def test_half_made_file_is_made_again(place, monkeypatch):
    mine, others = (place.with_name(f"사무소.db.{n}.new") for n in (os.getpid(), "다른 창"))
    mine.write_bytes("만들다 꺼짐".encode())
    others.write_bytes("만드는 중".encode())            # 지금 만들고 있는 다른 창의 것일 수 있어 건드리지 않는다
    with monkeypatch.context() as m:
        def die(*a):
            raise OSError(5, "꺼짐")
        m.setattr(accounts.os, "rename", die)
        assert str(place.parent) not in error(accounts.prepare)
        assert not place.exists()
    accounts.prepare()
    assert {p.name for p in place.parent.iterdir()} == {"사무소.db", others.name} and not accounts.has_accounts()
    assert others.read_bytes() == "만드는 중".encode()


def test_file_made_meanwhile_is_not_overwritten(boss, db, monkeypatch):
    """다른 창이 먼저 만들었으면 그 파일을 쓴다."""
    made = db.read_bytes()
    db.unlink()
    real = accounts.os.rename
    monkeypatch.setattr(accounts.os, "rename", lambda a, b: (db.write_bytes(made), real(a, b)))
    accounts.prepare()
    assert accounts.list_accounts() == [boss]
    assert [p.name for p in db.parent.iterdir()] == ["사무소.db"]


def test_programs_started_together_share_one_file(tmp_path):
    """처음 켜는 프로그램 3개가 동시에 만들어도 모두 켜진다."""
    code = ("import os, sys\nfrom DB import accounts\nprint('ready', flush=True)\n"
            "for line in sys.stdin:\n    os.environ['BD_CUSTOM'] = line.strip()\n"
            "    try:\n        accounts.prepare()\n        print('ok', flush=True)\n"
            "    except Exception as err:\n        print(repr(err), flush=True)\n")
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    programs = [subprocess.Popen([sys.executable, "-X", "utf8", "-c", code], env=env, encoding="utf-8",
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE) for _ in range(3)]
    try:
        assert [p.stdout.readline() for p in programs] == ["ready\n"] * 3
        for i in range(10):
            for p in programs:
                p.stdin.write(f"{tmp_path / str(i) / 'x.json'}\n")
                p.stdin.flush()
            assert [p.stdout.readline() for p in programs] == ["ok\n"] * 3
            assert [f.name for f in (tmp_path / str(i)).iterdir()] == ["사무소.db"]
    finally:
        for p in programs:
            p.communicate()


def test_journal_of_a_program_that_just_made_the_file(boss, db, monkeypatch):
    """파일이 없다고 본 바로 뒤에 다른 창이 만들고 저장 중이면, 남은 기록으로 잘못 보지 않는다."""
    made, real, seen = db.read_bytes(), Path.exists, []
    db.unlink()

    def exists(p):
        if p == db and not seen:
            seen.append(p)
            db.write_bytes(made)
            db.with_name("사무소.db-journal").write_bytes(b"")
            return False
        return real(p)
    monkeypatch.setattr(Path, "exists", exists)
    accounts.prepare()
    assert accounts.list_accounts() == [boss]


def test_leftover_journal_is_not_mixed_into_a_new_file(place):
    journal = place.with_name("사무소.db-journal")
    journal.write_bytes(b"x")
    assert "사무소.db" in error(accounts.prepare)
    assert not place.exists() and journal.read_bytes() == b"x"


def test_prepare_again_keeps_accounts_and_ends_sessions(boss):
    token = accounts.login("boss", PW)
    accounts.prepare()
    assert accounts.list_accounts() == [boss] and accounts.session(token) is None


def test_message_has_no_english(place):
    place.write_bytes("깨짐".encode())
    with pytest.raises(ValueError) as e:
        accounts.prepare()
    assert not any(c.isascii() and c.isalpha() for c in str(e.value).replace("사무소.db", ""))
    assert isinstance(e.value.__cause__, sqlite3.Error)


def test_damaged_first_page_stops(place):
    """첫 쪽의 어느 글자가 깨져도 파이썬 오류가 그대로 나오지 않는다."""
    accounts.prepare()
    data = place.read_bytes()
    for i in [*range(100, 200, 7), *range(3900, 4096, 3), 3934]:
        place.write_bytes(data[:i] + b"\xff" + data[i + 1:])
        try:
            accounts.prepare()
        except ValueError as err:
            assert type(err) is ValueError and "사무소.db" in str(err), i


def refused(path):
    before = path.read_bytes()
    text = error(accounts.prepare)
    assert "사무소.db" in text and str(path.parent) not in text and path.read_bytes() == before
    assert [p.name for p in path.parent.iterdir()] == ["사무소.db"]


@pytest.mark.parametrize("data", [b"", "깨짐".encode(), b"x" * 9000], ids=["empty", "short", "long"])
def test_broken_file_stops_instead_of_starting_over(place, data):
    place.write_bytes(data)
    refused(place)


@pytest.mark.parametrize("query", [
    "PRAGMA user_version = 0", "PRAGMA user_version = 3", "DROP TABLE accounts", "DROP TABLE sessions", "DROP TABLE login_fails",
    "DROP TABLE audit", "DROP TRIGGER audit_no_update", "DROP TRIGGER audit_no_delete", "DELETE FROM accounts"])
def test_changed_file_stops(boss, db, query):
    sql(db, query)
    refused(db)


def test_damaged_page_stops(boss, db):
    """머리 부분은 멀쩡하고 뒤쪽 쪽만 깨진 파일."""
    page, = sql(db, "SELECT rootpage FROM sqlite_master WHERE name='audit'")[0]
    data = bytearray(db.read_bytes())
    data[(page - 1) * 4096:page * 4096] = b"\xff" * 4096
    db.write_bytes(data)
    refused(db)


# ── 아이디·비밀번호·이름 ──

def test_first_admin_only_once(db):
    out = together(*[lambda i=i: accounts.add_account(f"boss{i}", "김관리", "admin", PW, first=True) for i in range(2)])
    assert sorted(type(x).__name__ for x in out) == ["Account", "str"]
    assert len(accounts.list_accounts()) == 1


def test_first_account_must_be_admin(db):
    error(accounts.add_account, "kim", "김직원", "staff", PW, first=True)
    assert not accounts.has_accounts()


def test_same_id_in_another_spelling(db):
    made = accounts.add_account("  Kim.한글_1-a ", "김직원", "staff", PW)
    assert made.login_id == "kim.한글_1-a"
    other = unicodedata.normalize("NFD", "KIM.한글_1-A")
    assert error(accounts.add_account, other, "다른 이름", "staff", PW) == "이미 있는 아이디예요"
    assert accounts.session(accounts.login(other, PW)) == made


@pytest.mark.parametrize("bad", ["", "  ", "a" * 33, "a b", "a/b", "a\n b", "\ud800", None, 7, ["a"]])
def test_bad_login_id(db, bad):
    text = error(accounts.add_account, bad, "이름", "staff", PW)
    assert "아이디" in text and (not isinstance(bad, str) or len(bad.strip()) < 3 or bad not in text)
    accounts.add_account("a" * 32, "이름", "staff", PW)


def test_short_password_is_refused(boss):
    for i, bad in enumerate(("1234567", "a" * 129, unicodedata.normalize("NFD", "비밀번호일곱자"), "비밀번호-1234\ud800", None, 12345678)):
        assert "비밀번호" in error(accounts.add_account, "kim", "김직원", "staff", bad)
        assert "비밀번호" in error(accounts.reset_password, boss.id, bad)
        assert "비밀번호" in error(accounts.change_password, boss.id, PW, bad, "")
        assert error(accounts.login, f"nobody{i}", bad) == WRONG
    accounts.add_account("eight", "김직원", "staff", "12345678")
    accounts.add_account("long", "김직원", "staff", unicodedata.normalize("NFD", "가" * 128))


def test_very_long_input_is_refused_before_normalizing(boss, db, scrypts, monkeypatch):
    """섞인 결합 문자를 NFC로 맞추는 시간은 길이의 제곱으로 늘고, 그동안 다른 스레드도 멈춘다."""
    huge = "a" + "\u0301\u0316" * 50_000
    real, lengths = unicodedata.normalize, []

    def normalize(form, text):
        lengths.append(len(text))
        return real(form, text[:1000])          # 옛 코드에서도 시험이 느려지지 않게
    monkeypatch.setattr(unicodedata, "normalize", normalize)
    short_id, short_pw = error(accounts.add_account, "", "이름", "staff", PW), error(accounts.reset_password, boss.id, "")
    assert error(accounts.add_account, huge, "이름", "staff", PW) == short_id
    assert error(accounts.reset_password, boss.id, huge) == short_pw
    for who in ("boss", "nobody"):
        scrypts.clear()
        assert [error(accounts.login, who, huge) for _ in range(6)] == [WRONG] * 5 + [LOCKED] and len(scrypts) == 5
    scrypts.clear()
    assert error(accounts.login, huge, PW) == WRONG and len(scrypts) == 1
    assert sorted(sql(db, "SELECT login_id, fails FROM login_fails")) == [("boss", 5), ("nobody", 5)]
    assert max(lengths) <= 1000


def test_password_spelling(boss):
    nfc, nfd = (unicodedata.normalize(f, " 한글 비밀번호 Aa ") for f in ("NFC", "NFD"))
    accounts.reset_password(boss.id, nfd)
    token = accounts.login("boss", nfc)
    for other in (nfc.strip(), nfc.lower()):
        assert error(accounts.login, "boss", other) == WRONG
    accounts.change_password(boss.id, nfc, nfd, token)
    accounts.login("boss", nfd)


@pytest.mark.parametrize("bad", ["", "  ", "가" * 51, "김\n직원", "김\x00직원", "김\u2028직원", "김\u202e직원", "김\ud800", None, 3])
def test_bad_name(db, bad):
    assert "이름" in error(accounts.add_account, "kim", bad, "staff", PW)
    assert accounts.add_account("kim", f" {'가' * 50} ", "staff", PW).name == "가" * 50


@pytest.mark.parametrize("bad", ["", "Admin", "root", None, 1, ["admin"]])
def test_bad_role(boss, bad):
    error(accounts.add_account, "kim", "김직원", bad, PW)
    error(accounts.set_role, boss.id, bad)
    assert accounts.list_accounts() == [boss]


@pytest.mark.parametrize("bad", [999, 0, -1, 2**70, None, "1", True, {}])
def test_unknown_account_number(boss, bad):
    for call in (lambda: accounts.set_role(bad, "staff"), lambda: accounts.reset_password(bad, PW),
                 lambda: accounts.change_password(bad, PW, NEW_PW, ""), lambda: accounts.delete_account(bad)):
        assert error(call) == "없는 계정이에요"
    assert accounts.list_accounts() == [boss]


def test_deleted_number_is_not_used_again(boss):
    old = accounts.add_account("kim", "김직원", "staff", PW)
    accounts.delete_account(old.id)
    assert accounts.add_account("lee", "이직원", "staff", PW).id > old.id


def test_deleted_id_cannot_be_made_again(boss, db):
    """변경 기록은 아이디로 거른다. 다시 만들면 앞사람의 기록과 섞인다."""
    kim = accounts.add_account("kim", "김직원", "staff", PW)
    accounts.delete_account(kim.id)
    before = sql(db, "SELECT count(*) FROM audit")
    for login_id in ("kim", " KIM "):
        assert "지운 계정" in error(accounts.add_account, login_id, "김새직원", "staff", PW)
    with accounts.connect(write=True) as con:      # 만든 기록을 적기 전 판에서 만들어 지운 계정
        accounts.record(con, boss, "계정", "계정 지우기", "park")
    before = sql(db, "SELECT count(*) FROM audit")
    assert "지운 계정" in error(accounts.add_account, "park", "박직원", "staff", PW)
    assert accounts.list_accounts() == [boss] and sql(db, "SELECT count(*) FROM audit") == before


# ── 로그인 유지 ──
DAY = 24 * 60 * 60


@pytest.fixture
def kim(boss):
    return accounts.add_account("kim", "김직원", "staff", PW)


def test_kept_login_lasts_seven_days_and_a_restart(boss, kim, db):
    keep, plain = accounts.login("kim", PW, keep=True), accounts.login("kim", PW)
    accounts.prepare()
    now = int(time.time())
    assert accounts.session(keep) == kim and accounts.session(plain) is None
    assert accounts.session(keep, now=at(now + 7 * DAY - 60)) == kim and accounts.session(keep, now=at(now + 7 * DAY + 60)) is None
    assert keep not in str(sql(db, "SELECT * FROM sessions"))      # 해시만 남긴다


def test_admin_login_is_never_kept(boss, kim):
    token, staff = accounts.login("boss", PW, keep=True), accounts.login("kim", PW, keep=True)
    assert not accounts.is_kept(token) and accounts.is_kept(staff)
    assert accounts.session(token, now=at(time.time() + 28860)) is None
    accounts.set_role(kim.id, "admin")      # 관리자가 되면 유지하던 로그인도 끝난다
    assert accounts.session(staff) is None
    accounts.prepare()
    assert accounts.session(token) is None


@pytest.mark.parametrize("end", ["로그아웃", "비밀번호 바꾸기", "재설정", "계정 지우기"])
def test_kept_login_ends_at_once(boss, kim, end):
    here, other = accounts.login("kim", PW, keep=True), accounts.login("kim", PW, keep=True)
    if end == "로그아웃":
        accounts.logout(here)
        assert accounts.session(here) is None
        return
    if end == "비밀번호 바꾸기":
        accounts.change_password(kim.id, PW, NEW_PW, here)
        assert accounts.session(here) == kim and not accounts.is_kept(here)      # 하던 일은 이어서 하고, 유지만 끝난다
        assert accounts.session(here, now=at(time.time() + 28860)) is None
        accounts.prepare()
    else:
        accounts.reset_password(kim.id, NEW_PW) if end == "재설정" else accounts.delete_account(kim.id)
    assert accounts.session(here) is None and accounts.session(other) is None


def test_file_of_the_version_before_is_carried_over(boss, db):
    sql(db, "ALTER TABLE sessions DROP COLUMN keep")
    sql(db, "PRAGMA user_version = 1")
    accounts.prepare()
    accounts.prepare()
    assert accounts.list_accounts() == [boss] and sql(db, "PRAGMA user_version") == [(2,)]
    assert accounts.session(accounts.login("boss", PW)) == boss


# ── 잠금 ──

def test_five_wrong_locks_five_minutes(boss, db, scrypts):
    assert wrong(5) == [WRONG] * 5
    row = sql(db, "SELECT * FROM login_fails")
    scrypts.clear()
    for t in (1000, 1299):
        assert error(accounts.login, "boss", PW, now=at(t)) == LOCKED
    assert not scrypts and sql(db, "SELECT * FROM login_fails") == row
    accounts.login("boss", PW, now=at(1301))


def test_after_the_lock_counting_starts_over(boss):
    wrong(5)
    assert wrong(6, t=1301) == [WRONG] * 5 + [LOCKED]


def test_right_password_and_a_day_reset_the_count(boss, db):
    wrong(4)
    accounts.login("boss", PW, now=at(1001))
    assert wrong(4, t=1002) == [WRONG] * 4
    wrong(1, "other", t=1002)
    assert wrong(5, t=1002 + 86401) == [WRONG] * 5
    assert [r for r, in sql(db, "SELECT login_id FROM login_fails")] == ["boss"]       # 하루 지난 other는 지워짐


def test_unknown_id_looks_the_same(boss, scrypts):
    seen = {}
    for who in ("boss", "nobody"):
        scrypts.clear()
        seen[who] = [(wrong(1, who)[0], len(scrypts)) for _ in range(7)]
    assert seen["boss"] == seen["nobody"] == [(WRONG, i) for i in range(1, 6)] + [(LOCKED, 5)] * 2


@pytest.mark.parametrize("bad", ["a" * 33, "a b", "", "\ud800", None, 5])
def test_impossible_id_is_calculated_but_not_written(boss, db, scrypts, bad):
    scrypts.clear()
    assert wrong(6, bad) == [WRONG] * 6 and len(scrypts) == 6
    assert sql(db, "SELECT * FROM login_fails") == []


def test_fail_list_has_a_limit(boss, db, monkeypatch):
    assert accounts.MAX_FAIL_ROWS == 10_000
    monkeypatch.setattr(accounts, "MAX_FAIL_ROWS", 3)
    for t, who in enumerate(["a", "b", "c", "a", "d", "e"]):       # a는 다시 틀려서 b·c보다 새것
        wrong(1, who, t=1000 + t)
    assert sorted(r for r, in sql(db, "SELECT login_id FROM login_fails")) == ["a", "d", "e"]
    for who in "xyzw":                                              # 같은 초에 틀려도 방금 적은 것이 남는다
        wrong(1, who, t=2000)
    assert sorted(r for r, in sql(db, "SELECT login_id FROM login_fails")) == ["w", "y", "z"]


def test_ten_at_once_count_exactly_five(boss, scrypts):
    scrypts.clear()
    out = together(*[lambda: accounts.login("boss", "틀린-비밀번호")] * 10)
    assert sorted(out) == sorted([WRONG] * 5 + [LOCKED] * 5) and len(scrypts) == 5


def test_one_calculation_at_a_time_without_a_db_lock(boss, db, monkeypatch):
    running, most = [], []

    def watched(*a, **k):
        running.append(1)
        most.append(len(running))
        con = sqlite3.connect(db, timeout=0, isolation_level=None)
        try:
            con.execute("BEGIN IMMEDIATE")          # 누가 쓰기 잠금을 잡고 있으면 여기서 오류
            con.execute("ROLLBACK")
        finally:
            con.close()
        time.sleep(0.02)
        running.pop()
        return real_scrypt(*a, **k)
    kim = accounts.add_account("kim", "김직원", "staff", PW)
    lee = accounts.add_account("lee", "이직원", "staff", PW)
    monkeypatch.setattr(hashlib, "scrypt", watched)
    accounts.login("boss", PW)
    wrong(1)
    accounts.add_account("park", "박직원", "staff", PW)
    accounts.reset_password(kim.id, PW)
    accounts.change_password(lee.id, PW, NEW_PW, "")
    assert len(most) == 6
    # 동시에 부르면 다른 작업이 저장하는 순간과 겹칠 수 있어 여기서는 계산이 겹치는지만 본다
    monkeypatch.setattr(hashlib, "scrypt", lambda *a, **k: (running.append(1), most.append(len(running)), time.sleep(0.02),
                                                            running.pop(), real_scrypt(*a, **k))[-1])
    out = together(lambda: accounts.login("boss", PW), lambda: accounts.login("nobody", PW), lambda: accounts.reset_password(kim.id, PW),
                   lambda: accounts.change_password(lee.id, NEW_PW, PW, ""), lambda: accounts.add_account("choi", "최직원", "staff", PW))
    assert out[1] == WRONG and out[2] is None and out[3] is None
    assert len(most) == 12 and max(most) == 1


def test_wrong_current_password_counts_too(boss):
    token = accounts.login("boss", PW)
    for _ in range(3):
        assert error(accounts.change_password, boss.id, "틀린-비밀번호", NEW_PW, token) == WRONG
    assert wrong(2, t=time.time()) == [WRONG] * 2
    assert error(accounts.change_password, boss.id, PW, NEW_PW, token) == LOCKED
    assert error(accounts.login, "boss", PW) == LOCKED
    accounts.reset_password(boss.id, NEW_PW)            # 재설정하면 잠금도 풀린다
    accounts.login("boss", NEW_PW)


# ── 세션 ──

def test_session_ends_after_eight_hours(boss, db):
    token = accounts.login("boss", PW, now=at(1000))
    assert accounts.session(token, now=at(1000 + 28799)) == boss
    assert accounts.session(token, now=at(1000 + 28801)) is None
    assert len(sql(db, "SELECT * FROM sessions")) == 1          # session은 읽기만
    accounts.login("boss", PW, now=at(1000 + 28801))
    assert len(sql(db, "SELECT * FROM sessions")) == 1          # 만료된 것은 로그인할 때 지워짐


@pytest.mark.parametrize("bad", ["", "없는-토큰", "\ud800", None, 3])
def test_unknown_token(boss, bad):
    accounts.logout(bad)
    assert accounts.session(bad) is None


def test_logout_ends_only_that_session(boss):
    one, two = accounts.login("boss", PW), accounts.login("boss", PW)
    accounts.logout(one)
    assert accounts.session(one) is None and accounts.session(two) == boss


def test_role_change_is_seen_by_open_session(boss):
    kim = accounts.add_account("kim", "김직원", "admin", PW)
    token = accounts.login("kim", PW)
    accounts.set_role(kim.id, "staff")
    assert accounts.session(token).role == "staff"


def test_deleted_account_and_reset_end_sessions(boss):
    kim = accounts.add_account("kim", "김직원", "staff", PW)
    mine, tokens = accounts.login("boss", PW), [accounts.login("kim", PW) for _ in range(2)]
    accounts.reset_password(kim.id, NEW_PW)
    assert [accounts.session(t) for t in tokens] == [None, None]
    assert error(accounts.login, "kim", PW) == WRONG
    token = accounts.login("kim", NEW_PW)
    accounts.delete_account(kim.id)
    assert accounts.session(token) is None and accounts.session(mine) == boss
    assert error(accounts.login, "kim", NEW_PW) == WRONG


def test_change_password_keeps_only_this_session(boss):
    accounts.add_account("kim", "김직원", "staff", PW)
    keep, other, kim = accounts.login("boss", PW), accounts.login("boss", PW), accounts.login("kim", PW)
    accounts.change_password(boss.id, PW, NEW_PW, keep)
    assert accounts.session(keep) == boss and accounts.session(other) is None and accounts.session(kim)
    accounts.login("boss", NEW_PW)
    assert error(accounts.login, "boss", PW) == WRONG


@pytest.mark.parametrize("change", ["UPDATE accounts SET pw_hash = x'00'", "DELETE FROM accounts WHERE login_id = 'kim'"])
def test_password_reset_during_login_gives_no_session(boss, db, monkeypatch, change):
    """옛 비밀번호를 계산하는 사이에 재설정·삭제되면 옛 비밀번호로는 들어올 수 없다."""
    kim = accounts.add_account("kim", "김직원", "staff", PW)
    monkeypatch.setattr(hashlib, "scrypt", lambda *a, **k: (sql(db, change), real_scrypt(*a, **k))[1])
    assert error(accounts.login, "kim", PW) == WRONG
    assert sql(db, "SELECT * FROM sessions") == []
    monkeypatch.setattr(hashlib, "scrypt", real_scrypt)
    if "UPDATE" in change:
        accounts.reset_password(kim.id, PW)
        monkeypatch.setattr(hashlib, "scrypt", lambda *a, **k: (sql(db, change), real_scrypt(*a, **k))[1])
        assert error(accounts.change_password, kim.id, PW, NEW_PW, "") == WRONG
        assert sql(db, "SELECT pw_hash FROM accounts WHERE id = ?", kim.id) == [(b"\0",)]


# ── 마지막 관리자 ──

def test_last_admin_stays(boss):
    kim = accounts.add_account("kim", "김직원", "staff", PW)
    for call in (lambda: accounts.delete_account(boss.id), lambda: accounts.set_role(boss.id, "staff")):
        assert "마지막 관리자" in error(call)
    accounts.set_role(boss.id, "admin")
    assert accounts.list_accounts() == [boss, kim]


def test_two_admins_demoting_each_other_leaves_one(boss):
    kim = accounts.add_account("kim", "김관리", "admin", PW)
    out = together(lambda: accounts.set_role(kim.id, "staff"), lambda: accounts.set_role(boss.id, "staff"))
    assert out.count(None) == 1
    assert [a.role for a in accounts.list_accounts()].count("admin") == 1


# ── 새지 않게 ──

def test_real_cost_and_own_salt(boss, db, monkeypatch, scrypts):
    assert REAL_COST == {"n": 2**14, "r": 8, "p": 5}
    monkeypatch.setattr(accounts, "SCRYPT", REAL_COST)
    accounts.add_account("kim", "김직원", "staff", PW)
    assert {k: scrypts[-1][k] for k in "nrp"} == {"n": 2**14, "r": 8, "p": 5}
    accounts.add_account("lee", "이직원", "staff", PW)
    rows = sql(db, "SELECT salt, pw_hash FROM accounts WHERE login_id <> 'boss'")
    assert len({s for s, _ in rows}) == len({h for _, h in rows}) == 2 and all(len(s) == 16 for s, _ in rows)


def test_password_is_not_stored(boss, db):
    token = accounts.login("boss", PW)
    accounts.change_password(boss.id, PW, NEW_PW, token)
    data = db.read_bytes()
    assert "김관리".encode() in data
    assert not [s for s in (PW, NEW_PW, token) if s.encode() in data]


def test_secrets_are_not_in_errors_logs_or_repr(boss, db, caplog):
    caplog.set_level(0)
    token = accounts.login("boss", PW)
    salt, pw_hash = sql(db, "SELECT salt, pw_hash FROM accounts")[0]
    bad = "비밀값-12345678\ud800"
    calls = [lambda: accounts.add_account("boss", "이름", "staff", PW), lambda: accounts.add_account("kim", "이름", "staff", bad),
             lambda: accounts.add_account("비밀값\ud800", "이름", "staff", PW), lambda: accounts.add_account("kim", bad, "staff", PW),
             lambda: accounts.add_account("kim", "이름", bad, PW), lambda: accounts.login("boss", bad), lambda: accounts.login(bad, PW),
             lambda: accounts.reset_password(boss.id, bad), lambda: accounts.change_password(boss.id, bad, NEW_PW, token),
             lambda: accounts.change_password(boss.id, PW, bad, token), lambda: accounts.set_role(boss.id, bad),
             lambda: accounts.delete_account(boss.id), lambda: accounts.login("boss", "x"), lambda: accounts.login("boss", "x"),
             lambda: accounts.login("boss", "x"), lambda: accounts.login("boss", PW)]
    said = [caplog.text, repr(accounts.session(token)), repr(accounts.list_accounts())]
    for call in calls:
        with pytest.raises(ValueError) as e:
            call()
        assert type(e.value) is ValueError
        todo = [e.value]
        while todo:
            err = todo.pop()
            said.append(f"{err} {err!r} {vars(err)}")
            todo += [x for x in (err.__cause__, err.__context__) if x]
    text = " ".join([*said, caplog.text])
    assert LOCKED in text
    token_hash, = sql(db, "SELECT token_hash FROM sessions")[0]
    for secret in (PW, NEW_PW, "비밀값", token, token_hash, repr(salt)[2:-1], salt.hex(), repr(pw_hash)[2:-1], pw_hash.hex()):
        assert secret not in text


# ── 자리 ──

def test_file_is_next_to_the_custom_forms(place, monkeypatch):
    assert accounts.db_path() == place
    before = sorted(ROOT.glob("사무소.db*"))      # 이 PC에서 프로그램을 켠 적이 있으면 진짜 파일이 있다
    accounts.prepare()
    assert place.exists() and sorted(ROOT.glob("사무소.db*")) == before
    monkeypatch.delenv("BD_CUSTOM")
    assert accounts.db_path() == ROOT / "사무소.db"
