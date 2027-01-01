"""올린 파일과 읽은 결과는 그 직원만 쓴다. 값은 모두 가짜."""
from pathlib import Path
from types import SimpleNamespace

import pytest

import web_api
from conftest import result_text
from DB import accounts
from DB.accounts import Account
from test_split_reading import EUL, GAP, api, as_, read, until  # noqa: F401


def read_doc(api, who, name):
    api.step.release()
    with as_(who):
        read(api, name)
        until(lambda: not api.queue)
        return next(e["doc"] for e in api.read_events()["events"] if e["type"] == "done") | {"doc_name": "가짜 문서"}


@pytest.fixture
def site(api):  # noqa: F811
    """갑과 을이 문서를 하나씩 읽었다."""
    return SimpleNamespace(api=api, gap=read_doc(api, GAP, "a.png"), eul=read_doc(api, EUL, "b.png"))


def body(name, doc):
    if name in ("read_start", "preview_groups", "blank_form"):
        return {"files": doc["files"]}
    return {"docs": [doc]} if name == "exported" else {"doc": doc, **({"form": ""} if name == "reread" else {})}


def refused(site, name, doc, why):
    """을이 부르면 거절되고 두 사람의 원본과 결과가 그대로다."""
    paths = [Path(p) for d in (site.gap, site.eul) for p in (*d["files"], d["json_path"])]
    before = [p.read_bytes() for p in paths]
    with as_(EUL), pytest.raises(ValueError, match=why):
        getattr(site.api, name)(**body(name, doc))
    assert [p.read_bytes() for p in paths] == before and not site.api.queue


@pytest.mark.parametrize("name", ["page_images", "read_start", "preview_groups", "reread", "masked_copy", "exported", "blank_form"])
def test_other_peoples_uploads_are_refused(site, name):
    refused(site, name, {**site.eul, "files": site.gap["files"]}, "올린 파일만")
    refused(site, name, {**site.eul, "files": site.eul["files"] + site.gap["files"]}, "올린 파일만")


@pytest.mark.parametrize("name", ["save_doc", "reread", "masked_copy", "exported"])
def test_other_peoples_results_are_refused(site, name):
    refused(site, name, {**site.eul, "json_path": site.gap["json_path"]}, "이 계정으로 읽은")
    refused(site, name, site.gap, "이 계정으로 읽은")


def test_own_result_cannot_point_to_other_peoples_files(site):
    refused(site, "save_doc", {**site.eul, "files": site.gap["files"]}, "올린 파일만")


def test_unknown_or_differently_written_result_is_refused(site):
    p = Path(site.eul["json_path"])
    for path in (p.with_name("없음.bdr"), p.with_name("B.BDR"), p.with_name("B.bdr"), f"{p.parent}\\x\\..\\{p.name}", f"{p}.", f"{p} "):
        refused(site, "save_doc", {**site.eul, "json_path": str(path)}, "이 계정으로 읽은|결과 폴더")


def test_other_ways_to_write_the_path_are_refused(site):
    up, theirs = web_api.UPLOADS, Path(site.gap["files"][0])
    tail = theirs.relative_to(up)
    for path in (up / "2" / ".." / tail, str(theirs).upper(), f"{theirs}.", f"{theirs} ", f"\\\\?\\{theirs}", f"\\\\?\\{up}\\2\\..\\{tail}",
                 str(up / "2" / ".." / tail).replace("\\", "/"), up, up / "1", up / "2" / ".."):
        refused(site, "read_start", {"files": [str(path)]}, "올린 파일만")
    for path in (f"{up}\\2\\b\\.. \\.. \\{tail}", f"{up}\\2\\...\\{tail}", f"{up}\\2 \\..\\{tail}"):      # Windows가 점·빈칸을 떼도 남의 파일에 닿지 않는다
        with as_(EUL), pytest.raises(ValueError):
            site.api.read_start([path])
    with as_(Account(10, "yeol", "열", "staff")), pytest.raises(ValueError, match="올린 파일만"):       # 번호 1이 10의 앞부분이라고 섞이지 않는다
        site.api.read_start(site.gap["files"])


def test_reader_can_save_after_logging_in_again(site):
    with as_(GAP, "새창"):
        site.api.save_doc({**site.gap, "doc_name": "고친 이름"})
    assert "고친 이름" in result_text(site.gap["json_path"])


def test_reread_keeps_the_owner_and_id(site):
    accounts.prepare()
    path = site.gap["json_path"]
    before = dict(site.api.results)
    assert before[path].owner == 1 and before[path].id != before[site.eul["json_path"]].id
    site.api.step.release()
    with as_(GAP, "w2"):
        site.api.reread(site.gap, "")
        until(lambda: not site.api.queue)
        assert "done" in [e["type"] for e in site.api.read_events()["events"]]
    assert site.api.results == before


def test_owner_is_written_before_the_screen_hears(api):  # noqa: F811
    """소식을 받자마자 저장해도 거절되지 않게."""
    known = []

    class Events(list):
        def append(self, e):
            if e["type"] == "done":
                known.append(e["doc"]["json_path"] in api.results)
            super().append(e)
    api.inbox[1, "w1"] = web_api.Inbox(events=Events())
    read_doc(api, GAP, "a.png")
    assert known == [True]


def test_forget_uploads_removes_only_that_account(site):
    accounts.prepare()
    site.api.forget_uploads(1)
    site.api.forget_uploads(99)       # 올린 적 없는 계정
    until(lambda: not list((web_api.UPLOADS / "1").iterdir()))
    assert Path(site.eul["files"][0]).exists()
    assert Path(site.gap["json_path"]).exists()
