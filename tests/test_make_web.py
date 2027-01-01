"""문서 만들기를 화면이 부르는 길로(결정 149·150): 내 것만 받고, 저장하면 지우고, 기록에는 장수만."""
import io
import json
import os
import subprocess
import sys
import time
import zipfile

import pytest

import making
import web_api
from access import Caller, caller
from DB import accounts, audit
from DB.accounts import Account
from Fuc.make_doc import make_doc, to_pdf
from service import DesktopService
from test_browser_save import site  # noqa: F401
from test_make_doc import docx, para, run, texts

CSV = "성명,주민등록번호\n김가짜,900101-1234567\n이가짜,910202-2345678\n"
OTHER = Account(2, "staff", "이직원", "staff")


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_FORMS", str(tmp_path / "양식"))
    (tmp_path / "양식").mkdir()
    (tmp_path / "양식" / "위촉장.docx").write_bytes(docx(para(run("{{성명}} {{주민등록번호}}"))))
    accounts.prepare()
    accounts.add_account("admin", "김관리", "admin", "가짜비밀번호1234", first=True)
    a = web_api.Api(DesktopService.__new__(DesktopService))
    a.form = str(tmp_path / "양식" / "위촉장.docx")
    return a


def put(api, text=CSV, name="자료.csv"):
    return api.save_upload("b", name, text.encode())


def make(api, path, kind="docx", **more):
    seen = api.make_preview(path, api.form)
    return api.make_start(path, api.form, kind, seen["stamp"], **more)


def wait(api, id):
    for _ in range(400):
        s = api.make_status(id)
        if s["state"] != "working":
            return s
        time.sleep(0.02)
    raise AssertionError("끝나지 않음")


def log_rows():
    return [r for r in audit.audit_list(limit=100) if r["kind"] == "문서 만들기"]


def test_preview_then_make_then_delete(api):
    path = put(api)
    seen = api.make_preview(path, api.form)
    assert seen["count"] == 2 and seen["paragraphs"] == [[["김가짜", 0], [" ", None], ["900101-1234567", 1]]] and "rows" not in seen
    id = make(api, path)
    assert wait(api, id)["name"] == "위촉장 2장.zip"
    z = zipfile.ZipFile(io.BytesIO(api.make_file(id)))
    assert z.namelist() == ["문서1.docx", "문서2.docx"] and "".join(texts(z.read("문서2.docx"))) == "이가짜 910202-2345678"
    api.make_drop(id)
    with pytest.raises(ValueError, match="만든 문서가 없어요"):
        api.make_file(id)
    assert [(r["login_id"], r["target"], r["before"], r["after"]) for r in log_rows()] == [("admin", "2장", "", "")]


def test_one_document_is_not_zipped(api):
    id = make(api, put(api, CSV[: CSV.index("이가짜")]))
    assert wait(api, id)["name"] == "문서1.docx" and "".join(texts(api.make_file(id))) == "김가짜 900101-1234567"


def test_other_people_cannot_see_take_or_delete(api):
    path = put(api)
    id = make(api, path)
    wait(api, id)
    token = caller.set(Caller(OTHER, ""))
    try:
        for ask in (api.make_status, api.make_file):
            with pytest.raises(ValueError, match="만든 문서가 없어요"):
                ask(id)
        api.make_drop(id)
        with pytest.raises(ValueError, match="올린 파일만"):
            api.make_preview(path, api.form)
    finally:
        caller.reset(token)
    assert api.make_file(id)


def test_only_files_in_the_form_folder(api, tmp_path):
    (tmp_path / "밖.docx").write_bytes(docx(para(run("{{가}}"))))
    with pytest.raises(ValueError, match="양식 폴더"):
        api.make_preview(put(api), str(tmp_path / "밖.docx"))


def test_masked_value_must_be_allowed(api):
    path = put(api, "성명,주민등록번호\n김가짜,900101-*******\n")
    with pytest.raises(ValueError, match="가려진 번호"):
        make(api, path)
    assert wait(api, make(api, path, force=True))["state"] == "done"


def test_changed_form_is_refused(api):
    path = put(api)
    seen = api.make_preview(path, api.form)
    web_api.Path(api.form).write_bytes(docx(para(run("{{성명}}"))))
    with pytest.raises(ValueError, match="양식이 바뀌었어요"):
        api.make_start(path, api.form, "docx", seen["stamp"])


def test_logout_and_time_delete_the_file(api, monkeypatch):
    id = make(api, put(api))
    wait(api, id)
    api.forget_uploads(1)
    with pytest.raises(ValueError):
        api.make_file(id)
    monkeypatch.setattr(making, "KEEP_SECONDS", 0.05)
    id = make(api, put(api))
    wait(api, id)
    time.sleep(0.3)
    with pytest.raises(ValueError):
        api.make_file(id)


def test_no_record_no_file(api, monkeypatch):
    def broken(*a, **k):
        raise OSError("디스크")
    monkeypatch.setattr(making.audit, "logged", broken)
    id = make(api, put(api))
    assert wait(api, id)["state"] == "failed"
    with pytest.raises(ValueError):
        api.make_file(id)


def test_without_word_only_docx(api, monkeypatch):
    monkeypatch.setattr(to_pdf, "has_word", lambda: False)
    path = put(api)
    assert api.make_preview(path, api.form)["word"] is False
    with pytest.raises(ValueError, match="DOCX로만"):
        make(api, path, "pdf")


def fake_convert(fail):
    def convert(pairs, folder, cancelled):
        for i, (_, pdf) in enumerate(pairs):
            if i not in fail:
                pdf.write_bytes(b"%PDF")
            yield i, to_pdf.STUCK if i in fail else ""
    return convert


def test_failed_documents_are_named_and_the_rest_is_given(api, monkeypatch):
    monkeypatch.setattr(to_pdf, "has_word", lambda: True)
    monkeypatch.setattr(to_pdf, "convert", fake_convert({0}))
    id = make(api, put(api), "pdf")
    s = wait(api, id)
    assert s["failed"] == [{"n": 1, "reason": to_pdf.STUCK}] and s["name"] == "문서2.pdf" and log_rows()[0]["target"] == "1장"
    assert not (web_api.UPLOADS / "만들기" / id).exists()
    monkeypatch.setattr(to_pdf, "convert", fake_convert({0, 1}))
    assert wait(api, make(api, put(api), "pdf"))["state"] == "failed" and len(log_rows()) == 1


def test_file_comes_as_a_download_over_http(site, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("BD_FORMS", str(tmp_path / "양식"))
    (tmp_path / "양식").mkdir()
    form = tmp_path / "양식" / "위촉장.docx"
    form.write_bytes(docx(para(run("{{성명}}"))))
    path = site.api.save_upload("b", "자료.csv", CSV.encode())
    ask = lambda name, **body: site(name, body)  # noqa: E731
    seen = json.loads(ask("make_preview", path=path, template=str(form))[1])["ok"]
    id = json.loads(ask("make_start", path=path, template=str(form), kind="docx", stamp=seen["stamp"])[1])["ok"]
    wait(site.api, id)
    r, data = ask("make_file", id=id)
    assert r.getheader("Content-Type") == "application/octet-stream" and r.getheader("Cache-Control") == "no-store" and data[:2] == b"PK"


# ── Word를 다루는 부분: 가짜 PowerShell로 멈춤과 죽음을 흉내 낸다 ──
@pytest.fixture
def fake_word(monkeypatch, tmp_path):
    """script: 켤 때마다 차례로 쓸 파이썬 코드. jobs가 할 일 목록이다."""
    real, killed = subprocess.Popen, []

    def use(*scripts):
        left = list(scripts)

        def popen(cmd, **more):
            head = f"import json,time,sys,pathlib\njobs=json.load(open({cmd[-1]!r},encoding='utf-8'))\ndef say(*a): print(*a,flush=True)\ndef done(j): pathlib.Path(j['dst']).write_bytes(b'x'); say('D',j['n'])\n"
            return real([sys.executable, "-c", head + left.pop(0)], **more)
        monkeypatch.setattr(to_pdf.subprocess, "Popen", popen)
        monkeypatch.setattr(to_pdf.subprocess, "run", lambda cmd, **k: killed.append(cmd[-1]))
    use.killed = killed
    use.pairs = [(tmp_path / f"{i}.docx", tmp_path / f"{i}.pdf") for i in range(3)]
    return use


def test_stuck_document_is_skipped_and_our_word_is_closed(fake_word, tmp_path, monkeypatch):
    monkeypatch.setattr(to_pdf, "ONE_LIMIT", 1)
    fake_word("say('P',4242); done(jobs[0]); time.sleep(30)", "say('P',4243)\nfor j in jobs: done(j)")
    assert list(to_pdf.convert(fake_word.pairs, tmp_path)) == [(0, ""), (1, to_pdf.STUCK), (2, "")]
    assert fake_word.killed == ["4242"]


def test_word_that_dies_or_refuses_one_document(fake_word, tmp_path):
    fake_word("say('P',1); say('E',0); sys.exit(1)", "say('P',2)\nfor j in jobs: done(j)")
    assert list(to_pdf.convert(fake_word.pairs, tmp_path)) == [(0, to_pdf.BROKEN), (1, ""), (2, "")]


def test_document_that_kills_word_at_once_is_skipped(fake_word, tmp_path):
    fake_word("say('P',1); sys.exit(1)", "say('P',2)\nfor j in jobs: done(j)")
    assert list(to_pdf.convert(fake_word.pairs, tmp_path)) == [(0, to_pdf.BROKEN), (1, ""), (2, "")]


def test_word_that_never_starts_is_an_error(fake_word, tmp_path):
    fake_word("sys.exit(1)")
    with pytest.raises(ValueError, match="Word를 켜지 못했어요"):
        list(to_pdf.convert(fake_word.pairs, tmp_path))


def test_cancel_closes_word(fake_word, tmp_path):
    fake_word("say('P',7); done(jobs[0]); time.sleep(30)")
    got = []
    for n, _ in to_pdf.convert(fake_word.pairs, tmp_path, lambda: bool(got)):
        got.append(n)
    assert got == [0] and fake_word.killed == ["7"]


def test_cancel_while_word_is_starting_still_closes_it(fake_word, tmp_path):
    fake_word("time.sleep(1); say('P',9); time.sleep(30)")
    asked = []
    assert list(to_pdf.convert(fake_word.pairs, tmp_path, lambda: bool(asked) or asked.append(1))) == []
    assert fake_word.killed == ["9"]


@pytest.mark.skipif(os.name != "nt", reason="Windows에서만 Word를 쓴다")
def test_script_asks_word_not_to_run_macros():
    assert "AutomationSecurity = 3" in to_pdf.SCRIPT and "-Embedding" in to_pdf.SCRIPT


@pytest.mark.skipif(not to_pdf.has_word(), reason="Word가 없는 PC")
def test_real_word_makes_a_pdf_and_closes(tmp_path):
    """못 여는 문서 하나를 섞어도 나머지는 바뀌고, 우리가 켠 Word가 남지 않는다."""
    R = "http://schemas.openxmlformats.org"
    buf = io.BytesIO(docx(para(run("{{성명}}"))))
    with zipfile.ZipFile(buf, "a") as z:
        z.writestr("[Content_Types].xml", f'<Types xmlns="{R}/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", f'<Relationships xmlns="{R}/package/2006/relationships"><Relationship Id="r1" Type="{R}/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    (tmp_path / "깨짐.docx").write_bytes(b"x")
    (tmp_path / "가.docx").write_bytes(make_doc.fill(buf.getvalue(), ["김가짜"]))
    pairs = [(tmp_path / f"{n}.docx", tmp_path / f"{n}.pdf") for n in ("깨짐", "가")]
    words = []
    listen = to_pdf._listen
    with pytest.MonkeyPatch.context() as m:
        m.setattr(to_pdf, "_listen", lambda out, said: listen((words.append(x) or x for x in out), said))
        assert list(to_pdf.convert(pairs, tmp_path)) == [(0, to_pdf.BROKEN), (1, "")]
    import pymupdf
    assert "김가짜" in pymupdf.open(pairs[1][1])[0].get_text()
    pid = next(x.split()[1] for x in words if x[0] == "P")
    for _ in range(50):
        if pid not in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, errors="replace").stdout:
            return
        time.sleep(0.2)
    raise AssertionError("우리가 켠 Word가 남았다")
