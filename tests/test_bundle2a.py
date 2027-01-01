"""작업 묶음 2-A: 칸 상자, A/B 경로, 두 조건 판정 (계획: docs/superpowers/plans/2026-12-01-bundle2a-engine.md)."""
import json
import time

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
    with pytest.raises(ValueError, match="'출장지' 칸의 상자"):
        storage.save_custom_type("출장 신청서", ["신청자", "출장지"], boxes={"신청자": box, "출장지": {"page": 1}})
    storage.save_custom_type("출장 신청서", ["신청자", "출장지"], boxes={"신청자": box})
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
    r = decide(NAME, "김하늘", "김하늘", L(cert_lines), path="A")
    assert r["status"] == "auto" and r["checks"] == {"second": True, "page": True} and r["value"] == "김하늘"


def test_second_read_mismatch_is_review(cert_lines):
    r = decide(NAME, "김하늘", "김하놀", L(cert_lines), path="A")
    assert r["status"] == "review" and "두 번째 판독" in r["reason"] and set(r["candidates"]) == {"김하늘", "김하놀"}
    assert r["checks"] == {"second": False, "page": True}


def test_value_not_on_page_is_review(cert_lines):
    r = decide(NAME, "박서준", "박서준", L(cert_lines), path="A")
    assert r["status"] == "review" and r["checks"]["page"] is False and "페이지" in r["reason"]


def test_b_path_is_always_review_but_checked(cert_lines):
    r = decide(NAME, "김하늘", "김하늘", L(cert_lines), path="B")
    assert r["status"] == "review" and r["checks"] == {"second": True, "page": True}


def test_second_read_failure_is_review(cert_lines):
    r = decide(NAME, "김하늘", None, L(cert_lines), path="A", second_failed=True)
    assert r["status"] == "review" and r["reason"] == "두 번째 판독 실패 — 확인하세요"


def test_empty_first_value_is_review(cert_lines):
    assert decide(NAME, "", "", L(cert_lines), path="A")["status"] == "review"


def test_issuer_title_dropped_still_auto(cert_lines):
    issuer = {"label": "발급기관", "kind": "person"}
    r = decide(issuer, "한빛직업능력개발원장", "한빛직업능력개발원장", L(cert_lines), path="A")
    assert r["status"] == "auto" and r["value"] == "한빛직업능력개발원"


@pytest.mark.parametrize("spec, want", [
    ({"label": "성명", "kind": "name"}, True), ({"label": "수료일", "kind": "date"}, True),
    ({"label": "증명서 번호", "kind": "number"}, True), ({"label": "발급기관", "kind": "text"}, True),
    ({"label": "주소", "kind": "text"}, True), ({"label": "소재지", "kind": "text"}, True),
    ({"label": "과정명", "kind": "text"}, False)])
def test_zoom_second_targets(spec, want):
    assert zoom_second(spec) is want


# ── Task 4: 칸마다 A/B 경로, A경로는 PaddleOCR만 ──
import inspect  # noqa: E402

from Fuc.read_pipeline import read_pipeline as rp  # noqa: E402

BOX = {"page": 1, "x0": .1, "y0": .1, "x1": .4, "y1": .14}


class Calls:
    """가짜 모델: 불린 함수와 인자를 적어 둔다."""
    def __init__(self, monkeypatch, box_values, joint=None, box_error=None, zoom=None, info=None):
        self.log = []

        def read_box_info(ocr, img, box, scale=1, cands=False):
            self.log.append(("read_box", box["x0"], scale))
            if box_error and box_error(box, scale):
                raise RuntimeError("GPU 메모리 부족")
            return {"text": box_values[box["x0"]], "score": 0.99, "edge": False, "cands": None, **(info or {}).get((box["x0"], scale), {})}

        def qwen(name):
            def f(*a, **k):
                self.log.append((name,))
                if name == "joint_answers":
                    return joint or {}
                if name == "zoom_raw":
                    return (zoom or {}).get(round(a[3]["x0"] / a[2].width, 2), "")
                if name == "ask":
                    return ["수료증"]
                return "수료증"
            return f
        monkeypatch.setattr(rp, "read_box_info", read_box_info)
        monkeypatch.setattr(rp, "find_transform", lambda *a: (1, 0, 0, 0))      # 자리 맞추기는 test_paper_size.py에서 본다
        for n in ("ask", "zoom_raw", "joint_answers"):
            monkeypatch.setattr(rp, n, qwen(n))

    def qwen_calls(self):
        return [c for c in self.log if c[0] != "read_box"]


def register(monkeypatch, tmp_path, fields):
    p = tmp_path / "forms.json"
    p.write_text(json.dumps({"수료증": fields}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("BD_CUSTOM", str(p))
    monkeypatch.setattr("Fuc.read_pipeline.read_pipeline.title_state", lambda *a: "same")      # 제목 규칙은 test_title_exact.py에서 본다


def run(tmp_path, cert_lines):
    from conftest import make_pdf
    return rp.process_document([make_pdf(cert_lines, tmp_path / "c.pdf")], None, None, None)


def by_label(r):
    return {f["label"]: f for f in r["fields"]}


def test_fields_record_path(tmp_path, monkeypatch, cert_lines):
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": BOX}, {"label": "과정명", "kind": "text"}])
    Calls(monkeypatch, {.1: "김하늘"}, joint={"과정명": {"ans": "데이터 분석 실무 과정", "ans2": "데이터 분석 실무 과정"}}, zoom={.1: "김하늘"})
    f = by_label(run(tmp_path, cert_lines))
    assert f["성명"]["path"] == "A" and f["성명"]["status"] == "auto" and f["성명"]["value"] == "김하늘"
    assert f["과정명"]["path"] == "B" and f["과정명"]["status"] == "review"
    assert f["과정명"]["checks"] == {"second": True, "page": True}


def test_a_path_second_read_qwen_only_for_zoom_fields(tmp_path, monkeypatch, cert_lines):
    """2026-12-02: 이름·번호·날짜·기관·주소 칸의 두 번째 판독은 같은 상자를 확대해 Qwen에(OCR 힌트 없이), 나머지는 확대 PaddleOCR."""
    box2 = {**BOX, "x0": .2}
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": BOX}, {"label": "과정명", "kind": "text", "box": box2}])
    calls = Calls(monkeypatch, {.1: "김하늘", .2: "데이터 분석 실무 과정"}, zoom={.1: "김하늘"})
    r = run(tmp_path, cert_lines)
    assert calls.qwen_calls() == [("zoom_raw",)]
    assert ("read_box", .1, 2.5) not in calls.log and ("read_box", .2, 2.5) in calls.log
    assert r["summary"] == {"auto": 2, "review": 0} and r["doc_name"] == "수료증"


def test_zoom_field_qwen_disagrees_is_review(tmp_path, monkeypatch, cert_lines):
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": BOX}])
    Calls(monkeypatch, {.1: "김하늘"}, zoom={.1: "김하눌"})
    f = by_label(run(tmp_path, cert_lines))
    assert f["성명"]["status"] == "review" and f["성명"]["checks"]["second"] is False


def test_text_on_box_edge_is_review(tmp_path, monkeypatch, cert_lines):
    register(monkeypatch, tmp_path, [{"label": "과정명", "kind": "text", "box": BOX}])
    Calls(monkeypatch, {.1: "데이터 분석 실무 과정"}, info={(.1, 1): {"edge": True}})
    f = by_label(run(tmp_path, cert_lines))
    assert f["과정명"]["status"] == "review" and f["과정명"]["reason"] == "글자가 칸 상자 가장자리에 걸림 — 확인하세요"


def test_low_ocr_confidence_is_review_for_plain_fields(tmp_path, monkeypatch, cert_lines):
    register(monkeypatch, tmp_path, [{"label": "과정명", "kind": "text", "box": BOX}])
    Calls(monkeypatch, {.1: "데이터 분석 실무 과정"}, info={(.1, 2.5): {"score": 0.6}})
    f = by_label(run(tmp_path, cert_lines))
    assert f["과정명"]["status"] == "review" and f["과정명"]["reason"] == "OCR 확신도가 낮음 — 확인하세요"


def test_printed_text_in_box_is_removed(tmp_path, monkeypatch, cert_lines):
    register(monkeypatch, tmp_path, [{"label": "과정명", "kind": "text", "box": BOX, "printed": ["(서명 또는 인)"]}])
    Calls(monkeypatch, {.1: "데이터 분석 실무 과정 (서명 또는 인)"})
    f = by_label(run(tmp_path, cert_lines))
    assert f["과정명"]["value"] == "데이터 분석 실무 과정" and f["과정명"]["status"] == "auto"


def test_only_printed_text_is_review(tmp_path, monkeypatch, cert_lines):
    register(monkeypatch, tmp_path, [{"label": "과정명", "kind": "text", "box": BOX, "printed": ["(서명 또는 인)"]}])
    Calls(monkeypatch, {.1: "(서명 또는"})
    f = by_label(run(tmp_path, cert_lines))
    assert f["과정명"]["status"] == "review" and f["과정명"]["reason"] == "빈칸으로 보여요" and f["과정명"]["value"] == ""


def test_box_page_beyond_document_is_empty_review(tmp_path, monkeypatch, cert_lines):
    """결정 78: 상자의 쪽이 문서에 없으면 모델에 묻지 않고 빈 값·확인 필요. 다른 쪽 사람의 값이 들어가지 않게."""
    from Fuc.export.export import decide, decide_all
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": {**BOX, "page": 3}}, {"label": "과정명", "kind": "text"},
                                     {"label": "신청인", "kind": "name", "box": BOX}])
    Calls(monkeypatch, {.1: "김하늘"}, joint={"성명": {"ans": "김하늘", "ans2": "김하늘"}, "과정명": {"ans": "데이터 분석 실무 과정", "ans2": None}},
          zoom={.1: "김하늘"})
    asked, joint = [], rp.joint_answers
    monkeypatch.setattr(rp, "joint_answers", lambda m, p, fm, keys, *a: asked.append(keys) or joint(m, p, fm, keys, *a))
    r = run(tmp_path, cert_lines)
    f = by_label(r)
    assert asked == [{0: ["과정명"]}]
    assert (f["성명"]["value"], f["성명"]["status"], f["성명"]["candidates"], f["성명"]["line_box"]) == ("", "review", [], None)
    assert f["성명"]["reason"].startswith("칸 상자 쪽이 문서에 없음")
    assert (f["과정명"]["value"], f["과정명"]["source_of_box"]) == ("데이터 분석 실무 과정", "AI")
    assert (f["신청인"]["value"], f["신청인"]["status"]) == ("김하늘", "auto")
    after = by_label(decide_all(r))
    assert after["성명"]["status"] == "review" and after["과정명"]["status"] == "confirmed"
    typed = decide(f["성명"], "이바다", "edited")       # 직원이 직접 넣기
    assert (typed["value"], typed["status"], typed["read_value"]) == ("이바다", "edited", "")


def test_all_box_pages_missing_reads_nothing(tmp_path, monkeypatch, cert_lines):
    register(monkeypatch, tmp_path, [{"label": n, "kind": "name", "box": {**BOX, "page": 2}} for n in ("성명", "신청인")])
    calls = Calls(monkeypatch, {})
    r = run(tmp_path, cert_lines)
    assert calls.log == [] and r["summary"] == {"auto": 0, "review": 2} and [f["value"] for f in r["fields"]] == ["", ""]


def test_second_read_exception_marks_only_that_field(tmp_path, monkeypatch, cert_lines):
    box2 = {**BOX, "x0": .2}
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": BOX}, {"label": "과정명", "kind": "text", "box": box2}])
    Calls(monkeypatch, {.1: "김하늘", .2: "데이터 분석 실무 과정"}, box_error=lambda b, s: b["x0"] == .2 and s != 1, zoom={.1: "김하늘"})
    f = by_label(run(tmp_path, cert_lines))
    assert f["과정명"]["status"] == "review" and f["과정명"]["reason"] == "두 번째 판독 실패 — 확인하세요"
    assert f["성명"]["status"] == "auto"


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


# ── 2026-12-02 220장 측정 뒤: 양식 판별은 서식 고유 글자로, 확실하지 않으면 '양식 모름'(B경로) ──
from Fuc.path_a_ocr.box_read import strip_printed  # noqa: E402


def _lines(*texts):
    return [[{"text": t} for t in texts]]


def _fm(words, labels=("성명", "주소")):
    return {"words": list(words), "fields": {k: {} for k in labels}}


def test_form_match_ignores_words_shared_by_all_forms():
    forms = {"병역증서": _fm(["병역증서 발급 신청서", "성명 주소"]), "등초본": _fm(["주민등록표 열람 교부 신청서", "성명 주소"])}
    name, ranked = rp.match_form(_lines("주민등록표 열람 또는 등ㆍ초본 교부 신청서", "성명 주소"), forms)
    assert name == "등초본" and ranked[0][0] == "등초본"


def test_form_match_unknown_when_top_two_close_or_low():
    forms = {"가": _fm(["가나다 신청서 라마바"]), "나": _fm(["가나다 신청서 사아자"])}
    assert rp.match_form(_lines("가나다 신청서 라마바 사아자"), forms)[0] is None      # 1·2등 차이 없음
    assert rp.match_form(_lines("전혀 다른 문서"), forms)[0] is None                    # 1등 점수 낮음


def test_unknown_form_reads_b_path_without_auto(tmp_path, monkeypatch, cert_lines):
    p = tmp_path / "forms.json"
    p.write_text(json.dumps({"매매계약서": {"fields": [{"label": "성명", "kind": "name", "box": BOX}], "words": ["부동산 매매계약서 매도인"]}},
                            ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("BD_CUSTOM", str(p))
    calls = Calls(monkeypatch, {.1: "김하늘"})
    monkeypatch.setattr(rp, "ask", lambda *a, **k: ['{"성명": "김하늘"}'] if "JSON" in a[3] else [""])
    r = run(tmp_path, cert_lines)
    assert r["form_match"]["status"] == "unknown" and r["new_type"] and r["doc_name"] == "이름 없는 문서"
    assert r["summary"]["auto"] == 0 and all(f["path"] == "B" for f in r["fields"])
    assert ("read_box", .1, 1) not in calls.log


@pytest.mark.parametrize("raw, printed, want", [
    ("김하늘 (서명 또는 인)", ["(서명 또는 인)"], "김하늘"),
    ("(서명또는 김하늘", ["(서명 또는 인)"], "김하늘"),            # OCR이 띄어쓰기·일부만 읽어도
    ("900101-1234567", ["-"], "900101-1234567"),                    # 기호 한 글자는 값의 일부일 수 있어 둔다
    ("(시·도)", ["(시·도)"], ""),
])
def test_strip_printed(raw, printed, want):
    assert strip_printed(raw, printed) == want


def test_storage_keeps_words_and_printed(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_CUSTOM", str(tmp_path / "forms.json"))
    from DB.storage import custom_forms, custom_types, save_custom_type
    save_custom_type("위임장", ["성명"], boxes={"성명": BOX}, words=["인감증명서 발급 위임장"], printed={"성명": ["(서명 또는 날인)"]})
    fm = custom_forms()["위임장"]
    assert fm["words"] == ["인감증명서 발급 위임장"] and fm["fields"]["성명"]["printed"] == ["(서명 또는 날인)"]
    assert custom_types() == {"위임장": ["성명"]}


# ── 2026-12-02 방법 1: 스캔 페이지를 등록 서식 자리에 맞춘 뒤 상자를 자른다 ──
from Fuc.path_a_ocr.align import ALIGN_MIN, find_transform  # noqa: E402

_WORDS = ["가나", "다라", "마바", "사아", "자차", "카타", "파하", "거너"]
_ANCH = [{"text": t, "page": 1, "x": .1 + .1 * i, "y": .1 + .1 * (i % 3)} for i, t in enumerate(_WORDS)]


def _page_lines(anchors, size, dx, dy, deg):
    import math
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    out = []
    for a in anchors:
        x, y = a["x"] * size[0], a["y"] * size[1]
        u, v = c * x - s * y + dx, s * x + c * y + dy
        out.append({"text": a["text"], "parts": [{"text": a["text"], "x0": u - 20, "x1": u + 20, "y0": v - 8, "y1": v + 8}]})
    return out


def test_find_transform_recovers_shift_and_rotation():
    size = (1000, 1400)
    m = find_transform(_page_lines(_ANCH, size, 9, -7, 1.2), _ANCH, 1, size)
    assert m is not None and abs(m[2] - 9) < 1 and abs(m[3] + 7) < 1


def test_find_transform_fails_without_enough_anchors():
    size = (1000, 1400)
    few = _ANCH[:ALIGN_MIN - 1]
    assert find_transform(_page_lines(few, size, 3, 3, 0), few, 1, size) is None


def test_align_failure_sends_a_fields_to_review(tmp_path, monkeypatch, cert_lines):
    p = tmp_path / "forms.json"
    p.write_text(json.dumps({"수료증": {"fields": [{"label": "과정명", "kind": "text", "box": BOX}], "anchors": _ANCH}},
                            ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("BD_CUSTOM", str(p))
    monkeypatch.setattr("Fuc.read_pipeline.read_pipeline.title_state", lambda *a: "same")
    Calls(monkeypatch, {.1: "데이터 분석 실무 과정"})
    monkeypatch.setattr(rp, "find_transform", find_transform)
    f = by_label(run(tmp_path, cert_lines))
    assert f["과정명"]["status"] == "review" and f["과정명"]["reason"] == "페이지를 서식 자리에 맞추지 못함 — 확인하세요"


# ── 2026-12-02 방법 2: 번호 칸 형식 검사(맞지 않으면 확인 필요로만, 값은 고치지 않음) ──
@pytest.mark.parametrize("label, value, bad", [
    ("연락처", "02-321-2337", False), ("연락처", "02=321-2337", True), ("휴대전화번호", "010-1234-567", True),
    ("주민등록번호", "920612-1445267", False), ("주민등록번호", "920612-144526", True),
    ("사업자등록번호", "421-61-78625", False), ("사업자등록번호", "421-6l-78625", True),
    ("등록번호", "190너 4311", False), ("주소", "서울 중구 1-2", False),
])
def test_id_format(label, value, bad):
    from Fuc.hallucination_check.verify import id_format_bad
    assert id_format_bad({"label": label}, value) is bad


def test_bad_number_format_is_review_and_value_kept(tmp_path, monkeypatch, cert_lines):
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": {**BOX, "x0": .2}}, {"label": "연락처", "kind": "text", "box": BOX}])
    Calls(monkeypatch, {.1: "02=321-2337", .2: "김하늘"}, zoom={.2: "김하늘"})
    f = by_label(run(tmp_path, cert_lines))
    assert f["연락처"]["status"] == "review" and f["연락처"]["value"] == "02=321-2337"
    assert f["연락처"]["reason"] == "번호 형식이 맞지 않음 — 확인하세요"


# 주소 칸은 띄어쓰기·쉼표 차이를 같은 값으로 본다(2026-12-02 사용자 결정). 값은 읽은 그대로 둔다.
@pytest.mark.parametrize("label, first, second, same", [
    ("주소", "서울특별시 중구 세종대로 110, 3층", "서울특별시중구 세종대로110 3층", True),
    ("소재지", "경기도 수원시, 팔달구", "경기도 수원시，팔달구", True),
    ("주소", "제주시 연북로 12", "제주시 연복로 12", False),
    ("과정명", "기초, 심화", "기초 심화", False),
])
def test_address_ignores_space_and_comma(label, first, second, same):
    from Fuc.hallucination_check.verify import same_value
    assert same_value({"label": label, "kind": "text"}, first, second) is same


def test_address_value_kept_as_read():
    r = decide({"label": "주소", "kind": "text"}, "중구 세종대로 110, 3층", "중구 세종대로110 3층",
               L(["주소 중구 세종대로 110, 3층"]), path="A")
    assert r["status"] == "auto" and r["value"] == "중구 세종대로 110, 3층"


def test_same_file_name_in_later_job_does_not_overwrite_result(tmp_path, monkeypatch):
    import web_api
    monkeypatch.setattr(web_api, "UPLOADS", tmp_path / "up")
    monkeypatch.setenv("BD_OUT", str(tmp_path / "out"))
    from service import DesktopService

    class Engine:
        def get(self):
            return None, None, None
    svc = DesktopService(tmp_path, engine=Engine(), process=lambda paths, *a, **k: {"fields": [], "source": [str(paths[0])]})
    monkeypatch.setattr(svc, "status", lambda: {"models_ok": True})
    api = web_api.Api(svc)
    for batch in ("a", "b"):
        n = api.read_events()["next"]
        api.read_start([api.save_upload(batch, "신청서.png", b"x")])
        for _ in range(200):
            if any(e["type"] == "finished" for e in api.read_events()["events"][n:]):
                break
            time.sleep(0.02)
    names = [Path(e["doc"]["json_path"]).name for e in api.read_events()["events"] if e["type"] == "done"]
    assert len(set(names)) == 2 and not [n for n in names if "신청서" in n]      # 이름에 사람 이름이 들어갈 수 있어 파일 이름으로 쓰지 않는다
