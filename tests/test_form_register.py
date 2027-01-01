"""양식 등록의 서버 부분(FEAT-038·SPEC-020, 결정 75·93). 값은 모두 가짜."""
import json
from types import SimpleNamespace

import pytest
from PIL import Image

import web_api
from DB import accounts, forms, storage
from Fuc.read_pipeline import read_pipeline as rp
from service import DesktopService

BOX = {"page": 1, "x0": .3, "y0": .08, "x1": .6, "y1": .12}
TITLE = [{"text": t, "page": 1, "x": .1, "y": .1 * i} for i, t in enumerate(["위임장", "성명", "생년월일", "위임 사유", "제출처", "유의사항"], 1)]
SIGN = {"text": "(서명 또는 인)", "page": 1, "x": .5, "y": .1}


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_CUSTOM", str(tmp_path / "양식.json"))
    monkeypatch.setattr(web_api, "UPLOADS", tmp_path / "up")
    monkeypatch.setattr(rp, "ocr_items", lambda ocr, path: [
        {"text": "위임장", "x0": 40, "x1": 60, "y0": 10, "y1": 30, "cx": 50, "cy": 20, "score": 1.0}])
    accounts.prepare()      # 양식은 관리자만 바꾸고 변경 기록을 적는다
    monkeypatch.setitem(accounts.SCRYPT, "n", 2)
    accounts.add_account("admin", "김관리", "admin", "가짜비밀번호1234", first=True)
    svc = DesktopService.__new__(DesktopService)
    svc.engine = SimpleNamespace(get=lambda: (None, None, None))
    svc.status = lambda: {"models_ok": True}
    return web_api.Api(svc)


def saved(name="위임장"):
    return json.loads(storage.custom_path().read_text(encoding="utf-8"))[name]


def field(label="성명", **k):
    return {"label": label, "kind": "name", **k}


# ── (가) 빈 서식
def test_blank_form_gives_pages_and_positions_and_leaves_no_file(api):
    import io
    b = io.BytesIO()
    Image.new("RGB", (100, 200), "white").save(b, "PNG")
    path = api.save_upload("a", "빈 서식.png", b.getvalue())
    r = api.blank_form([path])
    assert r["anchors"] == [{"text": "위임장", "page": 1, "x": .5, "y": .1}]
    assert [(p["w"], p["h"]) for p in r["pages"]] == [(100, 200)] and r["pages"][0]["src"]
    assert not [p for p in web_api.UPLOADS.rglob("*") if p.is_file()]


def test_blank_form_pdf_is_deleted_too(api):
    """Windows는 열려 있는 파일을 지우지 못한다: PDF를 다 읽은 뒤 닫혀 있어야 한다."""
    import pymupdf
    pdf = pymupdf.open()
    pdf.new_page(), pdf.new_page()
    path = api.save_upload("a", "빈 서식.pdf", pdf.tobytes())
    assert len(api.blank_form([path])["pages"]) == 2
    broken = api.save_upload("a", "깨짐.pdf", b"%PDF-1.4 xx")
    with pytest.raises(ValueError, match="열 수 없어요"):
        api.blank_form([broken])
    assert not [p for p in web_api.UPLOADS.rglob("*") if p.is_file()]


def test_blank_form_removes_file_even_when_it_cannot_be_read(api):
    path = api.save_upload("a", "깨짐.png", b"xx")
    with pytest.raises(ValueError, match="열 수 없어요"):
        api.blank_form([path])
    assert not [p for p in web_api.UPLOADS.rglob("*") if p.is_file()]


def test_blank_form_never_touches_files_outside_uploads(api, tmp_path):
    victim = tmp_path / "밖.png"
    Image.new("RGB", (10, 10)).save(victim)
    with pytest.raises(ValueError, match="올린 파일"):
        api.blank_form([str(victim)])
    assert victim.exists()


def test_blank_form_waits_for_no_one(api):
    path = api.save_upload("a", "빈.png", b"xx")
    api.queue.append(object())      # 문서를 읽는 중: OCR 하나를 둘이 같이 쓰지 않는다
    with pytest.raises(ValueError, match="읽는 중"):
        api.blank_form([path])


def test_reading_pages_leaves_no_image_in_temp(tmp_path, monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "t"))
    (tmp_path / "t").mkdir()
    Image.new("RGB", (100, 200)).save(tmp_path / "a.png")
    monkeypatch.setattr(rp, "ocr_items", lambda ocr, path: [])
    rp.read_pages([tmp_path / "a.png"], None)
    assert not list((tmp_path / "t").iterdir())


# ── 저장
def test_register_always_starts_trial_and_derives_words_and_printed(api):
    api.register_form("위임장", [field(box=BOX), field("생년월일", kind="date")], [*TITLE, SIGN])
    v = saved()
    assert v["trial_left"] == 5 and v["anchors"] == [*TITLE, SIGN]
    assert v["words"] == [a["text"] for a in [*TITLE, SIGN]]
    assert v["fields"][0] == {"label": "성명", "kind": "name", "box": BOX, "printed": ["(서명 또는 인)"]}
    with pytest.raises(TypeError):
        api.register_form("다른 위임장", [field()], TITLE, trial=False)
    assert not hasattr(api, "save_custom_type")       # 시험 기간 없이 저장하는 옛 길은 없다


def test_only_pages_with_boxes_are_kept(api):
    """안내 쪽(2쪽 유의사항 등)은 제출 문서에 없을 때가 많다: 그 글자까지 판별에 쓰면 제 양식을 못 찾는다(220장 중 92장)."""
    guide = [{"text": f"안내 {i}번", "page": 2, "x": .1, "y": .1 * i} for i in range(9)]
    api.register_form("위임장", [field(box=BOX)], [*TITLE, *guide])
    assert saved()["anchors"] == TITLE and saved()["words"] == [a["text"] for a in TITLE]
    api.register_form("상자 없는 양식", [field()], [*TITLE, *guide])        # 어느 쪽인지 모르면 모두 쓴다
    assert len(saved("상자 없는 양식")["words"]) == len(TITLE) + 9


def test_removed_text_is_gone_everywhere(api):
    api.register_form("위임장", [field(box=BOX)], [*TITLE, SIGN, {"text": "김하늘", "page": 1, "x": .45, "y": .1}], remove=["김하늘"])
    assert "김하늘" not in storage.custom_path().read_text(encoding="utf-8") and saved()["fields"][0]["printed"] == ["(서명 또는 인)"]


@pytest.mark.parametrize("second", ["성명", "성 명", " 성명 "])
def test_same_field_name_is_refused(api, second):
    with pytest.raises(ValueError, match="후견인 성명처럼 누구의 값인지"):
        api.register_form("위임장", [field(), field(second)], TITLE)
    assert not storage.custom_path().exists()


@pytest.mark.parametrize("box", [{**BOX, "x1": .2}, {**BOX, "x1": 1.2}, {"page": 1}, {**BOX, "page": 0}, "상자"])
def test_bad_box_names_the_field(api, box):
    with pytest.raises(ValueError, match="'생년월일' 칸의 상자"):
        api.register_form("위임장", [field(box=BOX), field("생년월일", box=box)], TITLE)
    assert not storage.custom_path().exists()


def test_box_on_page_that_cannot_be_aligned_is_refused(api):
    with pytest.raises(ValueError, match="2쪽"):
        api.register_form("위임장", [field(box=BOX), field("서명일", box={**BOX, "page": 2})], TITLE)
    with pytest.raises(ValueError, match="1쪽"):
        api.register_form("위임장", [field(box=BOX)], TITLE, remove=["위임장"])       # 빼고 나니 모자람
    with pytest.raises(ValueError, match="인쇄 글자"):
        api.register_form("위임장", [field()], [])


@pytest.mark.parametrize("anchors", [["위임장"], [{"text": "위임장"}], [{"text": "위임장", "page": 1, "x": "0", "y": 0}]])
def test_broken_anchors_are_refused(api, anchors):
    with pytest.raises(ValueError, match="인쇄 글자 위치"):
        api.register_form("위임장", [field()], anchors)


# ── (나) 확인을 끝낸 양식 모름 문서
def a(text, x, y, page=1):
    return {"text": text, "page": page, "x": x, "y": y}


DOC = {"doc_name": "위임장", "new_type": True, "page_sizes": [[1000, 1000], [1000, 1000]], "unread_pages": [2],
       "page_anchors": [*TITLE, a("김하늘", .4, .2), a("긷하늘", .41, .1), a("박서준", .4, .6), a("010-9876-5432", .4, .7), a("이도윤", .1, .1, 2)],
       "fields": [{"label": "성명", "kind": "name", "value": "김하늘", "status": "confirmed", "page": 1, "line_box": [300, 80, 600, 120]}]}


def test_proposal_has_positions_without_the_values_it_knows(api):
    p = api.propose_form(DOC)
    texts = [x["text"] for x in p["anchors"]]
    assert "김하늘" not in texts and "010-9876-5432" not in texts
    assert "긷하늘" not in texts            # 값 자리에 있는 글자는 잘못 읽었어도 뺀다
    assert "이도윤" not in texts            # 읽지 않은 쪽은 무엇이 값인지 모른다
    assert "박서준" in texts                # 칸으로 뽑히지 않은 이름은 남는다 → 화면에서 뺀다
    api.register_form(p["name"], p["fields"], p["anchors"], remove=["박서준"])
    text = storage.custom_path().read_text(encoding="utf-8")
    assert not [v for v in ("김하늘", "긷하늘", "박서준", "이도윤", "9876") if v in text] and saved()["trial_left"] == 5


def test_proposal_needs_positions(api):
    with pytest.raises(ValueError, match="다시 읽은 뒤"):
        api.propose_form({k: v for k, v in DOC.items() if k != "page_anchors"})


@pytest.mark.parametrize("remove", [[], ["성명"]])
def test_preview_is_exactly_what_is_saved(api, remove):
    """화면의 '저장할 글자' 목록 = 양식 파일에 남는 글자(상자가 없는 2쪽 글자는 둘 다 없음)."""
    guide = [a(f"안내 {i}번", .1, .1 * i, 2) for i in range(9)]
    fields, anchors = [field(box=BOX), field("생년월일")], [*TITLE, a("접수번호", .1, .9), *guide, SIGN, SIGN]
    seen = api.form_texts(fields, anchors)
    assert seen == {"texts": [x["text"] for x in [*TITLE, a("접수번호", .1, .9), SIGN]], "printed": {"성명": ["(서명 또는 인)", "(서명 또는 인)"]}, "title": ""}
    api.register_form("위임장", fields, anchors, remove)
    assert saved()["words"] == [t for t in seen["texts"] if t not in remove]
    assert saved()["fields"][0]["printed"] == seen["printed"]["성명"]


def test_field_without_name_is_refused(api):
    with pytest.raises(ValueError, match="2번째 칸의 이름"):
        api.register_form("위임장", [field(), field(" ", box=BOX)], TITLE)
    assert not storage.custom_path().exists()


def test_form_list_and_delete(api):
    api.register_form("위임장", [field(box=BOX), field("생년월일")], TITLE)
    storage.save_custom_type("예전 양식", ["성명"])
    assert api.form_list() == [{"name": "위임장", "fields": 2, "boxed": 1, "trial_left": 5}, {"name": "예전 양식", "fields": 1, "boxed": 0, "trial_left": 0}]
    api.delete_form("위임장")
    assert [f["name"] for f in api.form_list()] == ["예전 양식"]
    with pytest.raises(ValueError, match="없어요"):
        api.delete_form("위임장")


def test_reading_result_carries_positions(monkeypatch):
    line = {"text": "위임장 성명", "x0": 0, "x1": 100, "y0": 0, "y1": 20, "parts": [
        {"text": "위임장", "x0": 0, "x1": 40, "y0": 0, "y1": 20}, {"text": "성명", "x0": 60, "x1": 100, "y0": 0, "y1": 20}]}
    assert forms.page_anchors([[line], None], [(200, 100), (200, 100)]) == [
        {"text": "위임장", "page": 1, "x": .1, "y": .1}, {"text": "성명", "page": 1, "x": .4, "y": .1}]
