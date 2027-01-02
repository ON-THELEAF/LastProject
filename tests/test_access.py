"""부를 수 있는 기능은 access.ACCESS 표 하나에만 있고, 요청마다 부른 사람이 정해졌다가 되돌아간다."""
import time

import pytest

import web_api
import web_app
from access import ACCESS, Caller, caller
from conftest import ME
from test_browser_save import site  # noqa: F401


def test_every_public_function_has_a_level():
    public = {n for n, f in vars(web_api.Api).items() if not n.startswith("_") and callable(f)}
    ours = {"upload", "session", "login", "first_admin", "logout", "change_password"}      # 쿠키나 머리글이 필요해 web_app이 처리한다
    assert public - {"save_upload", "forget_uploads", "take_back", "settle", "prepare_results"} | ours == set(ACCESS)      # forget_uploads와 take_back은 서버만 부른다


def test_who_can_call_what():
    """관리자 기능이 직원 줄로 잘못 옮겨지거나 로그인 없이 열리는 것이 생기지 않게 이름을 그대로 적는다."""
    assert {n for n, who in ACCESS.items() if who == "admin"} == {
        "blank_form", "propose_form", "form_texts", "register_form", "delete_form", "add_template", "remove_template",
        "accounts", "add_account", "set_role", "reset_password", "delete_account", "suggest_boxes", "all_results", "set_keep_days",
        "check_settings", "set_check", "set_check_key"}
    assert {ACCESS["audit_list"], ACCESS["audit_values"]} == {"staff"}      # 무엇을 돌려줄지는 기능 안에서 가린다
    assert {n for n, who in ACCESS.items() if who == "open"} == {"session", "login", "first_admin"}


@pytest.mark.parametrize("name", ["undo", "save_upload", "forget_uploads", "take_back", "settle", "prepare_results"])
def test_functions_not_in_the_table_are_404(site, name):
    r, data = site(name, {"field": {}, "batch": "b", "name": "a", "data": ""})
    assert r.status == 404 and "없는 기능" in data.decode("utf-8")


@pytest.mark.parametrize("header,window", [(None, ""), ("aZ09" * 10, "aZ09" * 10), ("a" * 41, ""), ("../a", ""), ("²", "")])
def test_caller_is_set_for_the_request_only(site, monkeypatch, header, window):
    seen, after = [], []
    post = web_app.Handler.do_POST

    def spy(self):
        post(self)
        after.append(caller.get(None))
    monkeypatch.setattr(web_app.Handler, "do_POST", spy)
    monkeypatch.setattr(site.api, "status", lambda: seen.append(caller.get()), raising=False)
    site("status", **({} if header is None else {"X-BD-Window": header}))
    site("form_names")      # 앞 요청의 처리가 끝났는지 기다리는 용도
    for _ in range(100):
        if len(after) == 2:
            break
        time.sleep(0.02)
    assert seen == [Caller(ME, window, [])] and after == [None, None]
