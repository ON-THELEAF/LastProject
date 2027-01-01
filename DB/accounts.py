"""계정·세션 저장(FEAT-035): 양식 파일 옆의 사무소.db. 비밀번호와 토큰은 되돌릴 수 없는 값만 적는다."""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime
from typing import NamedTuple

from DB.storage import custom_path

SCRYPT = {"n": 2**14, "r": 8, "p": 5}      # 1번에 약 0.2초, 메모리 16MB
MAX_FAILS = 5
LOCK_SECONDS = 5 * 60
SESSION_SECONDS = 8 * 60 * 60
KEEP_SECONDS = 7 * 24 * 60 * 60      # [로그인 유지]를 켠 직원
FAIL_KEEP_SECONDS = 24 * 60 * 60
MAX_FAIL_ROWS = 10_000      # 한 줄을 밀어내는 데 약 36분 걸려 잠금(5분)을 푸는 지름길이 되지 않는다
MAX_INPUT = 1000      # NFC로 맞추는 시간이 길이의 제곱으로 늘 수 있어, 더 긴 입력은 맞추기 전에 거절한다
WRONG = "아이디나 비밀번호가 맞지 않아요. 5번 틀리면 5분 동안 로그인할 수 없어요"
LOCKED = "5번 틀려서 5분 동안 로그인할 수 없어요"
VERSION = 2
SCHEMA = f"""
BEGIN;
CREATE TABLE accounts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,          -- 지운 번호를 다시 쓰지 않는다(업로드 폴더와 기록이 섞이지 않게)
  login_id TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('admin','staff')),
  salt BLOB NOT NULL, pw_hash BLOB NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE sessions (
  token_hash TEXT PRIMARY KEY,                   -- 토큰의 sha256. 원래 토큰은 저장하지 않는다
  account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, expires_at INTEGER NOT NULL,
  keep INTEGER NOT NULL DEFAULT 0);              -- 1: [로그인 유지]. 프로그램을 다시 켜도 남는다
CREATE TABLE login_fails (                       -- 없는 아이디도 똑같이 센다
  login_id TEXT PRIMARY KEY, fails INTEGER NOT NULL, locked_until INTEGER NOT NULL DEFAULT 0, at INTEGER NOT NULL);
CREATE TABLE audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL,
  account_id INTEGER, login_id TEXT NOT NULL, name TEXT NOT NULL,   -- 계정을 지워도 남게 글자로 적는다
  kind TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL,
  before TEXT NOT NULL DEFAULT '', after TEXT NOT NULL DEFAULT '', result_id TEXT);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT, '변경 기록은 고칠 수 없어요'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT, '변경 기록은 지울 수 없어요'); END;
PRAGMA user_version = {VERSION};
COMMIT;
"""
PARTS = {"accounts", "sessions", "login_fails", "audit", "audit_no_update", "audit_no_delete"}
_lock = threading.RLock()      # 비밀번호 계산은 한 번에 하나만. 로그인은 잠금 확인부터 횟수 적기까지 이 안에서 한다


class Account(NamedTuple):
    id: int
    login_id: str
    name: str
    role: str      # 'admin' | 'staff'


PC_COMMAND = Account(None, "서버 PC 명령", "서버 PC 명령", "admin")      # 계정 없이 이 PC에서 바꾼 기록의 이름. 아이디에는 빈칸을 못 써서 겹치지 않는다
ROLES = {"admin": "관리자", "staff": "직원"}


def db_path():
    return custom_path().with_name("사무소.db")


@contextmanager
def connect(write=False):
    """열고 닫는 연결 하나. 파일이 없으면 새로 만들지 않고 오류. write=True면 끝날 때 저장, 예외면 되돌린다."""
    db = sqlite3.connect(f"{db_path().absolute().as_uri()}?mode=rw", uri=True, timeout=10, isolation_level=None)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA recursive_triggers=ON")      # 꺼져 있으면 REPLACE가 삭제 트리거를 건너뛰고 변경 기록을 바꾼다
        db.execute("BEGIN IMMEDIATE" if write else "PRAGMA query_only=ON")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def prepare():
    """프로그램을 켤 때 한 번: 파일이 아예 없으면 만들고, 있으면 멀쩡한지 확인하고, 유지하지 않는 세션을 지운다."""
    path = db_path()
    try:
        if not path.exists():
            _create(path)
        with connect() as db:
            good = _is_good(db)
        if good:
            with connect(write=True) as db:
                if db.execute("PRAGMA user_version").fetchone()[0] == 1:      # 로그인 유지가 없던 파일
                    db.execute("ALTER TABLE sessions ADD COLUMN keep INTEGER NOT NULL DEFAULT 0")
                    db.execute(f"PRAGMA user_version = {VERSION}")
                db.execute("DELETE FROM sessions WHERE keep = 0")
    except (OSError, sqlite3.Error, UnicodeDecodeError) as err:      # UnicodeDecodeError: 깨진 글자가 섞인 SQLite 오류 문구
        raise ValueError(f"{path.name} 파일을 쓸 수 없어요 — 다른 프로그램이 쓰고 있거나 파일이 깨졌는지 확인하세요") from err
    if not good:
        raise ValueError(f"{path.name} 파일이 깨졌거나 이 프로그램에 맞지 않아요 — 백업해 둔 파일로 바꾼 뒤 다시 켜세요")


def _create(path):
    """옆에서 다 만든 뒤 이름을 바꾼다(도중에 꺼져도 반쪽짜리 파일이 남지 않게)."""
    journal = path.with_name(path.name + "-journal")
    # SQLite가 이 기록을 새 파일에 되돌려 써서 망가뜨린다. 그사이 다른 창이 만든 파일의 기록이면 괜찮다
    if journal.exists() and not path.exists():
        raise ValueError(f"{path.name} 파일은 없고 {journal.name} 파일만 있어요 — {path.name} 파일을 제자리에 돌려놓은 뒤 다시 켜세요")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.new")      # 동시에 켠 다른 창과 섞이지 않게
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    try:
        db.execute("PRAGMA journal_mode=OFF")      # 도중에 꺼지면 통째로 버리는 파일이다
        db.executescript(SCHEMA)
    finally:
        db.close()
    try:
        os.rename(tmp, path)      # os.replace와 달리 Windows에서는 있는 파일을 덮어쓰지 않는다
    except FileExistsError:      # 그사이 다른 창이 만들었으면 그것을 쓴다
        tmp.unlink()


def _is_good(db):
    def one(query):
        return db.execute(query).fetchone()
    return (one("PRAGMA user_version")[0] in (1, VERSION)
            and PARTS <= {name for name, in db.execute("SELECT name FROM sqlite_master")}
            and one("PRAGMA quick_check")[0] == "ok"
            # 계정을 만든 적이 있는데 0개면 누가 지운 파일이다. 처음 켠 것으로 보면 아무나 관리자가 된다
            and bool(one("SELECT 1 FROM accounts") or not one("SELECT 1 FROM sqlite_sequence WHERE name='accounts'")))


def _login_id(value):
    if isinstance(value, str) and len(value) <= MAX_INPUT:
        value = unicodedata.normalize("NFC", unicodedata.normalize("NFC", value.strip()).lower())
        if re.fullmatch(r"[\w.-]{1,32}", value):
            return value
    raise ValueError("아이디는 1~32자로, 글자·숫자와 . _ - 만 쓸 수 있어요")


def _has(text, *categories):
    return any(unicodedata.category(c) in categories for c in text)


def _name(value):
    value = value.strip() if isinstance(value, str) else ""
    if not 1 <= len(value) <= 50 or _has(value, "Cc", "Cf", "Cs", "Zl", "Zp"):
        raise ValueError("이름은 1~50자로, 줄바꿈 없이 쓰세요")
    return value


def _role(value):
    if value not in ("admin", "staff"):
        raise ValueError("역할은 관리자나 직원 중 하나여야 해요")
    return value


def _password(value):
    value = unicodedata.normalize("NFC", value) if isinstance(value, str) and len(value) <= MAX_INPUT else ""
    if not 8 <= len(value) <= 128 or _has(value, "Cs"):      # Cs: 글자로 저장할 수 없는 반쪽 문자
        raise ValueError("비밀번호는 8~128자로 쓰세요")
    return value.encode("utf-8")


def _hash(password, salt):
    with _lock:
        return hashlib.scrypt(password, salt=salt, **SCRYPT)


def _salted(password):
    salt = secrets.token_bytes(16)
    return salt, _hash(password, salt)


def _token_hash(token):
    return hashlib.sha256(str(token).encode("utf-8", "surrogatepass")).hexdigest()


def _account(db, account_id):
    row = type(account_id) is int and 0 < account_id < 2**63 and db.execute(
        "SELECT id, login_id, name, role FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if not row:
        raise ValueError("없는 계정이에요")
    return Account(*row)


def record(db, who, kind, action, target, before="", after="", result_id=None):
    """변경 기록 한 줄. 바꾸는 일과 같은 트랜잭션(db)에서 적어, 둘 다 남거나 둘 다 남지 않게 한다. 비밀번호와 문서의 값은 넘기지 않는다."""
    db.execute("INSERT INTO audit (at, account_id, login_id, name, kind, action, target, before, after, result_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
               (datetime.now().isoformat(timespec="seconds"), who.id, who.login_id, who.name, kind, action, target, before, after, result_id))


def _check_admin(db, by):
    """by: 이 일을 시킨 계정 번호 → 기록에 적을 사람. 권한을 확인하고 저장하는 사이에 지워졌거나 직원이 됐으면 하지 않는다. None이면 프로그램이 직접 부른 것."""
    if by is None:
        return PC_COMMAND
    row = db.execute("SELECT id, login_id, name, role FROM accounts WHERE id = ? AND role = 'admin'", (by,)).fetchone()
    if not row:
        raise ValueError("관리자만 할 수 있어요")
    return Account(*row)


def _keep_an_admin(db):
    if not db.execute("SELECT 1 FROM accounts WHERE role = 'admin'").fetchone():
        raise ValueError("마지막 관리자는 지우거나 직원으로 바꿀 수 없어요")


def has_accounts():
    with connect() as db:
        return db.execute("SELECT 1 FROM accounts").fetchone() is not None


def list_accounts():
    with connect() as db:
        return [Account(*row) for row in db.execute("SELECT id, login_id, name, role FROM accounts ORDER BY id")]


def created() -> dict[int, str]:
    """계정 번호 → 만든 때."""
    with connect() as db:
        return dict(db.execute("SELECT id, created_at FROM accounts"))


def add_account(login_id, name, role, password, first=False, by=None):
    """first=True: 계정이 0개일 때만 첫 관리자를 만든다."""
    login_id, name, role, password = _login_id(login_id), _name(name), _role(role), _password(password)
    if first and role != "admin":
        raise ValueError("첫 계정은 관리자여야 해요")
    salt, pw_hash = _salted(password)
    with connect(write=True) as db:
        who = _check_admin(db, by)
        if first and db.execute("SELECT 1 FROM accounts").fetchone():
            raise ValueError("이미 계정이 있어요 — 로그인하세요")
        if db.execute("SELECT 1 FROM accounts WHERE login_id = ?", (login_id,)).fetchone():
            raise ValueError("이미 있는 아이디예요")
        # 변경 기록은 아이디로 거른다: 다시 만들면 앞사람의 기록과 섞인다. 기록은 지울 수 없어 늘 남아 있다
        if db.execute("SELECT 1 FROM audit WHERE kind = '계정' AND action IN ('계정 만들기', '계정 지우기') AND target = ?", (login_id,)).fetchone():
            raise ValueError("지운 계정이 쓰던 아이디예요 — 다른 아이디로 만드세요")
        made = db.execute("INSERT INTO accounts (login_id, name, role, salt, pw_hash, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                          (login_id, name, role, salt, pw_hash, datetime.now().isoformat(timespec="seconds")))
        account = Account(made.lastrowid, login_id, name, role)
        record(db, account if first else who, "계정", "계정 만들기", login_id, after=ROLES[role])
        return account


def set_role(account_id, role, by=None):
    role = _role(role)
    with connect(write=True) as db:
        who, old = _check_admin(db, by), _account(db, account_id)
        if old.role == role:      # 바뀐 것이 없으면 기록하지 않는다
            return
        record(db, who, "계정", "역할 바꾸기", old.login_id, ROLES[old.role], ROLES[role])
        db.execute("UPDATE accounts SET role = ? WHERE id = ?", (role, account_id))
        if role == "admin":      # 관리자의 로그인은 유지하지 않는다
            db.execute("DELETE FROM sessions WHERE account_id = ? AND keep = 1", (account_id,))
        _keep_an_admin(db)


def reset_password(account_id, password, by=None, command=False):
    """관리자가 새 비밀번호를 정한다. 그 계정의 세션을 모두 끊고 잠금을 푼다. command: 재설정 명령이 불렀다(누가 쳤는지 몰라 사람 이름으로 적지 않는다)."""
    password = _password(password)
    with connect() as db:
        _account(db, account_id)
    salt, pw_hash = _salted(password)
    with connect(write=True) as db:
        who, login_id = _check_admin(db, by), _account(db, account_id).login_id
        record(db, PC_COMMAND if command else who, "계정", "비밀번호 재설정", login_id)
        db.execute("UPDATE accounts SET salt = ?, pw_hash = ? WHERE id = ?", (salt, pw_hash, account_id))
        db.execute("DELETE FROM sessions WHERE account_id = ?", (account_id,))
        db.execute("DELETE FROM login_fails WHERE login_id = ?", (login_id,))


def change_password(account_id, old, new, keep_token):
    """본인이 바꾼다. 지금 비밀번호를 틀리면 로그인과 같은 횟수로 센다. keep_token의 세션만 남기고, 그 세션의 로그인 유지도 끝낸다."""
    new = _password(new)
    with connect() as db:
        login_id = _account(db, account_id).login_id
    with _lock:
        _, old_hash = _check_password(login_id, old, int(time.time()))
        salt, pw_hash = _salted(new)
        with connect(write=True) as db:
            if not db.execute("UPDATE accounts SET salt = ?, pw_hash = ? WHERE id = ? AND pw_hash = ?",
                              (salt, pw_hash, account_id, old_hash)).rowcount:      # 계산하는 사이에 재설정됨
                raise ValueError(WRONG)
            record(db, _account(db, account_id), "계정", "비밀번호 바꾸기", login_id)
            db.execute("DELETE FROM sessions WHERE account_id = ? AND token_hash <> ?", (account_id, _token_hash(keep_token)))
            db.execute("UPDATE sessions SET keep = 0, expires_at = min(expires_at, ?) WHERE account_id = ?", (int(time.time()) + SESSION_SECONDS, account_id))
            db.execute("DELETE FROM login_fails WHERE login_id = ?", (login_id,))


def delete_account(account_id, by=None):
    with connect(write=True) as db:
        who, old = _check_admin(db, by), _account(db, account_id)
        record(db, who, "계정", "계정 지우기", old.login_id, before=ROLES[old.role])
        db.execute("DELETE FROM accounts WHERE id = ?", (account_id,))      # 세션도 함께 지워진다(CASCADE)
        _keep_an_admin(db)


def _check_password(login_id, password, at):
    """맞으면 (계정 번호, 저장된 해시), 틀림·잠김은 ValueError. _lock을 잡고 부른다. login_id가 None이면 있을 수 없는 아이디.
    없는 아이디도 똑같이 계산하고 세어, 문구나 걸린 시간으로 계정이 있는지 알 수 없게 한다."""
    try:
        password = _password(password)
    except ValueError:
        password = b""      # 규칙에 맞지 않으면 맞을 수 없다. 그래도 똑같이 계산하고 센다
    with connect() as db:
        if db.execute("SELECT 1 FROM login_fails WHERE login_id = ? AND locked_until > ?", (login_id, at)).fetchone():
            raise ValueError(LOCKED)
        found = db.execute("SELECT id, salt, pw_hash FROM accounts WHERE login_id = ?", (login_id,)).fetchone()
    account_id, salt, pw_hash = found or (None, bytes(16), bytes(64))
    if hmac.compare_digest(_hash(password, salt), pw_hash) and found:
        return account_id, pw_hash
    if login_id is not None:
        _count_fail(login_id, at)
    raise ValueError(WRONG)


def _count_fail(login_id, at):
    with connect(write=True) as db:
        _forget_old_fails(db, at)
        row = db.execute("SELECT fails FROM login_fails WHERE login_id = ?", (login_id,)).fetchone()
        fails = row[0] + 1 if row else 1
        # REPLACE는 rowid를 새로 매겨, 같은 초에 틀린 줄이 많아도 방금 적은 줄이 가장 새것이 된다
        db.execute("REPLACE INTO login_fails (login_id, fails, locked_until, at) VALUES (?, ?, ?, ?)",
                   (login_id, fails, at + LOCK_SECONDS if fails >= MAX_FAILS else 0, at))
        db.execute("DELETE FROM login_fails WHERE rowid IN (SELECT rowid FROM login_fails ORDER BY at DESC, rowid DESC LIMIT -1 OFFSET ?)",
                   (MAX_FAIL_ROWS,))


def _forget_old_fails(db, at):
    """하루 지난 것과 잠금이 끝난 것은 0번부터 다시 센다."""
    db.execute("DELETE FROM login_fails WHERE at <= ? OR (locked_until > 0 AND locked_until <= ?)", (at - FAIL_KEEP_SECONDS, at))


def login(login_id, password, now=time.time, keep=False):
    """맞으면 새 세션의 토큰. 틀림·잠김은 ValueError. keep: 7일 동안 유지한다(관리자는 켜도 8시간)."""
    try:
        login_id = _login_id(login_id)
    except ValueError:
        login_id = None
    with _lock:
        at = int(now())
        account_id, pw_hash = _check_password(login_id, password, at)
        token = secrets.token_urlsafe(32)
        with connect(write=True) as db:
            _forget_old_fails(db, at)
            db.execute("DELETE FROM login_fails WHERE login_id = ?", (login_id,))
            db.execute("DELETE FROM sessions WHERE expires_at <= ?", (at,))
            if not db.execute("INSERT INTO sessions SELECT ?, id, iif(k, ?, ?), k FROM (SELECT id, ? AND role = 'staff' AS k FROM accounts WHERE id = ? AND pw_hash = ?)",
                              (_token_hash(token), at + KEEP_SECONDS, at + SESSION_SECONDS, keep is True, account_id, pw_hash)).rowcount:
                raise ValueError(WRONG)      # 계산하는 사이에 비밀번호가 재설정되거나 계정이 지워짐
    return token


def session(token, now=time.time):
    """토큰의 계정. 없거나 기한(8시간, 유지하면 7일)이 지났으면 None."""
    with connect() as db:
        row = db.execute("SELECT a.id, a.login_id, a.name, a.role FROM sessions s JOIN accounts a ON a.id = s.account_id "
                         "WHERE s.token_hash = ? AND s.expires_at > ?", (_token_hash(token), now())).fetchone()
    return Account(*row) if row else None


def is_kept(token):
    with connect() as db:
        return db.execute("SELECT 1 FROM sessions WHERE token_hash = ? AND keep = 1", (_token_hash(token),)).fetchone() is not None


def has_session(account_id, now=time.time):
    """이 계정으로 로그인해 있는 창이 하나라도 있는지."""
    with connect() as db:
        return db.execute("SELECT 1 FROM sessions WHERE account_id = ? AND expires_at > ?", (account_id, now())).fetchone() is not None


def logout(token):
    with connect(write=True) as db:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
