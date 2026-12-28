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


def audit_list(kind: str = "", account: str = "", start: str = "", end: str = "", before_id: int = 0, limit: int = 100) -> list[dict]:
    """새것부터. account: 아이디, start·end: 이 PC 시각의 날짜(YYYY-MM-DD, 그날을 포함), before_id: 이 번호보다 앞의 것만(이어 보기)."""
    where = [(sql, value) for sql, value in (("kind = ?", kind), ("login_id = ?", account), ("substr(at, 1, 10) >= ?", start),
                                             ("substr(at, 1, 10) <= ?", end), ("id < ?", before_id)) if value]
    with connect() as db:
        found = db.execute(f"SELECT * FROM audit WHERE {' AND '.join([sql for sql, _ in where] or ['1'])} ORDER BY id DESC LIMIT ?",
                           (*[value for _, value in where], limit))
        names = [c[0] for c in found.description]
        return [dict(zip(names, row)) for row in found]


def people() -> list[dict]:
    """기록에 있는 사람들(지운 계정 포함). 이름은 마지막 기록의 것이다(SQLite는 max가 있는 줄의 name을 준다)."""
    with connect() as db:
        return [{"login_id": login_id, "name": name} for login_id, name, _ in db.execute(
            "SELECT login_id, name, max(id) FROM audit GROUP BY login_id ORDER BY name, login_id")]
