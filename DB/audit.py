"""변경 기록(FEAT-037): 누가 무엇을 언제 바꿨는지. 계정을 바꾼 기록은 accounts가 같은 트랜잭션에서 바로 적는다."""
from contextlib import contextmanager
from typing import Iterator

from DB.accounts import Account, _check_admin, connect, record


@contextmanager
def logged(who: Account, kind: str, action: str, target: str, before: str = "", after: str = "", result_id: str | None = None,
           admin: bool = False) -> Iterator[None]:
    """기록을 먼저 넣고 안의 일을 한 뒤 저장한다. 기록을 못 넣으면 안의 일을 하지 않고, 안에서 예외가 나면 기록도 없던 일이 된다.
    admin: 관리자만 하는 일. 권한을 확인하고 저장하는 사이에 지워졌거나 직원이 됐으면 하지 않는다.
    안에서 accounts의 저장 함수를 부르지 않는다(연결이 둘이면 서로 기다린다)."""
    with connect(write=True) as db:
        if admin:
            who = _check_admin(db, who.id)
        record(db, who, kind, action, target, before, after, result_id)
        yield


def _where(kind, account, start, end, before_id, account_id):
    where = [(sql, value) for sql, value in (("kind = ?", kind), ("login_id = ?", account), ("substr(at, 1, 10) >= ?", start),
                                             ("substr(at, 1, 10) <= ?", end), ("id < ?", before_id), ("account_id = ?", account_id)) if value]
    return " AND ".join([sql for sql, _ in where] or ["1"]), [value for _, value in where]


def _rows(found) -> list[dict]:
    names = [c[0] for c in found.description]
    return [dict(zip(names, row)) for row in found]


def audit_list(kind: str = "", account: str = "", start: str = "", end: str = "", before_id: int = 0, limit: int = 100, account_id: int = 0) -> list[dict]:
    """새것부터. account: 아이디, start·end: 이 PC 시각의 날짜(YYYY-MM-DD, 그날을 포함), before_id: 이 번호보다 앞의 것만(이어 보기),
    account_id: 그 계정이 한 것만(직원이 볼 때. 지운 계정과 아이디가 같아도 섞이지 않는다)."""
    where, values = _where(kind, account, start, end, before_id, account_id)
    with connect() as db:
        return _rows(db.execute(f"SELECT * FROM audit WHERE {where} ORDER BY id DESC LIMIT ?", (*values, limit)))


def audit_count(kind: str = "", account: str = "", start: str = "", end: str = "", account_id: int = 0) -> int:
    where, values = _where(kind, account, start, end, 0, account_id)
    with connect() as db:
        return db.execute(f"SELECT count(*) FROM audit WHERE {where}", values).fetchone()[0]


def audit_row(id: int) -> dict | None:
    with connect() as db:
        return next(iter(_rows(db.execute("SELECT * FROM audit WHERE id = ?", (id,)))), None)


def first_account(result_id: str) -> int | None:
    """이 결과를 처음 바꾼 계정. 결과는 읽은 사람만 바꿀 수 있으므로 주인이다."""
    with connect() as db:
        row = db.execute("SELECT account_id FROM audit WHERE result_id = ? AND kind = '결과 값' ORDER BY id LIMIT 1", (result_id,)).fetchone()
        return row and row[0]


def people() -> list[dict]:
    """기록에 있는 사람들(지운 계정 포함). 이름은 마지막 기록의 것이다(SQLite는 max가 있는 줄의 name을 준다)."""
    with connect() as db:
        return [{"login_id": login_id, "name": name} for login_id, name, _ in db.execute(
            "SELECT login_id, name, max(id) FROM audit GROUP BY login_id ORDER BY name, login_id")]
