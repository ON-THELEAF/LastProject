"""2-3 엔진 새 방식(결정 50~61). 공통 검사(형식 확대·OCR 후보)와 새 흐름의 단위 테스트."""
import pytest

from Fuc.hallucination_check.verify import decide, format_problem


def L(lines):
    return [{"text": t} for t in lines]


# ── 형식 검사 확대(결정 52): 확인 필요로만 보낸다 ──
@pytest.mark.parametrize("spec,value,bad", [
    ({"label": "계약일", "kind": "date"}, "2026년 3월 1일", False),
    ({"label": "계약일", "kind": "date"}, "2026. 02. 30.", True),        # 없는 날짜
    ({"label": "계약일", "kind": "date"}, "26.03.01", False),
    ({"label": "계약일", "kind": "date"}, "2026년 3월", True),            # 일까지 없음
    ({"label": "보증금", "kind": "amount"}, "금 일천만원정 (₩10,000,000)", False),
    ({"label": "보증금", "kind": "amount"}, "10,000,000원", False),
    ({"label": "보증금", "kind": "amount"}, "1O,000,000원", True),        # 영문 O 오독
    ({"label": "사업자등록번호", "kind": "number"}, "220-81-62517", False),  # 검증 숫자 맞음
    ({"label": "사업자등록번호", "kind": "number"}, "220-81-62518", True),
    ({"label": "법인등록번호", "kind": "number"}, "110111-0005078", False),
    ({"label": "법인등록번호", "kind": "number"}, "110111-0005079", True),
    ({"label": "전화번호", "kind": "number"}, "02=321-4567", True),
    ({"label": "성명", "kind": "name"}, "김하늘", False),
])
def test_format_problem(spec, value, bad):
    assert bool(format_problem(spec, value)) is bad


def test_format_check_off_without_common(monkeypatch):
    """BD_COMMON=0(옛 방식 그대로 측정)이면 확대한 검사는 끄고 12-02의 번호 모양 검사만 남는다."""
    monkeypatch.setenv("BD_COMMON", "0")
    assert format_problem({"label": "계약일", "kind": "date"}, "2026. 02. 30.") == ""
    assert format_problem({"label": "전화번호", "kind": "number"}, "02=321-4567")


def test_bad_date_sends_to_review_without_changing_value():
    spec = {"label": "계약일", "kind": "date"}
    r = decide(spec, "2026. 02. 30.", "2026. 02. 30.", L(["계약일 2026. 02. 30."]), path="A")
    assert r["status"] == "review" and "날짜" in r["reason"] and r["value"] == "2026-02-30"   # 기존 clean()의 표기 정리만, 날짜를 고치지 않음
