"""부를 수 있는 기능은 access.ACCESS 표 하나에만 있고, 요청마다 부른 사람이 정해졌다가 되돌아간다."""
import pytest

import web_api
import web_app
from access import ACCESS, LOCAL, Caller, caller
from test_browser_save import site  # noqa: F401


def test_every_public_function_has_a_level():
    public = {n for n, f in vars(web_api.Api).items() if not n.startswith("_") and callable(f)}
    assert public - {"save_upload", "forget_uploads"} | {"upload"} == set(ACCESS)      # forget_uploads는 서버만 부른다


@pytest.mark.parametrize("name", ["undo", "save_upload", "forget_uploads"])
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
        web_app.threading.Event().wait(0.02)
    assert seen == [Caller(LOCAL, window)] and after == [None, None]
