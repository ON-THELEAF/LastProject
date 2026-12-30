"""2026-12-30 승인한 엔진 변경 네 가지: 제목 확인, 인쇄 글자뿐인 값, 빈칸의 옆 칸 이름, 값에 붙은 칸 이름."""
import pytest

from Fuc.hallucination_check.verify import R_BLANK, R_PRINTED, tidy_printed
from Fuc.read_pipeline import read_pipeline as rp


def lines(*texts):
    return [[{"text": t, "x0": 0, "y0": i * 20, "x1": 100, "y1": i * 20 + 10} for i, t in enumerate(texts)]]


def form(words):
    return {"words": words, "fields": {"성명": {}, "주소": {}}, "anchors": []}


FORMS = {"번호판재발급신청서": form(["등록번호판 재발급 신청서", "자동차 앞번호판", "봉인", "재발급사유"]),
         "전입신고서": form(["전입신고서", "전입자", "세대주", "이사한 곳"])}
BODY = "자동차 앞번호판 봉인 재발급사유"


def test_form_needs_its_title_on_the_page():
    assert rp.match_form(lines("등록번호판 재발급 신청서", BODY), FORMS)[0] == "번호판재발급신청서"
    assert rp.match_form(lines("자동차 말소등록 신청서", BODY), FORMS)[0] is None


@pytest.mark.parametrize("title", ["등록번호판 재발급 신청셔", "등록번호반 재발급 신청셔"])
def test_title_misread_by_one_or_two_letters_is_the_same_title(title):
    assert rp.match_form(lines(title, BODY), FORMS)[0] == "번호판재발급신청서"


def test_title_split_into_two_printed_words_is_found():
    forms = {"취직인허증신청서": form(["신청서", "15세 미만인 자의 취직인허증", "신청서", "사용자", "사업장"])}
    assert rp.form_title("취직인허증신청서", forms["취직인허증신청서"]).endswith("취직인허증신청서")


def test_form_without_a_recognizable_title_is_not_blocked():
    forms = {"우리 지점 서식": form(["고객 확인", "지점장", "방문일"])}
    assert rp.match_form(lines("고객 확인 지점장 방문일"), forms)[0] == "우리 지점 서식"


def row(label, value, status="review", kind="text", reason="위치 출처 AI — 확인하세요"):
    return {"key": label, "label": label, "kind": kind, "value": value, "status": status,
            "reason": "" if status == "auto" else reason, "candidates": []}


def one(r, words=()):
    return tidy_printed([r], list(words))[0]


@pytest.mark.parametrize("value", ["용도", "용  도", "주민등록번호", "■ 자동차관리법 시행규칙 [별지 제1호서식] <개정 2025. 2. 18.>"])
def test_neighbor_label_in_blank_cell_is_emptied(value):
    r = one(row("차종", value, "auto"))
    assert (r["value"], r["status"], r["reason"], r["candidates"]) == ("", "review", R_BLANK, [value])


def test_label_of_another_field_in_the_same_document_is_blank():
    rows = tidy_printed([row("차종", "재발급 사유"), row("재발급사유", "훼손")], [])
    assert [r["value"] for r in rows] == ["", "훼손"]


def test_value_printed_elsewhere_on_the_form_keeps_value_but_needs_review():
    r = one(row("수수료", "대행자가정하는금액", "auto"), ["대행자가 정하는 금액"])
    assert (r["value"], r["status"], r["reason"]) == ("대행자가정하는금액", "review", R_PRINTED)


@pytest.mark.parametrize("label,value,kind,want", [
    ("주소", "주소 서울특별시 강남구", "text", "서울특별시 강남구"),
    ("성명", "김하늘 성명", "name", "김하늘"),
    ("성명", "성명: 김하늘", "name", "김하늘"),
    ("차종", "승용차종", "text", "승용"),
])
def test_own_label_at_start_or_end_is_removed_and_stays_review(label, value, kind, want):
    r = one(row(label, value, kind=kind))
    assert (r["value"], r["status"], r["reason"]) == (want, "review", "위치 출처 AI — 확인하세요")


def test_stripping_never_auto_confirms():
    r = one(row("주소", "주소 서울특별시 강남구", "auto"))
    assert r["status"] == "review" and r["reason"]


@pytest.mark.parametrize("label,value,kind", [("성명", "성명수", "name"), ("성명", "김하늘", "name"), ("주소", "서울특별시 주소로 1", "text"), ("차종", "", "text")])
def test_other_values_are_left_alone(label, value, kind):
    r = row(label, value, "auto", kind)
    assert one(r) == r


@pytest.mark.parametrize("name,words,title", [
    ("전입신고서", ["전입신고서(세대모두이동)", "전입자(신고인)", "세대주"], "전입신고서세대모두이동"),
    ("취직인허증신청서", ["[신청서", "15세 미만인 자의 취직인허증", "신청서"], "15세미만인자의취직인허증신청서"),
    ("민원위임장", ["민원명", "위임하는 사람", "위임장"], None),
])
def test_body_label_is_not_taken_as_title(name, words, title):
    assert rp.form_title(name, {"words": words, "anchors": []}) == title
