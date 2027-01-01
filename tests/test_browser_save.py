"""브라우저로 저장(결정 89): 서버는 엑셀 내용만 보내고 디스크에 남기지 않는다. 화면의 표와 다르면 거절한다."""
import http.client
import io
import json
import tempfile
import threading

import openpyxl
import pytest

import web_api
from conftest import put_result
import web_app
from DB import accounts, storage
from service import DesktopService

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PASSWORD = "가짜비밀번호1234"


def field(label, value, status="auto"):
    return {"key": label, "label": label, "kind": "text", "value": value, "status": status, "reason": "", "page": 1}


@pytest.fixture
def site(tmp_path, monkeypatch):
    out = tmp_path / "결과"
    out.mkdir()
    monkeypatch.setenv("BD_CUSTOM", str(tmp_path / "양식.json"))
    monkeypatch.setenv("BD_OUT", str(out))
    monkeypatch.setattr(web_api, "UPLOADS", tmp_path / "up")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    storage.save_custom_type("시험 양식", ["성명", "주민등록번호"], trial=True)
    svc = DesktopService.__new__(DesktopService)
    monkeypatch.setattr(svc, "default_out_dir", lambda: out, raising=False)
    api = web_api.Api(svc)
    accounts.prepare()
    monkeypatch.setitem(accounts.SCRYPT, "n", 2)      # 비밀번호 계산만 빠르게. 로그인은 진짜로 한다
    accounts.add_account("admin", "김관리", "admin", PASSWORD, first=True)
    cookie = f"bd_session={accounts.login('admin', PASSWORD)}"
    monkeypatch.setattr(web_app.Handler, "api", api)
    server = web_app.http.server.ThreadingHTTPServer(("127.0.0.1", 0), web_app.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def send(name, body=None, method="POST", **headers):
        c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        c.request(method, f"/api/{name}", json.dumps(body or {}), {"X-BD": "1", "Cookie": cookie, **headers})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data
    send.api, send.out, send.root, send.cookie = api, out, tmp_path, cookie
    send.port = server.server_port
    yield send
    server.shutdown()
    server.server_close()


def own(site, path):
    """이 계정이 읽은 결과로 적어 둔다(읽기를 거치지 않는 시험용)."""
    site.api.results[str(path)] = web_api.Result(web_api._me()[0], "x", "2099-01-01T00:00:00")
    return str(path)


@pytest.fixture
def docs(site):
    path = site.out / "a.bdr"
    d = {"source": ["a.png"], "files": [str(web_api.UPLOADS / str(web_api._me()[0]) / "a.png")], "doc_name": "시험 양식", "new_type": False, "json_path": own(site, path),
         "fields": [field("성명", "김하늘"), field("주민등록번호", "840309-1472323")]}
    put_result(path, d)
    return [d]


def put_original(docs):
    original = web_api.Path(docs[0]["files"][0])
    original.parent.mkdir(parents=True)
    original.write_text("원본")


def body(site, docs, shape="doc", force=False):
    r, data = site("export_sheets", {"docs": docs, "shape": shape})
    return {"docs": docs, "shape": shape, "force": force, "seen": json.loads(data)["ok"]}


def files(site):
    return sorted((p, p.read_bytes()) for p in site.root.rglob("*") if p.is_file())


def left():
    return storage.custom_forms()["시험 양식"]["trial_left"]


@pytest.mark.parametrize("shape", ["doc", "field"])
def test_file_equals_screen_and_leaves_nothing_on_disk(site, docs, shape):
    b, before = body(site, docs, shape), files(site)
    r, data = site("export_file", b)
    assert r.status == 200 and r.getheader("Content-Type") == XLSX and r.getheader("Cache-Control") == "no-store"
    book = openpyxl.load_workbook(io.BytesIO(data))
    assert [{"name": w.title, "rows": [["" if c is None else c for c in x] for x in w.iter_rows(values_only=True)]} for w in book] == b["seen"]
    assert "840309-*******" in str(b["seen"]) and b"1472323" not in data
    assert files(site) == before and left() == 5        # 디스크에 남는 것도, 시험 기간을 센 것도 없다


def test_header_and_method_are_checked(site, docs):
    b = body(site, docs)
    for headers in ({"X-BD": ""}, {"Host": "example.com"}):
        r, data = site("export_file", b, **headers)
        assert r.status == 403 and not data.startswith(b"PK")
    r, data = site("export_file", b, method="GET")
    assert r.status == 404 and not data.startswith(b"PK")


def error(site, b):
    r, data = site("export_file", b)
    assert r.getheader("Content-Type").startswith("application/json") and r.getheader("Cache-Control") == "no-store"
    return json.loads(data)["error"]


def test_unapproved_review_is_refused(site, docs):
    docs[0]["fields"][0]["status"] = "review"
    assert "남은 확인 1칸" in error(site, body(site, docs))
    assert site("export_file", body(site, docs, force=True))[1].startswith(b"PK")


def test_no_docs_and_different_table_are_refused(site, docs):
    assert "문서가 없어요" in error(site, {"docs": [], "shape": "doc", "force": False, "seen": []})
    b = body(site, docs)
    docs[0]["fields"][0]["value"] = "바뀐 값"
    assert "화면의 표와 달라" in error(site, {**b, "docs": docs})


def test_rereading_doc_is_refused_until_done(site, docs, monkeypatch):
    go, started = threading.Event(), threading.Event()

    class Job:
        current, cancelled = [], False

        def __init__(self):
            for n in ("progress", "doc_done", "doc_failed", "skipped", "finished"):
                setattr(self, n, type("S", (), {"connect": lambda *a: None, "disconnect": lambda *a: None})())
            self.rejected = []

        def run(self):
            started.set()
            go.wait(10)
    monkeypatch.setattr(site.api.svc, "_check_read", lambda f: (f, []), raising=False)
    monkeypatch.setattr(site.api.svc, "_make_job", lambda *a: Job(), raising=False)
    put_original(docs)
    b = body(site, docs)
    site.api.reread(docs[0], "")
    assert started.wait(5) and "다시 읽는 중" in error(site, b)
    other = [{**docs[0], "json_path": str(site.out / "b.bdr")}]
    assert site("export_file", {**b, "docs": other})[1].startswith(b"PK")       # 다른 문서는 막지 않는다
    go.set()
    for _ in range(100):
        if not site.api.rereading:
            break
        threading.Event().wait(0.02)
    assert site("export_file", b)[1].startswith(b"PK")


def test_trial_is_counted_only_when_screen_says_saved(site, docs):
    site("export_file", body(site, docs))
    assert left() == 5
    put_original(docs)
    docs = [{**docs[0], "fields": [{**f, "status": "confirmed"} for f in docs[0]["fields"]]}]
    r, data = site("exported", {"docs": docs})
    assert json.loads(data) == {"ok": None} and left() == 4


def test_exported_never_writes_outside_result_folder(site, docs, tmp_path):
    victim = tmp_path / "밖.bdr"
    victim.write_text("그대로", encoding="utf-8")
    r, data = site("exported", {"docs": [{**docs[0], "json_path": str(victim)}]})
    assert "error" in json.loads(data) and victim.read_text(encoding="utf-8") == "그대로" and left() == 5


def test_old_windows_save_dialog_is_gone(site):
    assert not hasattr(web_api.Api, "export")


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_crashed_reread_does_not_block_saving_forever(site, docs, monkeypatch):
    """읽기 스레드가 예외로 끝나도 저장이 풀리고, 화면이 '다시 읽는 중'을 푸는 finished 소식도 온다."""
    from worker import ReadJob

    class Engine:
        def get(self):
            return None, None, None

    def process(*a, **k):
        raise SystemExit("읽기 스레드가 끝남")        # except Exception에 잡히지 않는 예외
    svc = site.api.svc
    monkeypatch.setattr(svc, "_check_read", lambda f: (f, []), raising=False)
    monkeypatch.setattr(svc, "_make_job", lambda f, out, deskew, form: ReadJob(f, out, deskew, Engine(), process=process, form=form), raising=False)
    put_original(docs)
    b = body(site, docs)
    site.api.reread(docs[0], "")
    for _ in range(100):
        if not site.api.rereading:
            break
        threading.Event().wait(0.02)
    assert [e["type"] for e in site.api.read_events()["events"]][-1] == "finished"
    assert site("export_file", b)[1].startswith(b"PK")


def test_screen_files_are_checked_for_a_new_build(site, tmp_path, monkeypatch):
    """새로 빌드한 뒤에도 브라우저가 옛 index.html을 쓰지 않게 한다. API 답은 아예 저장하지 않는다(no-store)."""
    (tmp_path / "index.html").write_text("화면", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    c = http.client.HTTPConnection("127.0.0.1", site.port, timeout=10)
    c.request("GET", "/index.html")
    r = c.getresponse()
    assert r.status == 200 and r.headers.get_all("Cache-Control") == ["no-cache"]
    c.close()
    assert site("form_names")[0].headers.get_all("Cache-Control") == ["no-store"]
