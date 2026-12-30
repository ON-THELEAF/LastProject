"""양식·계정 변경 기록(FEAT-037). 비밀번호와 이름은 모두 가짜이고 DB와 양식은 tmp_path에만 만든다."""
import contextlib
import json
import sqlite3
from pathlib import Path

import pytest

import web_api
from conftest import ME, make_docx
from DB import accounts, audit, storage
from service import DesktopService
from test_account_web import NEW, half_sent, run, staff  # noqa: F401
from test_accounts import PW, NEW_PW, boss, db, error, place, sql  # noqa: F401
from test_browser_save import PASSWORD, site  # noqa: F401
from test_form_register import BOX, SIGN, TITLE, field
from test_login_web import ask, empty  # noqa: F401

FIELDS = [field(" 성명 ", box=BOX), field("생년월일", kind="date")]


def rows(n=None):
    """새것부터 (아이디, 종류, 한 일, 대상, 전, 후)."""
    return [tuple(r[k] for k in ("login_id", "kind", "action", "target", "before", "after")) for r in audit.audit_list()][:n]


def block(path):
    """기록을 넣지 못하는 DB."""
    sql(path, "CREATE TRIGGER no_insert BEFORE INSERT ON audit BEGIN SELECT RAISE(ABORT, 'x'); END")


@pytest.fixture
def words(site, monkeypatch):  # noqa: F811
    """워드 양식 폴더와, 그 폴더에 올린 파일을 넣는 함수."""
    folder = site.root / "양식"
    monkeypatch.setenv("BD_FORMS", str(folder))
    data = make_docx(["본문 비밀"], site.root / "x").read_bytes()
    return folder, lambda name="계약.docx": ask(site, "add_template", path=site.api.save_upload("b", name, data))[1]


@pytest.fixture
def commit_fails(monkeypatch):
    """기록 넣기까지는 되고 저장(commit)에서 실패하는 DB(디스크가 가득 참 등)."""
    class Full(sqlite3.Connection):
        def commit(self):
            if self.in_transaction:      # 읽기만 하는 연결은 그대로
                meanwhile()
                raise sqlite3.OperationalError("database or disk is full")
    real, meanwhile = sqlite3.connect, lambda: None

    def start(just_before=lambda: None):
        nonlocal meanwhile
        meanwhile = just_before
        monkeypatch.setattr(accounts.sqlite3, "connect", lambda *a, **k: real(*a, factory=Full, **k) if k.get("uri") else real(*a, **k))
    yield start


# ── 기록 자체 ──
def test_rows_cannot_be_changed_or_deleted(db):  # noqa: F811
    with audit.logged(ME, "양식", "읽기 양식 등록", "위임장"):
        pass
    before = audit.audit_list()
    for query in ("UPDATE audit SET name = '바꿈'", "DELETE FROM audit"):
        with pytest.raises(sqlite3.IntegrityError):
            sql(db, query)
    assert audit.audit_list() == before and len(before) == 1


def test_failed_change_leaves_no_row(db):  # noqa: F811
    with pytest.raises(KeyError), audit.logged(ME, "양식", "읽기 양식 등록", "위임장"):
        raise KeyError
    assert audit.audit_list() == []


def test_unwritable_log_stops_the_change(db, boss):  # noqa: F811
    storage.save_custom_type("시험 양식", ["성명"])
    block(db)
    before = storage.custom_path().read_bytes()
    api = web_api.Api(DesktopService.__new__(DesktopService))
    for change in (lambda: api.delete_form("시험 양식"), lambda: api.register_form("위임장", FIELDS, TITLE)):
        with pytest.raises(sqlite3.Error):
            change()
    assert storage.custom_path().read_bytes() == before


def test_rows_stay_after_the_account_is_deleted(db, boss):  # noqa: F811
    kim = accounts.add_account("kim", "김둘째", "admin", PW, by=boss.id)
    accounts.set_role(boss.id, "staff", by=kim.id)
    accounts.set_role(boss.id, "admin", by=kim.id)
    accounts.delete_account(kim.id, by=boss.id)
    mine = [r for r in audit.audit_list() if r["login_id"] == "kim"]
    assert [(r["account_id"], r["name"], r["target"], r["before"], r["after"]) for r in mine] == [
        (kim.id, "김둘째", "boss", "직원", "관리자"), (kim.id, "김둘째", "boss", "관리자", "직원")]


def test_list_filters_and_pages(db):  # noqa: F811
    for i, (day, kind, who) in enumerate([("01T00:00:00", "양식", "a"), ("02T23:59:59", "양식", "b"), ("03T00:00:00", "계정", "a")], 1):
        sql(db, "INSERT INTO audit (at, login_id, name, kind, action, target, result_id) VALUES (?,?,'이름',?,'일',?,'r')", f"2026-12-{day}", who, kind, str(i))

    def ids(**k):
        return [r["id"] for r in audit.audit_list(**k)]
    assert ids() == [3, 2, 1] and ids(limit=2) == [3, 2] and ids(before_id=2) == [1]
    assert ids(kind="양식") == [2, 1] and ids(account="a") == [3, 1] and ids(kind="양식", account="a") == [1]
    assert ids(end="2026-12-02") == [2, 1] and ids(start="2026-12-02") == [3, 2] and ids(start="2026-12-02", end="2026-12-02") == [2]
    assert audit.audit_list(limit=1) == [{"id": 3, "at": "2026-12-03T00:00:00", "account_id": None, "login_id": "a", "name": "이름", "kind": "계정",
                                          "action": "일", "target": "3", "before": "", "after": "", "result_id": "r"}]


# ── 양식 ──
def test_form_rows_have_no_printed_text(site):  # noqa: F811
    anchors = [*TITLE, SIGN]
    assert "ok" in ask(site, "register_form", name=" 위임장 ", fields=FIELDS, anchors=anchors, remove=[])[1]
    assert ask(site, "delete_form", name="위임장")[1] == {"ok": None}
    told = "칸 2개, 상자 1개: 성명, 생년월일"
    assert rows(2) == [("admin", "양식", "읽기 양식 삭제", "위임장", told, ""), ("admin", "양식", "읽기 양식 등록", "위임장", "", told)]
    data = accounts.db_path().read_bytes()
    assert "생년월일".encode() in data
    assert not [t for t in ("(서명 또는 인)", "위임 사유", "제출처", "유의사항") if t.encode() in data]


def test_refused_form_change_leaves_no_row(site, words):  # noqa: F811
    folder, add = words
    before = audit.audit_list()
    outside = site.root / "밖.docx"
    outside.write_bytes(b"x")
    calls = [("register_form", {"name": "시험 양식", "fields": FIELDS, "anchors": TITLE}), ("register_form", {"name": "", "fields": FIELDS, "anchors": TITLE}),
             ("register_form", {"name": "새것", "fields": [field(" ")], "anchors": TITLE}), ("delete_form", {"name": "없는 양식"}),
             ("add_template", {"path": site.api.save_upload("b", "a.png", b"x")}), ("remove_template", {"id": str(outside)})]
    for name, body in calls:
        assert "error" in ask(site, name, **body)[1], name
    assert ask(site, "remove_template", id=str(folder / "없음.docx"))[1] == {"ok": None}      # 이미 없는 것: 바뀐 것이 없다
    assert audit.audit_list() == before and outside.exists()


def test_word_form_rows_have_the_saved_name(site, words):  # noqa: F811
    folder, add = words
    add()
    second = add()["ok"]
    assert second["name"] == "계약 (2).docx"
    assert ask(site, "remove_template", id=second["id"])[1] == {"ok": None}
    assert rows(3) == [("admin", "양식", a, t, "", "") for a, t in (
        ("워드 양식 삭제", "계약 (2).docx"), ("워드 양식 추가", "계약 (2).docx"), ("워드 양식 추가", "계약.docx"))]
    assert "본문 비밀".encode() not in accounts.db_path().read_bytes()


def test_forms_are_put_back_when_the_row_is_not_saved(site, words, commit_fails):  # noqa: F811
    folder, add = words
    kept = add()["ok"]
    before = {p: p.read_bytes() for p in [storage.custom_path(), *folder.iterdir()]}
    old = audit.audit_list()
    commit_fails()
    for name, body in (("register_form", {"name": "위임장", "fields": FIELDS, "anchors": TITLE}), ("delete_form", {"name": "시험 양식"}),
                       ("remove_template", {"id": kept["id"]})):
        said = ask(site, name, **body)[1]["error"]
        assert "disk" not in said and "다시 해 보세요" in said, name
    assert "error" in add()
    assert {p: p.read_bytes() for p in [storage.custom_path(), *folder.iterdir()]} == before
    storage.custom_path().unlink()
    ask(site, "register_form", name="위임장", fields=FIELDS, anchors=TITLE)
    assert storage.custom_types() == {}
    assert sql(accounts.db_path(), "SELECT count(*) FROM audit") == [(len(old),)]


@pytest.mark.parametrize("name,body", [("register_form", {"name": "위임장", "fields": FIELDS, "anchors": TITLE}), ("delete_form", {"name": "지울 양식"})],
                         ids=["등록", "삭제"])
def test_trial_count_saved_meanwhile_is_kept(site, commit_fails, name, body):  # noqa: F811
    """기록을 저장하지 못해 되돌릴 때, 그사이 다른 직원의 저장이 줄인 시험 기간 건수를 옛 값으로 덮어쓰지 않는다."""
    storage.save_custom_type("지울 양식", ["성명"], trial=True)
    storage.save_custom_type("뒤 양식", ["성명"])
    paper = site.root / "a.png"
    paper.write_bytes(b"x")
    commit_fails(lambda: storage.count_trial("시험 양식", [paper], {}, True))
    assert "error" in ask(site, name, **body)[1]
    assert {f["name"]: f["trial_left"] for f in site.api.form_list()} == {"시험 양식": 4, "지울 양식": 5, "뒤 양식": 0}


def test_deleted_form_comes_back_with_its_newest_count(site, commit_fails, monkeypatch):  # noqa: F811
    """지우기 바로 앞에 줄어든 건수도 지킨다."""
    paper, real = site.root / "a.png", storage.delete_custom_type
    paper.write_bytes(b"x")
    monkeypatch.setattr(site.api.svc, "delete_custom_type", lambda name: (storage.count_trial(name, [paper], {}, True), real(name))[1], raising=False)
    commit_fails()
    assert "error" in ask(site, "delete_form", name="시험 양식")[1]
    assert site.api.form_list()[0]["trial_left"] == 4


@pytest.mark.parametrize("end", ["지움", "직원으로"])
def test_admin_removed_meanwhile_changes_no_form(site, staff, words, end):  # noqa: F811
    folder, add = words
    kept = add()["ok"]
    accounts.set_role(2, "admin")
    up = ask_upload(site, staff)
    calls = [("register_form", {"name": "위임장", "fields": FIELDS, "anchors": TITLE}), ("delete_form", {"name": "시험 양식"}),
             ("add_template", {"path": up}), ("remove_template", {"id": kept["id"]})]
    with contextlib.ExitStack() as stack:
        finishes = [stack.enter_context(half_sent(site, name, json.dumps(body).encode(), Cookie=staff)) for name, body in calls]
        accounts.delete_account(2) if end == "지움" else accounts.set_role(2, "staff")
        rows_before, files = audit.audit_list(), {p: p.read_bytes() for p in [storage.custom_path(), *folder.iterdir()]}
        assert [finish() for finish in finishes] == [(200, {"error": "관리자만 할 수 있어요"})] * 4
    assert audit.audit_list() == rows_before and {p: p.read_bytes() for p in [storage.custom_path(), *folder.iterdir()]} == files


def ask_upload(site, cookie):  # noqa: F811
    return json.loads(site("upload", Cookie=cookie, **{"X-Batch": "b", "X-Name": "new.docx"})[1])["ok"]


def test_word_lock_file_is_refused_before_saving(site, words):  # noqa: F811
    """목록에 보이지 않는 이름이라, 저장하면 지울 수도 없는 파일이 기록 없이 남는다."""
    folder, add = words
    add()
    before = audit.audit_list()
    assert "임시 파일" in add("~$계약.docx")["error"]
    assert [p.name for p in folder.iterdir()] == ["계약.docx"] and audit.audit_list() == before


def test_db_error_text_fits_reading_too(site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(accounts, "list_accounts", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("disk I/O error")))
    assert ask(site, "accounts")[1]["error"] == "사무소.db 파일을 읽거나 쓰지 못했어요 — 잠시 뒤 다시 해 보세요"


def test_half_written_word_form_is_removed(site, words, monkeypatch):  # noqa: F811
    folder, add = words
    add()
    before, real = audit.audit_list(), Path.write_bytes

    def full(path, data):
        real(path, data[:5])
        raise OSError(28, "디스크가 가득 참")
    up = site.api.save_upload("b", "새것.docx", b"x" * 99)
    monkeypatch.setattr(Path, "write_bytes", full)
    assert "저장할 수 없음" in ask(site, "add_template", path=up)[1]["error"]
    assert [p.name for p in folder.iterdir()] == ["계약.docx"] and audit.audit_list() == before


def test_busy_db_says_so_in_korean(site, monkeypatch):  # noqa: F811
    before, real = storage.custom_path().read_bytes(), sqlite3.connect
    monkeypatch.setattr(accounts.sqlite3, "connect", lambda *a, **k: real(*a, **{**k, "timeout": 0.1}))
    con = real(accounts.db_path(), isolation_level=None)
    try:
        con.execute("BEGIN IMMEDIATE")
        for name, body in (("delete_form", {"name": "시험 양식"}), ("add_account", {"login_id": "kim", "name": "김", "role": "staff", "password": NEW})):
            said = ask(site, name, **body)[1]["error"]
            assert "다시 해 보세요" in said and "locked" not in said, name
    finally:
        con.close()
    assert storage.custom_path().read_bytes() == before and len(accounts.list_accounts()) == 1


# ── 계정 ──
def test_account_rows(site):  # noqa: F811
    ask(site, "add_account", login_id="Kim", name="김직원", role="staff", password=NEW)
    ask(site, "set_role", id=2, role="admin")
    ask(site, "set_role", id=2, role="admin")      # 바뀐 것이 없으면 적지 않는다
    ask(site, "reset_password", id=2, password=PASSWORD)
    ask(site, "change_password", old=PASSWORD, new=NEW)
    ask(site, "delete_account", id=2)
    assert rows() == [("admin", "계정", *r) for r in (
        ("계정 지우기", "kim", "관리자", ""), ("비밀번호 바꾸기", "admin", "", ""), ("비밀번호 재설정", "kim", "", ""),
        ("역할 바꾸기", "kim", "직원", "관리자"), ("계정 만들기", "kim", "", "직원"), ("계정 만들기", "admin", "", "관리자"))]
    data = accounts.db_path().read_bytes()
    assert not [p for p in (PASSWORD, NEW) if p.encode() in data]


def test_first_admin_is_written_as_that_person(empty):  # noqa: F811
    ask(empty, "first_admin", "", login_id="first", name="박처음", password=PASSWORD)
    assert [(r["account_id"], r["login_id"], r["name"], r["action"], r["target"]) for r in audit.audit_list()] == [(1, "first", "박처음", "계정 만들기", "first")]


def test_refused_account_change_leaves_no_row(db, boss):  # noqa: F811
    kim = accounts.add_account("kim", "김직원", "staff", PW, by=boss.id)
    before = audit.audit_list()
    for call in (lambda: accounts.add_account("kim", "김", "staff", PW, by=boss.id), lambda: accounts.add_account("lee", "이", "staff", PW, by=kim.id),
                 lambda: accounts.add_account("lee", "이", "admin", PW, first=True),
                 lambda: accounts.set_role(boss.id, "staff", by=boss.id), lambda: accounts.delete_account(boss.id, by=boss.id),
                 lambda: accounts.set_role(kim.id, "admin", by=kim.id), lambda: accounts.reset_password(boss.id, NEW_PW, by=kim.id),
                 lambda: accounts.delete_account(99, by=boss.id), lambda: accounts.change_password(kim.id, "틀린-비밀번호", NEW_PW, "")):
        error(call)
    assert audit.audit_list() == before


def test_unwritable_log_stops_account_changes(db, boss):  # noqa: F811
    kim = accounts.add_account("kim", "김직원", "staff", PW)
    block(db)
    before = sql(db, "SELECT * FROM accounts")
    for call in (lambda: accounts.add_account("lee", "이", "staff", PW), lambda: accounts.set_role(kim.id, "admin"), lambda: accounts.delete_account(kim.id),
                 lambda: accounts.reset_password(kim.id, NEW_PW), lambda: accounts.change_password(kim.id, PW, NEW_PW, "")):
        with pytest.raises(sqlite3.IntegrityError):
            call()
    assert sql(db, "SELECT * FROM accounts") == before


def test_reset_command_is_written_as_the_command(site, monkeypatch):  # noqa: F811
    assert run(monkeypatch, "admin", typed=[NEW, NEW]) == ("", 2)
    row = audit.audit_list()[0]
    assert (row["account_id"], row["name"], row["action"], row["target"]) == (None, "서버 PC 명령", "비밀번호 재설정", "admin")


# ── 변경 기록 화면이 부르는 audit_list ──
def put(at, kind="양식", who="a", name="이름", n=1):
    with accounts.connect(write=True) as db:
        db.executemany("INSERT INTO audit (at, login_id, name, kind, action, target) VALUES (?, ?, ?, ?, '일', '')", [(at, who, name, kind)] * n)


def listed(site, **body):  # noqa: F811
    return ask(site, "audit_list", **body)[1]["ok"]


def test_screen_filters_the_rows(site):  # noqa: F811
    for at, kind, who in (("2020-01-01T23:59:59", "양식", "a"), ("2020-01-02T00:00:00", "결과 값", "b"), ("2020-01-02T23:59:59", "계정", "a"), ("2020-01-03T00:00:00", "양식", "b")):
        put(at, kind, who)

    def times(**body):
        return [r["at"][8:13] for r in listed(site, end=body.pop("end", "2020-12-31"), **body)["rows"]]
    assert times() == ["03T00", "02T23", "02T00", "01T23"]
    assert times(end="2020-01-02") == ["02T23", "02T00", "01T23"] and times(start="2020-01-02", end="2020-01-02") == ["02T23", "02T00"]
    assert times(kind="양식") == ["03T00", "01T23"] and times(account="b") == ["03T00", "02T00"]
    assert times(kind="결과 값", account="b", start="2020-01-02", end="2020-01-02") == ["02T00"] and times(kind="계정", account="b") == []


def test_next_pages_neither_repeat_nor_skip(site):  # noqa: F811
    put("2020-01-01T00:00:00", n=250)
    put("2020-01-01T00:00:00", "계정")
    want = [r["id"] for r in audit.audit_list(kind="양식", limit=999)]
    seen, page = [], {"rows": [], "more": True}
    while page["more"]:
        page = listed(site, kind="양식", before_id=seen[-1] if seen else 0)
        seen += [r["id"] for r in page["rows"]]
        put("2020-01-01T00:00:00")      # 보는 동안 새 줄이 생긴다
    assert seen == want and len(seen) == 250


def test_exactly_one_page_has_no_more(site):  # noqa: F811
    put("2020-01-01T00:00:00", n=100)
    page = listed(site, kind="양식")
    assert len(page["rows"]) == 100 and page["more"] is False


def test_people_include_deleted_accounts_with_the_last_name(site):  # noqa: F811
    put("2020-01-01T00:00:00", who="gone", name="옛 이름")
    put("2020-01-01T00:00:00", who="gone", name="새 이름")
    page = listed(site, account="admin")      # 거르고 있어도 모두 고를 수 있다
    assert {p["login_id"]: p["name"] for p in page["people"]}["gone"] == "새 이름" and [p["login_id"] for p in page["people"]].count("gone") == 1
    assert {r["login_id"] for r in page["rows"]} == {"admin"}


@pytest.mark.parametrize("body", [{"kind": "없는 종류"}, {"kind": ["양식"]}, {"account": 1}, {"start": "2026-1-1"}, {"end": "20260101"}, {"end": "2026-02-30"}, {"start": 1},
                                  {"start": None}, {"before_id": -1}, {"before_id": "1"}, {"before_id": True}, {"before_id": 2**63}, {"start": "2026-01-02", "end": "2026-01-01"}])
def test_bad_filters_are_refused_in_korean(site, body):  # noqa: F811
    said = ask(site, "audit_list", **body)[1]["error"]
    assert said.endswith("요") and "오류" not in said


def test_staff_sees_no_account_or_form_rows(site, staff):  # noqa: F811
    put("2020-01-01T00:00:00")
    put("2020-01-01T00:00:00", "계정", "staff")
    assert ask(site, "audit_list", staff)[1]["ok"]["rows"] == []
