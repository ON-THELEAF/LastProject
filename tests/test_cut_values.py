"""금액·날짜·이름 칸: 정리하다 뜻이 달라진 값은 자동 확정하지 않고 읽은 글자를 남긴다(결정 83). [수정]은 막지 않고 경고를 거친다(결정 84)."""
import pytest

from Fuc.export import export
from Fuc.hallucination_check.verify import decide

LABEL = {"amount": "보증금", "date": "시작일", "name": "성명", "flag": "동의"}
WHY = {"amount": "금액 하나가 아님 — 확인하세요", "date": "날짜 하나가 아님 — 확인하세요", "name": "이름의 따옴표 밖에 글자가 있음 — 확인하세요",
       "flag": "있음·없음 말고 다른 글자가 있음 — 확인하세요"}
ONE_DATE = {"2026-12-26까지": ["2026-12-26"], "음력 2026-12-26": ["2026-12-26"]}      # 날짜가 하나뿐이라 정리한 날짜도 고를 수 있는 것(결정 85)


def judge(kind, first, second=None, label=None):
    second = first if second is None else second
    return decide({"label": label or LABEL.get(kind, "칸"), "kind": kind}, first, second, [{"text": first}, {"text": second}], path="A")


CUT = [("amount", v) for v in (
    "1.000.000", "1 000 000", "12,5OO원", "-500,000", "1,234.56", "1,000,000 500,000", "보증금 1,000,000 월세 500,000", "500,000~700,000",
    "1,000,00", "1,000,000원 (부가세 별도)", "1,000,000(월)", "1,000,000(2)", "1억 2,000만원(120,000,000원)", "금 오백만원(5,000,000)", "USD 1,000",
    "3억 5천", "5천원", "2천5백만원", "1.5억", "2만 50,000원", "1,2억")
] + [("date", v) for v in (
    "2026.12.26 ~ 2027.12.25", "2026-12-26 또는 2027-01-01", "2026-12-26, 2027-01-01", "2026-12-261", "2026-12-26-3", "12026-12-26",
    "2026-12-26A", "2026-12-26까지", "음력 2026-12-26", "2026-12-26(2)", "March 12, 2025 - April 1, 2025")
] + [("name", v) for v in ("한빛 '하늘' 상사", '주식회사 "한빛" 지점', "성명: 한빛 '하늘' 상사")
] + [("flag", v) for v in ("있지 않음", "있음(2건)", "해당 없음 / 있음", "있음 없음", "없지 않음", "있음 아니오", "없는 것은 아니다", "해당 없음", "모름")]


@pytest.mark.parametrize("kind,raw", CUT)
def test_cut_value_is_review_and_keeps_what_was_read(kind, raw):
    r = judge(kind, raw)
    assert (r["value"], r["status"], r["reason"], r["candidates"]) == (raw, "review", WHY[kind], [raw, *ONE_DATE.get(raw, [])])


@pytest.mark.parametrize("kind,raw,value", [
    ("amount", "1,000,000", "1,000,000"), ("amount", "1000000원", "1000000"), ("amount", "금 1,000,000원정", "1,000,000"), ("amount", "₩1,000,000", "1,000,000"),
    ("amount", "\\1,000,000", "1,000,000"), ("amount", "0원", "0"),
    ("date", "2026-12-26", "2026-12-26"), ("date", "2026. 1. 5.", "2026-01-05"), ("date", "2026년 12월 26일", "2026-12-26"), ("date", "2026년 12월 26일 (토)", "2026-12-26"),
    ("date", "2026-12-26 토요일", "2026-12-26"), ("date", "2026-12-26 14:30", "2026-12-26"), ("date", "2026년 12월 26일 오후 2시 30분", "2026-12-26"),
    ("date", "_2025_년_6_월_9_일", "2025-06-09"), ("date", "March 12, 2025", "2025-03-12"), ("date", "12th March 2025", "2025-03-12"),
    ("name", "김하늘", "김하늘"), ("name", "성명: 김하늘", "김하늘"), ("name", "김하늘 (인)", "김하늘"), ("name", '성명: "김하늘"', "김하늘"), ("name", "'김하늘' (인)", "김하늘"),
    ("person", "Kim Haneul (F)", "Kim Haneul"), ("text", "답: 가나다", "가나다"),
    ("flag", "있음", "있음"), ("flag", "있음.", "있음")])
def test_intended_cleaning_stays_auto(kind, raw, value):
    r = judge(kind, raw)
    assert (r["value"], r["status"], r["reason"]) == (value, "auto", "")


@pytest.mark.parametrize("raw,value", [("금 1억 2,000만원", "120,000,000"), ("3억 5천만원", "350,000,000"), ("2만5천원", "25,000"), ("1억 2,000만 5,000원", "120,005,000")])
def test_korean_unit_amount_is_not_cut(raw, value):
    r = judge("amount", raw)
    assert r["value"] == value and r["reason"] != WHY["amount"]


def test_amount_written_only_in_hangul_is_judged_as_before():
    assert judge("amount", "일금 오백만원")["reason"] != WHY["amount"]


@pytest.mark.parametrize("kind,good,bad", [("amount", "1,000,000", "1,000,000 500,000"), ("date", "2026-12-26", "2026-12-26 ~ 2027-12-25"), ("name", "하늘", "한빛 '하늘' 상사")])
def test_one_cut_reading_is_review(kind, good, bad):
    for pair in ((good, bad), (bad, good)):
        r = judge(kind, *pair)
        assert (r["value"], r["status"], r["reason"], set(r["candidates"])) == (bad, "review", WHY[kind], {good, bad})


def test_number_with_short_bracket_is_not_cut_silently():
    assert judge("number", "84.97(2)", label="면적")["value"] == "84.97(2)"


def field(kind, value, label=None, status="review"):
    return {"key": "k", "label": label or LABEL.get(kind, "칸"), "kind": kind, "value": value, "status": status, "reason": "", "page": 1}


@pytest.mark.parametrize("kind,raw", CUT)
def test_bulk_confirm_leaves_it_and_approve_needs_as_written(kind, raw):
    f = field(kind, raw)
    assert export.decide_all({"fields": [f]})["fields"] == [f]
    with pytest.raises(ValueError, match="문서에 이렇게 적혀 있음"):
        export.decide(f, raw, "confirmed")
    done = export.decide(f, raw, "confirmed", as_written=True)
    assert (done["value"], done["status"], done["history"][-1]["as_written"]) == (raw, "confirmed", True)


REJECTED = [("amount", "오백만원"), ("amount", ","), ("amount", "1억 2,000만원"), ("date", "2026-12"), ("date", "2026-02-30"), ("date", "내일"), ("date", "2026.12.26 ~ 2027.12.25"),
            ("number", "110-123-456789"), ("number", "1,234"), ("name", "Kim"), ("name", "김"), ("flag", "모름"), ("flag", "있지 않음"), ("flag", "있음 없음"),
            ("amount", ""), ("date", ""), ("number", ""), ("name", ""), ("flag", ""), ("text", "")]


@pytest.mark.parametrize("kind,typed", REJECTED)
def test_rejected_input_is_saved_only_as_written(kind, typed):
    """입력 검사가 거절한 값은 경고 없이 저장되지 않고, 직원이 문서와 같다고 고르면 넣은 그대로 저장된다."""
    f = field(kind, "읽은 값")
    clean, error = export.parse_value(kind, typed)
    assert clean is None and error
    assert export.value_problem(f, typed)
    with pytest.raises(ValueError):
        export.decide(f, typed, "edited")
    done = export.decide(f, typed, "edited", as_written=True)
    assert (done["value"], done["status"], done["history"][-1]["as_written"]) == (typed, "edited", True)


def test_choice_of_as_written_is_always_recorded():
    """숫자 칸의 연락처처럼 입력 검사만 거절하는 값도 직원이 고른 사실이 변경 기록에 남는다."""
    f = field("number", "010-0000-1230", "연락처")
    assert export.value_problem(f, "010-0000-1234") == ""      # 정해진 번호 형식에 맞는 값(결정 82)
    assert export.decide(f, "010-0000-1234", "edited", as_written=True)["history"][-1]["as_written"] is True


@pytest.mark.parametrize("kind,typed,value", [("amount", "1,000,000원", "1,000,000"), ("date", "2026년 1월 5일", "2026-01-05"), ("number", "84.97㎡", "84.97"),
                                              ("name", "김하늘", "김하늘"), ("flag", "있음", "있음"), ("text", "가나다", "가나다")])
def test_good_input_is_saved_without_warning(kind, typed, value):
    assert export.parse_value(kind, typed) == (value, "")
    assert export.value_problem(field(kind, "읽은 값"), value) == ""


@pytest.mark.parametrize("kind,raw,why", [
    ("date", "1984.7:20", "날짜 형식이 맞지 않음 — 확인하세요"), ("date", "2026-12-26 ~ 2027-12-25", "날짜 하나가 아님 — 확인하세요"),
    ("amount", "약 오백만원", "금액 형식이 맞지 않음 — 확인하세요"), ("amount", "1,000,000 500,000", "금액 하나가 아님 — 확인하세요")])
def test_bad_format_and_cut_value_have_different_reasons(kind, raw, why):
    """형식이 틀린 값과 잘린 값의 사유는 다르다(사유 이름을 겹쳐 써서 앞의 문구가 바뀐 적이 있다)."""
    assert judge(kind, raw)["reason"] == why
    assert export.value_problem(field(kind, raw), raw) == why.replace(" — 확인하세요", "")


@pytest.mark.parametrize("first,second,cands", [
    ("홍길동2000.01.02", "홍길동 2000년 1월 2일", ["홍길동2000.01.02", "홍길동 2000년 1월 2일", "2000-01-02"]),
    ("홍0.01.02", "홍길동2000.01.02", ["홍길동2000.01.02", "홍0.01.02", "2000-01-02"]),
    ("홍길동2000.01.02", "홍길동2000.01.03", ["홍길동2000.01.02", "홍길동2000.01.03", "2000-01-02", "2000-01-03"]),
    ("홍길동2000.01.02", "2000.01.02 ~ 2001.01.02", ["홍길동2000.01.02", "2000.01.02 ~ 2001.01.02", "2000-01-02"]),
])
def test_single_date_in_cut_text_is_offered_last(first, second, cands):
    """결정 85: 값·상태·사유는 그대로이고, 하나뿐인 날짜만 후보 맨 뒤에 붙는다. 고르면 경고 없이 확정된다."""
    r = judge("date", first, second)
    assert (r["value"], r["status"], r["reason"], r["candidates"]) == (cands[0], "review", WHY["date"], cands)
    f = field("date", r["value"])
    assert export.decide_all({"fields": [f]})["fields"] == [f] and export.value_problem(f, "2000-01-02") == ""


@pytest.mark.parametrize("raw", ["2026.12.26 ~ 2027.12.25", "2026-12-26, 2026-12-26", "2026-12-261", "2026-12-26-3", "2026-12-2 6", "홍길동2026-02-30", "홍길동2026-12-2O", "12026-12-26",
                                 "26.12.25 ~ 2026.12.26", "2026-12-26(만 26세)"])
def test_unclear_date_is_not_offered(raw):
    assert judge("date", raw)["candidates"] == [raw]


@pytest.mark.parametrize("raw", ["있습니다.", "있어요", "있다"])
def test_flag_sentence_ending_is_not_other_text(raw):
    r = judge("flag", raw)
    assert r["value"] == "있음" and r["reason"] != WHY["flag"]


def test_flag_none_stays_empty_reason_as_before():
    assert (judge("flag", "없음")["value"], judge("flag", "없습니다")["reason"]) == ("없음", "값을 읽지 못함 — 확인하세요")
    assert judge("flag", "", "있지 않음")["value"] == ""


@pytest.mark.parametrize("first,second", [("있음", "있지 않음"), ("있지 않음", "있음")])
def test_one_flag_reading_with_other_text_is_review(first, second):
    r = judge("flag", first, second)
    assert (r["value"], r["status"], r["reason"]) == ("있지 않음", "review", WHY["flag"])
