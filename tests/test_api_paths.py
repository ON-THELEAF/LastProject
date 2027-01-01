"""화면이 부르는 서버 함수가 이 PC의 다른 파일을 열거나 지우거나 실행하지 못하는지(F단계 점검). 값은 모두 가짜."""
import http.client
import json
import subprocess
import zipfile
from pathlib import Path

import pytest

from conftest import result_text
from PIL import Image

import web_api
import web_app
from test_browser_save import field, own, site  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


def ask(site, name, **b):
    return json.loads(site(name, b)[1])


@pytest.fixture
def outside(tmp_path, monkeypatch, site):
    """올린 적 없는 이 PC의 파일들."""
    monkeypatch.setattr(site.api.svc, "status", lambda: {"models_ok": True}, raising=False)
    site.api.svc.engine = site.api.svc.process = None
    monkeypatch.setattr(site.api, "_run", lambda job: 1)        # 막혔는지만 본다(읽기는 시작하지 않는다)
    folder = tmp_path / "내 문서"
    folder.mkdir()
    Image.new("RGB", (100, 140), "white").save(folder / "여권.png")
    with zipfile.ZipFile(folder / "계약.docx", "w") as z:
        z.writestr("word/document.xml", "<w:p><w:t>비밀</w:t></w:p>")
    return folder


def doc(site, files):
    return {"source": ["a"], "files": [str(f) for f in files], "doc_name": "시험 양식", "new_type": False,
            "json_path": own(site, site.out / "a.bdr"), "fields": [field("성명", "김하늘")]}


@pytest.mark.parametrize("name,body", [
    ("page_images", lambda s, p: {"doc": doc(s, [p])}),
    ("read_start", lambda s, p: {"files": [str(p)]}),
    ("preview_groups", lambda s, p: {"files": [str(p)]}),
    ("reread", lambda s, p: {"doc": doc(s, [p]), "form": ""}),
    ("exported", lambda s, p: {"docs": [doc(s, [p])]}),
])
def test_only_uploaded_files_are_opened(site, outside, name, body):
    for p in (outside / "여권.png", web_api.UPLOADS / ".." / "내 문서" / "여권.png", r"\\127.0.0.1\없음\a.png"):
        assert "올린 파일" in ask(site, name, **body(site, p)).get("error", "열림")


def test_uploaded_files_still_work(site, outside):
    path = site.api.save_upload("b", "여권.png", (outside / "여권.png").read_bytes())
    assert len(ask(site, "page_images", doc=doc(site, [path]))["ok"]) == 1
    assert ask(site, "read_start", files=[path])["ok"] == 1
    assert ask(site, "preview_groups", files=[path])["ok"] == [[path]]        # 화면이 견주는 경로 글자는 그대로
    assert ask(site, "reread", doc=doc(site, [path]), form="")["ok"] == 1
    Path(path).unlink()
    assert ask(site, "page_images", doc=doc(site, [path]))["ok"] == []        # 원본이 지워지면 전처럼 빈 목록
    assert ask(site, "reread", doc=doc(site, [path]), form="")["error"] == "원본 파일이 없어 다시 읽을 수 없어요 — 파일을 다시 넣어 주세요"      # 서버의 폴더 경로를 보이지 않는다


def test_tests_do_not_use_the_real_uploads_folder(tmp_path):
    """Api()는 만들 때 이 폴더를 지운다: 프로그램을 켜 둔 채 시험해도 올린 원본이 남게."""
    assert web_api.UPLOADS.is_relative_to(tmp_path)


def test_word_form_is_added_only_from_upload(site, outside, tmp_path, monkeypatch):
    monkeypatch.setenv("BD_FORMS", str(tmp_path / "양식"))
    assert "올린 파일" in ask(site, "add_template", path=str(outside / "계약.docx")).get("error", "열림")
    up = site.api.save_upload("b", "계약.docx", (outside / "계약.docx").read_bytes())
    added = ask(site, "add_template", path=up)["ok"]
    assert "양식 폴더" in ask(site, "remove_template", id=str(outside / "계약.docx"))["error"]
    ask(site, "remove_template", id=added["id"])
    assert (outside / "계약.docx").exists() and not Path(added["id"]).exists()


@pytest.mark.parametrize("name", ["open_folder", "open_json_folder", "pick_folder", "svc", "_run", "_dialog"])
def test_unused_and_inner_functions_are_not_callable(site, name):
    r, data = site(name, {})
    assert r.status == 404 and "없는 기능" in json.loads(data)["error"]


def test_get_opens_only_the_built_screen(site, tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("화면", encoding="utf-8")
    (site.out / "a.bdr").write_text("비밀", encoding="utf-8")
    import functools
    import threading
    s = web_app.http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(web_app.Handler, directory=str(dist)))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    c = lambda path: _get(s.server_port, path)
    try:
        assert c("/index.html")[0] == 200
        target = str(site.out / "a.bdr").replace("\\", "/")
        for path in ("/../결과/a.bdr", "/..%2f결과%2fa.bdr", "/..%5c결과%5ca.bdr", "/%2e%2e/결과/a.bdr", "/" + target, "//" + target, "/" + target.replace(":", "%3a"), "/file:///" + target):
            status, data = c(path)
            assert status != 200 and "비밀".encode() not in data, path
    finally:
        s.shutdown()
        s.server_close()


def _get(port, path):
    from urllib.parse import quote
    con = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    con.request("GET", quote(path, safe="/%:.\\"))
    r = con.getresponse()
    data = r.read()
    con.close()
    return r.status, data


@pytest.mark.parametrize("path", ["새 문서 종류.json", "새 문서 종류.tmp", "고른 칸.json", "고른 칸.tmp", "보관 기간.json", "설정.json", "양식/a.docx",
                                  "사무소.db", "사무소.db-journal", "사무소.db.new", "사무소.db.123.new",
                                  "실제 문서/a.png", "실제문서/a.png", "문서 예시/a.png", "PRODUCT-BRIEF.md", "models/a", "서식 받음/a"])
def test_files_with_personal_data_are_not_committed(path):
    """등록 양식에는 문서에서 온 글자가 남을 수 있다. 저장소는 공개다."""
    assert subprocess.run(["git", "check-ignore", "-q", path], cwd=ROOT).returncode == 0


def test_result_of_an_earlier_run_is_not_overwritten(tmp_path, monkeypatch):
    """프로그램을 다시 켠 뒤 같은 이름의 다른 문서를 읽어도 앞 결과(확인·수정 기록)가 남는다."""
    from worker import ReadJob
    engine = type("E", (), {"get": lambda self: (None, None, None)})()
    out = tmp_path / "out"
    for value in ("첫 문서", "둘째 문서"):
        job = ReadJob([tmp_path / "scan.png"], out, False, engine, process=lambda *a, **k: {"fields": [], "v": value})
        job.run()
    assert sorted(json.loads(result_text(p))["v"] for p in out.glob("*.bdr")) == ["둘째 문서", "첫 문서"]


def test_two_people_saving_picks_keep_both(site, monkeypatch):
    import threading
    import time
    from DB import storage
    storage.save_custom_type("둘째 양식", ["성명"])
    real = storage.unpicked
    monkeypatch.setattr(storage, "unpicked", lambda: (real(), time.sleep(0.2))[0])
    jobs = [threading.Thread(target=storage.save_unpicked, args=({n: ["성명"]},)) for n in ("시험 양식", "둘째 양식")]
    [j.start() for j in jobs]
    [j.join() for j in jobs]
    assert real() == {"시험 양식": ["성명"], "둘째 양식": ["성명"]}


def test_uploads_are_removed_when_the_program_ends(tmp_path, monkeypatch):
    up = tmp_path / "up"
    monkeypatch.setattr(web_api, "UPLOADS", up)
    api = web_api.Api(type("S", (), {"default_out_dir": lambda self: tmp_path / "out"})())
    api.save_upload("b", "a.png", b"x")
    monkeypatch.setattr(web_app, "make_api", lambda: api)
    monkeypatch.setattr(web_app, "find_browser", lambda: "x")
    monkeypatch.setattr(web_app, "DIST", tmp_path)
    (tmp_path / "index.html").write_text("x")
    ran = []
    monkeypatch.setattr(web_app.subprocess, "run", lambda cmd, **k: ran.append(cmd))
    web_app.main()
    assert "--disable-extensions" in ran[0] and "--disable-sync" in ran[0]       # 확장 프로그램이 문서 화면을 읽지 못하게(결정 97)
    assert any(c.startswith("--host-resolver-rules=MAP * ~NOTFOUND") for c in ran[0])
    assert not up.exists()


def test_same_name_files_in_one_drop_do_not_overwrite_each_other(site):
    """폴더가 다른 같은 이름 파일을 한 번에 넣으면 둘 다 남아야 한다(하나가 사라지고 같은 문서를 두 번 읽음)."""
    a = site.api.save_upload("묶음", "신청서.png", b"first")
    b = site.api.save_upload("묶음", "신청서.png", b"second")
    assert Path(a).read_bytes() == b"first" and Path(b).read_bytes() == b"second"
    assert Path(a).name == Path(b).name == "신청서.png"
