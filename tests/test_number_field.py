"""숫자(number) 칸: 앞 숫자만 남고 잘린 값은 자동 확정하지 않는다(결정 82)."""
import pytest

from Fuc.export import export
from Fuc.hallucination_check.verify import decide

WHY = "숫자 칸에 다른 글자가 있음 — 확인하세요"


def judge(first, second=None, label="계좌번호", path="A", kind="number"):
    second = first if second is None else second
    return decide({"label": label, "kind": kind}, first, second, [{"text": f"{first} {second}"}], path=path)


CUT = ["110-123-456789", "2026-0012", "M12345678", "12 34", "12/34", "84.97 m2", "95점 100점", "약 84.97", "1,2,3", "3개"]


@pytest.mark.parametrize("raw", CUT)
def test_cut_number_is_review_and_keeps_what_was_read(raw):
    r = judge(raw)
    assert (r["value"], r["status"], r["reason"], r["candidates"]) == (raw, "review", WHY, [raw])


@pytest.mark.parametrize("raw,value", [("84.97", "84.97"), ("84.97㎡", "84.97"), ("84.97 ㎡", "84.97"), ("95점", "95"), ("95 점", "95"),
                                       ("12", "12"), ("1,234", "1234"), ("1,234.5㎡", "1234.5"), ("0", "0")])
def test_plain_number_stays_auto(raw, value):
    r = judge(raw)
    assert (r["value"], r["status"], r["reason"]) == (value, "auto", "")


@pytest.mark.parametrize("first,second", [("110", "110-123-456789"), ("110-123-456789", "110")])
def test_one_cut_reading_is_review(first, second):
    r = judge(first, second)
    assert (r["value"], r["status"], r["reason"]) == ("110-123-456789", "review", WHY)
    assert r["candidates"] == ["110-123-456789", "110"]


def test_failed_empty_and_ai_fields_stay_review():
    lines = [{"text": "110-123-456789"}]
    spec = {"label": "계좌번호", "kind": "number"}
    assert decide(spec, "110-123-456789", None, lines, path="A", second_failed=True)["status"] == "review"
    empty = decide(spec, "", "110-123-456789", lines, path="A")
    assert (empty["value"], empty["status"], empty["candidates"]) == ("", "review", ["110-123-456789"])
    assert judge("84.97", path="B")["reason"] == "위치 출처 AI — 확인하세요"


def as_field(r, label):
    return {**r, "key": label, "label": label, "kind": "number", "page": 1}


def test_bulk_confirm_leaves_it_and_approve_needs_as_written():
    f = as_field(judge("110-123-456789"), "계좌번호")
    assert export.decide_all({"fields": [f]})["fields"] == [f]
    with pytest.raises(ValueError, match="문서에 이렇게 적혀 있음"):
        export.decide(f, f["value"], "confirmed")
    done = export.decide(f, f["value"], "confirmed", as_written=True)
    assert (done["value"], done["status"]) == ("110-123-456789", "confirmed")


def test_id_label_uses_its_own_format():
    """연락처를 숫자 종류로 정해도 전체 번호가 보인다. 자동 확정은 늘리지 않고, 형식이 맞는 번호는 직원이 바로 확정할 수 있다."""
    f = as_field(judge("010-0000-1234", label="연락처"), "연락처")
    assert (f["value"], f["status"]) == ("010-0000-1234", "review")
    assert export.value_problem(f, f["value"]) == ""


def test_other_kinds_are_untouched():
    for kind in ("text", "amount", "name", "date"):
        assert judge("110-123-456789", kind=kind)["reason"] != WHY
