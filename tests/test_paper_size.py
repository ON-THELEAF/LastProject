"""2026-12-31 승인한 엔진 변경(결정 141~143): 종이 크기 맞추기, 이름의 성씨 검사, 양식 정보의 제목. 값은 모두 가짜."""
import json

import pytest
from PIL import Image, ImageDraw

from DB import forms, storage
from Fuc.export.export import decide_all
from Fuc.hallucination_check.verify import R_SURNAME, decide, stuck_problem
from Fuc.path_a_ocr.align import find_transform, to_page, warp
from Fuc.read_pipeline import read_pipeline as rp

SIZE = (1000, 1400)
WORDS = ["가나", "다라", "마바", "사아", "자차", "카타", "파하", "거너", "더러"]
ANCHORS = [{"text": t, "page": 1, "x": .1 + .35 * (i % 3), "y": .1 + .35 * (i // 3)} for i, t in enumerate(WORDS)]


def page(sx=1.0, sy=None, dx=0, dy=0, deg=0.0, shear=0.0, anchors=ANCHORS, off={}):
    """등록 서식을 이만큼 줄이고 밀고 기울인 쪽의 OCR 글자. off: {글자: 더 어긋난 px}."""
    import math
    sy = sx if sy is None else sy
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    out = []
    for a in anchors:
        x, y = a["x"] * SIZE[0] * sx + shear * a["y"] * SIZE[1], a["y"] * SIZE[1] * sy
        u, v = c * x - s * y + dx + off.get(a["text"], 0), s * x + c * y + dy
        out.append({"text": a["text"], "x0": u - 20, "x1": u + 20, "y0": v - 8, "y1": v + 8})
    return out


# ── 1. 종이 크기 맞추기
@pytest.mark.parametrize("sx,sy,deg", [(.96, .96, 0), (.92, .92, 1.2), (1.03, 1.03, -.8), (1.0, 1.0, 0)])
def test_box_lands_on_the_shrunken_place(sx, sy, deg):
    m = find_transform(page(sx, sy, 21, 28, deg), ANCHORS, 1, SIZE)
    want = page(sx, sy, 21, 28, deg, anchors=[{"text": "값", "x": .7, "y": .6}])[0]
    x0, y0, x1, y1 = to_page(m, (690, 830, 710, 850))
    assert abs((x0 + x1) / 2 - (want["x0"] + want["x1"]) / 2) <= 1 and abs((y0 + y1) / 2 - (want["y0"] + want["y1"]) / 2) <= 1


def test_warp_brings_the_value_back_to_the_form():
    img = Image.new("RGB", SIZE, "white")
    ImageDraw.Draw(img).rectangle((700 * .96 + 21, 840 * .96 + 28, 720 * .96 + 21, 860 * .96 + 28), fill="black")
    back = warp(img, find_transform(page(.96, .96, 21, 28), ANCHORS, 1, SIZE))
    assert back.size == SIZE and back.getpixel((710, 850))[0] < 60 and back.getpixel((690, 850))[0] > 200


@pytest.mark.parametrize("lines", [
    page(.88), page(1.07), page(.96, .88), page(1.07, 1.0),      # 90~105% 밖
    page(.955, .985),                                           # 가로와 세로 크기가 3% 다름(맞추지 않고 확인 필요)
    page(.96, shear=.05),                                       # 찌그러짐
    page(.96, anchors=ANCHORS[:5]),                             # 기준 글자 부족
    page(.96, off={"가나": 40, "마바": -60, "카타": 90, "더러": -45}),      # 어긋난 짝이 많음
], ids=["88%", "107%", "세로 88%", "가로 107%", "가로세로 3% 차이", "찌그러짐", "부족", "어긋남"])
def test_page_that_cannot_be_trusted_is_not_aligned(lines):
    assert find_transform(lines, ANCHORS, 1, SIZE) is None


def test_form_without_anchors_goes_to_review():
    img = Image.new("RGB", SIZE, "white")
    assert rp.align_page({"anchors": []}, img, page(), 1) == (img, None, True)


# ── 2. 이름의 첫 글자
def name(value, label="성명", kind="name"):
    return stuck_problem({"label": label, "kind": kind}, value)


@pytest.mark.parametrize("value", ["염민재", "김하늘", "남궁민", "황보라", "제갈길동", "선우진", "독고영", "이 순신"])
def test_known_surname_passes(value):
    assert name(value) == ""


@pytest.mark.parametrize("value", ["영민재", "John Smith", "흐엉", "믾수진"])
def test_unknown_surname_goes_to_review(value):
    assert name(value) == R_SURNAME


@pytest.mark.parametrize("label", ["기관명", "의료기관 명칭", "중개사 상호", "사업장명", "금융회사", "증권사", "취급금고", "대학명", "사업자명", "의사 소속기관"])
def test_organization_names_are_not_checked(label):
    assert name("믿음내과의원", label) == ""


@pytest.mark.parametrize("label", ["사업자 성명", "학교장 성명", "법인 신청인 대표자", "성명(명칭)", "위임받는 사람 이름", "명의인"])
def test_person_fields_with_organization_words_are_checked(label):
    assert name("영민재", label) == R_SURNAME


def test_surname_check_keeps_the_value():
    spec, lines = {"label": "성명", "kind": "name"}, [{"text": "영민재", "x0": 0, "y0": 0, "x1": 9, "y1": 9}]
    r = decide(spec, "영민재", "영민재", lines, path="A")
    assert (r["value"], r["status"], r["reason"]) == ("영민재", "review", R_SURNAME)


def test_confirm_all_leaves_unknown_surname():
    f = {"key": "성명", "label": "성명", "kind": "name", "value": "영민재", "status": "review", "reason": R_SURNAME}
    assert decide_all({"fields": [f], "form_match": {"title": "same"}})["fields"][0]["status"] == "review"


# ── 3. 양식 정보의 제목
BOX = {"page": 1, "x0": .3, "y0": .5, "x1": .6, "y1": .55}
FIELDS = [{"label": "성명", "kind": "name", "box": BOX}]


def printed(*texts):
    return [{"text": t, "page": 1, "x": .1 + .08 * i, "y": .1} for i, t in enumerate(texts)]


MANDATE = printed("위", "임", "장", "위임하는 사람", "생년월일", "전화번호", "유의사항", "제출처", "작성방법")
CHILD = printed("]교부", "15세미만인 자의 취직인허증", "[", "신청서", "[] 재교부", "주민등록번호", "접수번호", "처리기간", "작성방법")


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_CUSTOM", str(tmp_path / "양식.json"))


def test_form_texts_tells_whether_a_title_was_found():
    assert forms.form_texts(FIELDS, MANDATE, name="민원위임장")["title"] == ""
    assert forms.form_texts(FIELDS, printed("전입신고서", "성명"), name="전입신고서")["title"] == "전입신고서"
    assert forms.form_texts(FIELDS, printed("전입신고서", "성명"))["title"] == ""      # 이름을 아직 적지 않음


@pytest.mark.parametrize("form,anchors,title,line", [
    ("민원위임장", MANDATE, "위임장", "위 임 장"),
    ("취직인허증신청서", CHILD, "15세 미만인 자의 취직인허증 신청서", "15세미만인자의취직인허증 신청서"),
])
def test_typed_title_allows_exact_match(store, form, anchors, title, line):
    forms.register_form(form, FIELDS, anchors, title=title)
    fm = storage.custom_forms()[form]
    as_lines = lambda t: [[{"text": t}, {"text": "주민등록번호"}]]
    assert rp.title_state(form, fm, as_lines(line)) == "same"
    assert rp.title_state(form, fm, as_lines(line[:-1] + "즈")) == "different"
    assert rp.title_state(form, {**fm, "title": ""}, as_lines(line)) == "unknown"


def test_title_must_be_printed_on_the_form(store):
    with pytest.raises(ValueError, match="제목"):
        forms.register_form("민원위임장", FIELDS, MANDATE, title="인감위임장")
    assert not storage.custom_types()


def test_title_may_be_left_empty(store):
    forms.register_form("민원위임장", FIELDS, MANDATE)
    assert storage.custom_forms()["민원위임장"]["title"] == ""
    assert "title" not in json.loads(storage.custom_path().read_text(encoding="utf-8"))["민원위임장"]
