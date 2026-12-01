"""작업 묶음 2-A: 칸 상자, A/B 경로, 두 조건 판정 (계획: docs/superpowers/plans/2026-12-01-bundle2a-engine.md)."""
import json

import pytest

from DB import storage
from DB.forms import custom_form, valid_box


# ── Task 1: 칸 상자 저장·검사 ──
def test_valid_box_accepts_ratios():
    box = {"page": 1, "x0": .1, "y0": .2, "x1": .5, "y1": .3}
    assert valid_box(box) == box


@pytest.mark.parametrize("bad", [
    None, {}, {"page": 0, "x0": 0, "y0": 0, "x1": .5, "y1": .5},
    {"page": 1, "x0": .6, "y0": 0, "x1": .5, "y1": .5},
    {"page": 1, "x0": 0, "y0": 0, "x1": 1.2, "y1": .5},
    {"page": 1, "x0": "a", "y0": 0, "x1": .5, "y1": .5},
    {"page": True, "x0": 0, "y0": 0, "x1": .5, "y1": .5},
])
def test_valid_box_rejects_bad(bad):
    assert valid_box(bad) is None


def test_custom_form_keeps_box_and_old_format():
    fm = custom_form("수료증", [
        {"label": "성명", "kind": "name", "box": {"page": 1, "x0": .1, "y0": .1, "x1": .4, "y1": .15}},
        {"label": "과정명", "box": {"page": 1, "x0": .9, "y0": 0, "x1": .1, "y1": .1}},
        "수료일"])
    assert fm["fields"]["성명"]["box"]["page"] == 1
    assert "box" not in fm["fields"]["과정명"]      # 뒤집힌 상자는 버림 → B경로
    assert fm["fields"]["수료일"]["kind"] == "date"


def test_save_custom_type_stores_boxes(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_CUSTOM", str(tmp_path / "forms.json"))
    box = {"page": 1, "x0": .1, "y0": .1, "x1": .4, "y1": .15}
    storage.save_custom_type("출장 신청서", ["신청자", "출장지"], boxes={"신청자": box, "출장지": {"page": 1}})
    saved = json.loads((tmp_path / "forms.json").read_text(encoding="utf-8"))["출장 신청서"]
    assert saved[0]["box"] == box and "box" not in saved[1]
    assert storage.custom_forms()["출장 신청서"]["fields"]["신청자"]["box"] == box


# ── Task 2: A경로 — 칸 상자 자리를 PaddleOCR로 읽기 ──
from Fuc.path_a_ocr.box_read import box_pixels, read_box  # noqa: E402


def test_box_pixels():
    assert box_pixels({"page": 1, "x0": .1, "y0": .2, "x1": .5, "y1": .3}, (1000, 2000)) == (100, 400, 500, 600)


def value_box(pdf, text):
    """합성 PDF에서 글자 text가 있는 자리의 칸 상자(비율)."""
    import pymupdf
    pg = pymupdf.open(pdf)[0]
    r = pg.search_for(text)[0]
    W, H = pg.rect.width, pg.rect.height
    return {"page": 1, "x0": (r.x0 - 4) / W, "y0": (r.y0 - 4) / H, "x1": (r.x1 + 4) / W, "y1": (r.y1 + 4) / H}


@pytest.fixture(scope="module")
def ocr():
    import bridgedocs as bd
    return bd.make_ocr()


@pytest.mark.gpu
def test_read_box_reads_only_the_box(tmp_path, cert_lines, ocr):
    from conftest import make_pdf
    import bridgedocs as bd
    pdf = make_pdf(cert_lines, tmp_path / "c.pdf")
    img = bd.load_pages([pdf])[0]
    box = value_box(pdf, "김하늘")
    assert read_box(ocr, img, box).replace(" ", "") == "김하늘"
    assert read_box(ocr, img, box, scale=2.5).replace(" ", "") == "김하늘"
    assert read_box(ocr, img, {"page": 1, "x0": .8, "y0": .9, "x1": .95, "y1": .97}) == ""


# ── Task 3: 판정 — 두 조건만, DOCX 예외, B경로는 항상 확인 ──
from Fuc.hallucination_check.verify import decide, zoom_second  # noqa: E402

NAME = {"label": "성명", "kind": "name"}


def L(lines):
    return [{"text": t, "x0": 0, "x1": 300, "y0": i * 20, "y1": i * 20 + 18, "cy": i * 20 + 9, "parts": []} for i, t in enumerate(lines)]


def test_auto_only_when_both_checks_pass(cert_lines):
    r = decide(NAME, "김하늘", "김하늘", L(cert_lines), path="A", is_docx=False)
    assert r["status"] == "auto" and r["checks"] == {"second": True, "page": True} and r["value"] == "김하늘"


def test_second_read_mismatch_is_review(cert_lines):
    r = decide(NAME, "김하늘", "김하놀", L(cert_lines), path="A", is_docx=False)
    assert r["status"] == "review" and "두 번째 판독" in r["reason"] and set(r["candidates"]) == {"김하늘", "김하놀"}
    assert r["checks"] == {"second": False, "page": True}


def test_value_not_on_page_is_review(cert_lines):
    r = decide(NAME, "박서준", "박서준", L(cert_lines), path="A", is_docx=False)
    assert r["status"] == "review" and r["checks"]["page"] is False and "페이지" in r["reason"]


def test_docx_needs_only_page_check(cert_lines):
    r = decide(NAME, "김하늘", None, L(cert_lines), path="A", is_docx=True)
    assert r["status"] == "auto" and r["checks"] == {"second": None, "page": True}


def test_b_path_is_always_review_but_checked(cert_lines):
    r = decide(NAME, "김하늘", "김하늘", L(cert_lines), path="B", is_docx=False)
    assert r["status"] == "review" and r["checks"] == {"second": True, "page": True}


def test_second_read_failure_is_review(cert_lines):
    r = decide(NAME, "김하늘", None, L(cert_lines), path="A", is_docx=False, second_failed=True)
    assert r["status"] == "review" and r["reason"] == "두 번째 판독 실패 — 확인하세요"


def test_empty_first_value_is_review(cert_lines):
    assert decide(NAME, "", "", L(cert_lines), path="A", is_docx=False)["status"] == "review"


def test_issuer_title_dropped_still_auto(cert_lines):
    issuer = {"label": "발급기관", "kind": "person"}
    r = decide(issuer, "한빛직업능력개발원장", "한빛직업능력개발원장", L(cert_lines), path="A", is_docx=False)
    assert r["status"] == "auto" and r["value"] == "한빛직업능력개발원"


@pytest.mark.parametrize("spec, want", [
    ({"label": "성명", "kind": "name"}, True), ({"label": "수료일", "kind": "date"}, True),
    ({"label": "증명서 번호", "kind": "number"}, True), ({"label": "발급기관", "kind": "text"}, True),
    ({"label": "과정명", "kind": "text"}, False)])
def test_zoom_second_targets(spec, want):
    assert zoom_second(spec) is want


# ── Task 4: 칸마다 A/B 경로, A경로는 PaddleOCR만 ──
import inspect  # noqa: E402

from Fuc.read_pipeline import read_pipeline as rp  # noqa: E402

BOX = {"page": 1, "x0": .1, "y0": .1, "x1": .4, "y1": .14}


class Calls:
    """가짜 모델: 불린 함수와 인자를 적어 둔다."""
    def __init__(self, monkeypatch, box_values, joint=None, box_error=None):
        self.log = []

        def read_box(ocr, img, box, scale=1):
            self.log.append(("read_box", box["x0"], scale))
            if box_error and box_error(box, scale):
                raise RuntimeError("GPU 메모리 부족")
            return box_values[box["x0"]]

        def qwen(name):
            def f(*a, **k):
                self.log.append((name,))
                if name == "joint_answers":
                    return joint or {}
                if name == "ask":
                    return ["수료증"]
                return "수료증"
            return f
        monkeypatch.setattr(rp, "read_box", read_box)
        for n in ("ask", "ask_text", "zoom_raw", "joint_answers"):
            monkeypatch.setattr(rp, n, qwen(n))

    def qwen_calls(self):
        return [c for c in self.log if c[0] != "read_box"]


def register(monkeypatch, tmp_path, fields):
    p = tmp_path / "forms.json"
    p.write_text(json.dumps({"수료증": fields}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("BD_CUSTOM", str(p))


def run(tmp_path, cert_lines):
    from conftest import make_pdf
    return rp.process_document([make_pdf(cert_lines, tmp_path / "c.pdf")], None, None, None)


def by_label(r):
    return {f["label"]: f for f in r["fields"]}


def test_fields_record_path(tmp_path, monkeypatch, cert_lines):
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": BOX}, {"label": "과정명", "kind": "text"}])
    Calls(monkeypatch, {.1: "김하늘"}, joint={"과정명": {"ans": "데이터 분석 실무 과정", "ans2": "데이터 분석 실무 과정"}})
    f = by_label(run(tmp_path, cert_lines))
    assert f["성명"]["path"] == "A" and f["성명"]["status"] == "auto" and f["성명"]["value"] == "김하늘"
    assert f["과정명"]["path"] == "B" and f["과정명"]["status"] == "review"
    assert f["과정명"]["checks"] == {"second": True, "page": True}


def test_a_path_never_calls_qwen(tmp_path, monkeypatch, cert_lines):
    box2 = {**BOX, "x0": .2}
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": BOX}, {"label": "과정명", "kind": "text", "box": box2}])
    calls = Calls(monkeypatch, {.1: "김하늘", .2: "데이터 분석 실무 과정"})
    r = run(tmp_path, cert_lines)
    assert calls.qwen_calls() == []
    assert ("read_box", .1, 1) in calls.log and ("read_box", .1, 2.5) in calls.log
    assert r["summary"] == {"auto": 2, "review": 0} and r["doc_name"] == "수료증"


def test_box_page_beyond_document_falls_back_to_b(tmp_path, monkeypatch, cert_lines):
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": {**BOX, "page": 3}}, {"label": "과정명", "kind": "text"}])
    Calls(monkeypatch, {}, joint={"성명": {"ans": "김하늘", "ans2": "김하늘"}, "과정명": {"ans": "데이터 분석 실무 과정", "ans2": None}})
    f = by_label(run(tmp_path, cert_lines))
    assert f["성명"]["path"] == "B" and f["성명"]["status"] == "review"
    assert f["성명"]["reason"].startswith("칸 상자 쪽이 문서에 없음")


def test_second_read_exception_marks_only_that_field(tmp_path, monkeypatch, cert_lines):
    box2 = {**BOX, "x0": .2}
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": BOX}, {"label": "과정명", "kind": "text", "box": box2}])
    Calls(monkeypatch, {.1: "김하늘", .2: "데이터 분석 실무 과정"}, box_error=lambda b, s: b["x0"] == .1 and s != 1)
    f = by_label(run(tmp_path, cert_lines))
    assert f["성명"]["status"] == "review" and f["성명"]["reason"] == "두 번째 판독 실패 — 확인하세요"
    assert f["과정명"]["status"] == "auto"


def test_empty_box_is_review(tmp_path, monkeypatch, cert_lines):
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": BOX}])
    Calls(monkeypatch, {.1: ""})
    f = by_label(run(tmp_path, cert_lines))
    assert f["성명"]["status"] == "review" and f["성명"]["value"] == ""


def test_process_document_has_no_want_or_mode():
    params = inspect.signature(rp.process_document).parameters
    assert "want" not in params and "mode" not in params


# ── Task 5: 기본 양식 6종 삭제 ──
from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def test_no_builtin_forms():
    import DB.forms as forms
    assert not (ROOT / "DB" / "기본 양식.json").exists()
    assert not hasattr(forms, "builtin_forms") and not hasattr(rp, "detect_doc_type")


def test_no_registered_forms_reads_as_new_type(tmp_path, monkeypatch, cert_lines):
    (tmp_path / "forms.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("BD_CUSTOM", str(tmp_path / "forms.json"))
    Calls(monkeypatch, {})
    monkeypatch.setattr(rp, "ask", lambda *a, **k: ['{"성명": "김하늘", "수료일": "2026년 10월 31일"}'] if "JSON" in a[3] else ["수료증"])
    r = run(tmp_path, cert_lines)
    assert "error" not in r and r["new_type"] and r["doc_name"] == "수료증"
    assert [f["path"] for f in r["fields"]] == ["B", "B"] and r["summary"]["auto"] == 0
