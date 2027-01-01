"""변경 기록의 전→후 값(2026-12-30): 값은 기록에 없고 결과 파일에서 읽는다. 바꾼 본인만 본다. 이름과 번호는 모두 가짜."""
import json
from pathlib import Path

import pytest

import web_api
from conftest import put_result
from access import Caller, caller
from DB import accounts, audit
from test_browser_save import PASSWORD, site  # noqa: F401
from test_login_web import STAFF_PASSWORD, ask, staff, token_of  # noqa: F401

RRN = "900101-1234567"
NEW_RRN = "900101-2234567"


def field(key, value):
    return {"key": key, "label": key, "kind": "text", "value": value, "status": "review"}


@pytest.fixture
def changed(site, staff):  # noqa: F811
    """직원이 두 칸을 고친 결과 파일. → (기록 번호, 결과 파일)"""
    who = accounts.session(staff.split("=", 1)[1])
    token = caller.set(Caller(who, ""))
    upload = site.api.save_upload("b", "a.png", b"x")
    caller.reset(token)
    path = site.root / "결과" / "d.bdr"
    doc = {"json_path": str(path), "files": [upload], "source": ["a.png"], "doc_name": "시험 양식",
           "fields": [field("성명", "김가짜"), field("주민등록번호", RRN)]}
    put_result(path, doc)
    site.api.results[str(path)] = web_api.Result(who.id, "rid-123456", "2099-01-01T00:00:00")
    sent = {**doc, "fields": [{**field("성명", "이가짜"), "status": "edited"}, {**field("주민등록번호", NEW_RRN), "status": "edited"}]}
    assert ask(site, "save_doc", staff, doc=sent)[1] == {"ok": None}
    return next(r["id"] for r in audit.audit_list() if r["kind"] == "결과 값"), path


def other_staff(site):
    accounts.add_account("other", "박직원", "staff", STAFF_PASSWORD)
    return token_of(ask(site, "login", "", login_id="other", password=STAFF_PASSWORD)[0])


def test_the_one_who_changed_sees_before_and_after_with_numbers_hidden(site, staff, changed):  # noqa: F811
    got = ask(site, "audit_values", staff, id=changed[0])[1]["ok"]
    assert got["found"] and got["changes"][0] == {"label": "성명", "before": "김가짜", "after": "이가짜", "hidden": False}
    assert got["changes"][1]["hidden"]      # 가린 뒷자리만 바뀌어 전·후가 똑같아 보인다
    assert got["changes"][1]["label"] == "주민등록번호" and got["changes"][1]["before"].startswith("900101-")
    assert "1234567" not in json.dumps(got) and "2234567" not in json.dumps(got)


def test_values_are_not_copied_into_the_log(changed):
    assert not any(v in json.dumps(audit.audit_list(), ensure_ascii=False) for v in ("김가짜", "이가짜", RRN, NEW_RRN))


def test_nobody_else_gets_the_values_even_by_asking(site, changed):  # noqa: F811
    for cookie in (None, other_staff(site)):      # None = 관리자
        said = ask(site, "audit_values", cookie, id=changed[0])[1]
        assert "ok" not in said and "볼 수 없" in said["error"]


@pytest.mark.parametrize("bad", [0, -1, 9999, "1", None, 2**70])
def test_unknown_rows_are_refused(site, changed, bad):  # noqa: F811
    assert "ok" not in ask(site, "audit_values", id=bad)[1]


def test_missing_result_file_says_so(site, staff, changed):  # noqa: F811
    changed[1].unlink()
    assert ask(site, "audit_values", staff, id=changed[0])[1]["ok"] == {"found": False, "changes": []}


def test_staff_sees_only_own_value_rows(site, staff, changed):  # noqa: F811
    mine = ask(site, "audit_list", staff)[1]["ok"]
    assert [(r["kind"], r["values"], r["doc"]) for r in mine["rows"]] == [("결과 값", True, "rid-12")] and mine["total"] == 1
    assert [p["login_id"] for p in mine["people"]] == ["staff"]
    assert ask(site, "audit_list", staff, kind="계정", account="admin")[1]["ok"]["rows"] == mine["rows"]      # 거르기로 넓힐 수 없다
    assert ask(site, "audit_list", other_staff(site))[1]["ok"]["rows"] == []


def test_admin_sees_who_and_which_cell_but_no_value_button_for_others(site, changed):  # noqa: F811
    got = ask(site, "audit_list")[1]["ok"]
    row = next(r for r in got["rows"] if r["id"] == changed[0])
    assert row["login_id"] == "staff" and "성명" in row["target"] and row["values"] is False
    assert got["total"] == len(audit.audit_list())
