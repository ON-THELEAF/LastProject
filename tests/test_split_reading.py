"""읽기 소식·취소·대기 줄을 직원과 창마다 나눈다. 값은 모두 가짜."""
import contextvars
import gc
import threading
import weakref
from contextlib import contextmanager
from pathlib import Path

import pytest

import web_api
import web_app
from access import Caller, caller
from DB.accounts import Account
from Fuc.read_pipeline import read_pipeline as rp

GAP, EUL = Account(1, "gap", "갑", "staff"), Account(2, "eul", "을", "staff")


@contextmanager
def as_(account, window="w1"):
    token = caller.set(Caller(account, window))
    try:
        yield
    finally:
        caller.reset(token)


def until(check):
    for _ in range(500):
        if check():
            return
        threading.Event().wait(0.01)
    raise AssertionError("기다리던 일이 일어나지 않음")


@pytest.fixture
def api(tmp_path, monkeypatch):
    """문서마다 api.step을 한 번 풀어 줘야 읽기가 끝난다(취소하면 바로 멈춘다)."""
    from service import DesktopService
    monkeypatch.setattr(web_api, "UPLOADS", tmp_path / "up")
    monkeypatch.setenv("BD_OUT", str(tmp_path / "out"))
    monkeypatch.setenv("BD_CUSTOM", str(tmp_path / "forms.json"))
    seen, step = [], threading.Semaphore(0)

    class Engine:
        def get(self):
            return None, None, None

    def process(paths, *a, stop, **k):
        seen.append(Path(paths[0]).name)
        while not step.acquire(timeout=0.01):
            if stop():
                raise rp.Cancelled()
        if "죽음" in seen[-1]:
            raise SystemExit("읽기 스레드가 끝남")
        return {"fields": [], "source": [str(p) for p in paths], "files": [str(p) for p in paths]}
    svc = DesktopService(tmp_path, engine=Engine(), process=process)
    monkeypatch.setattr(svc, "status", lambda: {"models_ok": True})
    a = web_api.Api(svc)
    a.seen, a.step = seen, step
    yield a
    a._stop_everyone()


def read(api, *names):
    files = [api.save_upload("b", n, b"x") for n in names]
    api.read_start(files)
    return files


def types(api):
    return [e["type"] for e in api.read_events()["events"]]


def test_events_go_only_to_the_reader(api):
    api.step.release()
    with as_(GAP):
        files = read(api, "a.png")
        until(lambda: "finished" in types(api))
        assert [e["doc"]["files"] for e in api.read_events()["events"] if e["type"] == "done"] == [files]
    for who, window in ((EUL, "w1"), (GAP, "w2")):
        with as_(who, window):
            assert api.read_events() == {"events": [], "next": 0, "gone": True}


def test_cancel_touches_only_own_jobs(api):
    with as_(GAP):
        files = read(api, "a.png")
    until(lambda: api.seen)
    for who, window in ((EUL, "w1"), (GAP, "w2")):
        with as_(who, window):
            api.cancel_all()
            api.cancel_current(files[0])
    api.step.release()
    with as_(GAP):
        until(lambda: "finished" in types(api))
        assert "done" in types(api)


def test_cancelled_job_does_not_wait_for_others(api):
    with as_(GAP):
        read(api, "a.png")
    until(lambda: api.seen)
    with as_(EUL):
        read(api, "b.png")
        api.cancel_all()
        until(lambda: "finished" in types(api))
    assert api.seen == ["a.png"] and [j.owner for j in api.queue] == [(1, "w1")]


def test_one_waiting_document_is_cancelled_at_once(api):
    with as_(GAP):
        read(api, "a.png")
    until(lambda: api.seen)
    with as_(EUL):
        files = read(api, "b.png", "c.png")
    with as_(GAP, "w2"):
        read(api, "d.png")
        until(lambda: [e.get("ahead") for e in api.read_events()["events"]] == [3])
    with as_(EUL):
        api.cancel_current(files[0])
        assert [e["files"] for e in api.read_events()["events"] if e["type"] == "skipped"] == [[files[0]]]
    with as_(GAP, "w2"):        # 뒤에서 기다리는 창의 수도 줄어든다
        until(lambda: [e.get("ahead") for e in api.read_events()["events"]] == [3, 2])
    assert api.seen == ["a.png"]
    api.step.release(3)
    until(lambda: not api.queue)
    assert api.seen == ["a.png", "c.png", "d.png"]
    with as_(EUL):
        events = api.read_events()["events"]
        assert [e["doc"]["files"] for e in events if e["type"] == "done"] == [[files[1]]] and types(api).count("skipped") == 1
        assert events[-1] == {"type": "finished", "ok": 1, "fail": 0}


def test_cancelling_the_only_waiting_document_ends_the_job(api):
    with as_(GAP):
        read(api, "a.png")
    until(lambda: api.seen)
    with as_(EUL):
        files = read(api, "b.png")
        api.cancel_current(files[0])
        until(lambda: "finished" in types(api))
        assert [t for t in types(api) if t != "progress"] == ["skipped", "finished"]
    assert api.seen == ["a.png"] and [j.owner for j in api.queue] == [(1, "w1")]


def test_finished_job_is_freed_from_memory(api):
    """다시 읽기의 변경 기록(문서 값)이 프로그램을 끌 때까지 남지 않게."""
    with as_(GAP):
        read(api, "a.png")
        job = weakref.ref(api.queue[0])
        api.step.release()
        until(lambda: not api.queue)

    def freed():
        gc.collect()
        return job() is None
    until(freed)


def test_acknowledged_events_are_dropped(api):
    api.step.release()
    with as_(GAP):
        read(api, "a.png")
        until(lambda: "finished" in types(api))
        n = api.read_events()["next"]
        assert api.read_events(n) == {"events": [], "next": n, "gone": False}
        assert api.inbox[1, "w1"].events == [] and api.inbox[1, "w1"].base == n
        for since in (0, n + 1):        # 이미 지운 자리와 아직 없는 자리
            assert api.read_events(since) == {"events": [], "next": n, "gone": True}
        api.step.release()
        read(api, "b.png")              # 지운 뒤에도 번호가 이어진다
        until(lambda: "finished" in [e["type"] for e in api.read_events(n)["events"]])


def test_unacknowledged_events_come_again(api):
    api.step.release()
    with as_(GAP):
        read(api, "a.png")
        until(lambda: "finished" in types(api))
        first = api.read_events()
        assert first["events"] and api.read_events() == first
        half = api.read_events(1)
        assert half["events"] == first["events"][1:] and half["next"] == first["next"]


def test_jobs_run_in_the_order_given(api):
    names = [f"{i}.png" for i in range(5)]
    for i, n in enumerate(names):
        with as_((GAP, EUL)[i % 2]):
            read(api, n)
    api.step.release(5)
    until(lambda: not api.queue)
    assert api.seen == names


def test_waiting_message_has_no_names(api):
    def texts():
        return [e["text"] for e in api.read_events()["events"] if e["type"] == "progress"]

    def ahead():
        return [e.get("ahead") for e in api.read_events()["events"] if e["type"] == "progress"]
    with as_(GAP):
        read(api, "김하늘.png", "박서준.png")
    with as_(EUL):
        read(api, "c.png")
        until(lambda: texts() == ["앞에 문서 2건이 있어요"])
        api.step.release()
        until(lambda: texts() == ["앞에 문서 2건이 있어요", "앞에 문서 1건이 있어요"])
        assert ahead() == [2, 1]        # 화면은 글자가 아니라 이 값으로 기다리는 중인지 안다
    with as_(GAP):          # 자기 창의 문서를 읽는 중이면 "읽는 중" 문구를 덮지 않는다
        read(api, "d.png")
        threading.Event().wait(0.1)
        assert texts()[-1] == "2/2 읽는 중: 박서준"


def test_finished_jobs_and_old_boxes_are_removed(api):
    api.step.release()
    for who in (GAP, EUL):
        with as_(who):
            read(api, "a.png")
    until(lambda: len(api.queue) == 1)      # 갑은 끝났고 을은 읽는 중
    for box in api.inbox.values():
        box.polled -= 24 * 3600 + 1
    with as_(GAP, "w2"):
        read(api, "b.png")
    assert set(api.inbox) == {(2, "w1"), (1, "w2")}     # 작업이 남은 소식함은 오래됐어도 둔다
    api.step.release(2)
    until(lambda: not api.queue)


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_crashed_job_leaves_the_queue(api):
    with as_(GAP):
        read(api, "죽음.png")
    with as_(EUL):
        read(api, "b.png")
    api.step.release(2)
    until(lambda: not api.queue)
    assert api.seen == ["죽음.png", "b.png"]
    with as_(GAP):
        assert types(api)[-1] == "finished"


def test_job_that_cannot_start_is_not_queued(api, monkeypatch):
    def fail(self):
        raise RuntimeError("can't start new thread")
    with monkeypatch.context() as m, pytest.raises(RuntimeError):
        m.setattr(web_api.threading.Thread, "start", fail)
        read(api, "a.png")
    assert not api.queue


def test_ocr_and_reading_never_overlap(api):
    with as_(GAP):
        with api._ocr_alone("나중에"):
            read(api, "a.png")
            with pytest.raises(ValueError, match="읽는 중"), api._ocr_alone("나중에"):
                pass
            threading.Event().wait(0.05)
            assert not api.seen
        until(lambda: api.seen)
        with pytest.raises(ValueError, match="읽는 중"), api._ocr_alone("나중에"):
            pass


def test_same_result_stays_locked_until_the_last_reread(api):
    with as_(GAP):
        api.step.release()
        read(api, "a.png")
        until(lambda: not api.queue)
        doc = next(e["doc"] for e in api.read_events()["events"] if e["type"] == "done") | {"doc_name": "갑"}
        api.reread(doc, "")
        with as_(GAP, "w2"):
            api.reread(doc, "")
        api.step.release()
        until(lambda: len(api.queue) == 1)
        assert api.rereading == {doc["json_path"]}
        api.step.release()
        until(lambda: not api.rereading)


def test_closing_the_program_stops_everyone_without_a_caller(api, tmp_path, monkeypatch):
    for who in (GAP, EUL):
        with as_(who):
            read(api, "a.png")
    (tmp_path / "index.html").write_text("화면", encoding="utf-8")
    monkeypatch.setattr(web_app, "DIST", tmp_path)
    monkeypatch.setattr(web_app, "find_browser", lambda: "없는 브라우저")
    monkeypatch.setattr(web_app, "make_api", lambda: api)
    monkeypatch.setattr(web_app.subprocess, "run", lambda *a: None)
    monkeypatch.setattr(web_app.Handler, "api", None)
    contextvars.Context().run(web_app.main)     # 실제로 닫을 때처럼 부른 사람이 없다
    until(lambda: not api.queue)
    assert not web_api.UPLOADS.exists()
