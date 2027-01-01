"""가리기 화면이 부르는 서버 함수: 내보내기 mask와 가린 사본(FEAT-040, 결정 95). 값은 모두 가짜."""
import base64
import io
import itertools
import json
import threading

import openpyxl
import pypdfium2 as pdfium
import pytest

from Fuc.read_pipeline import read_pipeline as rp
from test_browser_save import field, files, own, site  # noqa: F401
from test_redact import _src

RRN, PHONE, ACCOUNT = "900101-1234567", "010-1234-5678", "110-234-567890"
SAFE = {"rrn": True, "phone": False, "account": False}


def ask(site, name, **b):
    return json.loads(site(name, b)[1])


@pytest.fixture
def docs(site):
    d = {"source": ["a.png"], "files": ["a.png"], "doc_name": "시험 양식", "new_type": False, "json_path": own(site, site.out / "a.bdr"),
         "fields": [field("주민등록번호", RRN), field("연락처", PHONE), field("계좌번호", ACCOUNT)]}
    return [d]


# ── 내보내기
@pytest.mark.parametrize("shape", ["doc", "field"])
@pytest.mark.parametrize("on", list(itertools.product([True, False], repeat=3)))
def test_every_choice_is_the_same_on_screen_and_in_file(site, docs, shape, on):
    mask = dict(zip(SAFE, on))
    seen = ask(site, "export_sheets", docs=docs, shape=shape, mask=mask)["ok"]
    data = site("export_file", {"docs": docs, "shape": shape, "force": False, "seen": seen, "mask": mask})[1]
    book = openpyxl.load_workbook(io.BytesIO(data))
    assert [[["" if c is None else c for c in x] for x in w.iter_rows(values_only=True)] for w in book] == [s["rows"] for s in seen]
    text = json.dumps(seen, ensure_ascii=False)
    assert [RRN not in text, PHONE not in text, ACCOUNT not in text] == list(on)


def test_default_mask_when_missing_or_partial(site, docs):
    base = ask(site, "export_sheets", docs=docs, shape="doc")["ok"]
    assert base == ask(site, "export_sheets", docs=docs, shape="doc", mask=SAFE)["ok"] and RRN not in str(base)
    assert RRN not in str(ask(site, "export_sheets", docs=docs, shape="doc", mask={"phone": True}))     # 빠진 것은 기본값


@pytest.mark.parametrize("mask", [{"rrn": "false"}, {"rrn": 0}, {"rrn": None}, {"rnn": True}, [], "rrn", False])
def test_bad_mask_is_refused(site, docs, mask):
    for name, extra in (("export_sheets", {"shape": "doc", "docs": docs}), ("export_file", {"shape": "doc", "docs": docs, "force": True, "seen": []}),
                        ("masked_copy", {"doc": docs[0]})):
        assert "가리기 선택이 잘못됐어요" in ask(site, name, mask=mask, **extra)["error"]


def test_file_made_with_another_mask_is_refused(site, docs):
    seen = ask(site, "export_sheets", docs=docs, shape="doc")["ok"]
    r = ask(site, "export_file", docs=docs, shape="doc", force=False, seen=seen, mask={**SAFE, "rrn": False})
    assert "화면의 표와 달라" in r["error"]


# ── 가린 사본
@pytest.fixture
def doc(site, docs, tmp_path, monkeypatch):
    monkeypatch.setattr(site.api.svc, "engine", type("E", (), {"get": lambda self: (None, None, None)})(), raising=False)
    monkeypatch.setattr(site.api.svc, "status", lambda: {"models_ok": True}, raising=False)
    path = site.api.save_upload("b", "위임장.pdf", _src(tmp_path).read_bytes())
    return {**docs[0], "source": ["위임장.pdf"], "files": [path]}


def test_copy_preview_is_drawn_from_the_file_to_save(site, doc):
    before = files(site)
    http, data = site("masked_copy", {"doc": doc, "mask": SAFE})
    r = json.loads(data)["ok"]
    assert http.getheader("Content-Type").startswith("application/json") and http.getheader("Cache-Control") == "no-store"
    assert r["count"] >= 1 and r["name"] == "위임장_가림.pdf"
    raw = base64.b64decode(r["pdf"])
    pdf = pdfium.PdfDocument(raw)
    assert len(pdf) == len(r["pages"]) == 1 and pdf[0].get_textpage().count_chars() == 0
    assert "비밀" not in str(pdf.get_metadata_dict()) and "위임장" not in str(pdf.get_metadata_dict())
    from Fuc.view.view import image_payload
    assert r["pages"][0] == image_payload(pdf[0].render(scale=150 / 72).to_pil(), 1240)
    assert files(site) == before            # 원본 그대로, 서버에 남는 것 없음


def test_copy_failure_leaves_nothing(site, doc, monkeypatch):
    from Fuc.redact import redact
    before = files(site)
    monkeypatch.setattr(redact, "piece_rects", lambda *a: 1 / 0)
    assert "error" in ask(site, "masked_copy", doc=doc, mask=SAFE)
    assert files(site) == before and not site.api._ocr_busy


def test_copy_is_refused_when_pages_do_not_match(site, doc, monkeypatch):
    from Fuc.redact import redact
    real = redact._page_images
    for wrong in (lambda p: real(p) * 2, lambda p: [i.resize((500, 500)) for i in real(p)]):
        monkeypatch.setattr(redact, "_page_images", wrong)
        assert "쪽 모양이 맞지 않아" in ask(site, "masked_copy", doc=doc, mask=SAFE)["error"]


def test_copy_of_several_files_keeps_order(site, doc, tmp_path):
    second = site.api.save_upload("b", "위임장_p2.pdf", _src(tmp_path).read_bytes())
    r = ask(site, "masked_copy", doc={**doc, "files": [*doc["files"], second]}, mask=SAFE)["ok"]
    assert len(r["pages"]) == 2


def test_copy_only_opens_uploads_of_this_result_folder(site, doc, tmp_path):
    outside = _src(tmp_path)
    for f in (outside, site.api.save_upload("b", "x", b"")[:-1] + "../../../src.pdf"):
        assert "올린 파일" in ask(site, "masked_copy", doc={**doc, "files": [str(f)]}, mask=SAFE)["error"]
    assert "원본 파일이 없어요" in ask(site, "masked_copy", doc={**doc, "files": []}, mask=SAFE)["error"]
    assert "결과 폴더" in ask(site, "masked_copy", doc={**doc, "json_path": str(tmp_path / "x.bdr")}, mask=SAFE)["error"]


def test_copy_reasons(site, doc):
    from pathlib import Path
    assert "하나 이상 고르세요" in ask(site, "masked_copy", doc=doc, mask=dict.fromkeys(SAFE, False))["error"]
    site.api.queue.append(object())         # 누군가 읽는 중
    assert "읽는 중" in ask(site, "masked_copy", doc=doc, mask=SAFE)["error"]
    site.api.queue.clear()
    Path(doc["files"][0]).unlink()
    assert "원본 파일이 없어" in ask(site, "masked_copy", doc=doc, mask=SAFE)["error"]


@pytest.mark.parametrize("source,want", [("김하늘 등본.png", "김하늘 등본_가림.pdf"), ("등본_p1.png", "등본_가림.pdf"),
                                         ("900101-1234567.pdf", "가린 사본.pdf"), ("위임장 01012345678.jpg", "가린 사본.pdf")])
def test_copy_name_never_carries_a_number(site, doc, source, want):
    assert ask(site, "masked_copy", doc={**doc, "source": [source]}, mask=SAFE)["ok"]["name"] == want


def test_copy_blocks_reading_while_it_runs(site, doc, monkeypatch):
    held = threading.Event()
    real = rp.read_pages
    monkeypatch.setattr(rp, "read_pages", lambda *a, **k: (held.set() if site.api._ocr_busy else None, real(*a, **k))[1])
    import bridgedocs as bd
    monkeypatch.setattr(bd, "read_pages", rp.read_pages)
    assert "ok" in ask(site, "masked_copy", doc=doc, mask=SAFE) and held.is_set()
