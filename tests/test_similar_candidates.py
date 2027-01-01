"""이름·기관 명칭 칸: 비슷한 글자로 읽은 후보와 점수 차이가 작으면 확인 필요(결정 145). 값은 바꾸지 않는다."""
import pytest

from Fuc.hallucination_check.verify import R_SIMILAR
from Fuc.read_pipeline.read_pipeline import ocr_candidate_check

AUTO = {"status": "auto", "reason": "", "checks": {"second": True, "page": True}, "candidates": []}


def check(label, value, *cands, kind="name", status="auto", reason=""):
    spec = {"label": label, "kind": kind}
    return ocr_candidate_check(spec, {**AUTO, "value": value, "status": status, "reason": reason}, [list(cands)], value)


@pytest.mark.parametrize("label,value,other,p1,p2", [      # 2027-01-01 측정에서 자동 확정인데 틀린 4칸
    ("보호자", "하승현", "하승헌", .50, .475),
    ("신청인 성명", "인승현", "인승헌", .66, .27),
    ("사업자 성명", "길만제", "길민제", .72, .257),
    ("의료기관 명칭", "누리술병원", "누리솔병원", .60, .266),
])
def test_close_similar_reading_goes_to_review(label, value, other, p1, p2):
    r = check(label, value, (value, p1), (other, p2))
    assert (r["value"], r["status"], r["reason"]) == (value, "review", R_SIMILAR)
    assert r["candidates"] == [value, other]


def test_clear_winner_stays_auto():
    assert check("성명", "윤정현", ("윤정현", .95), ("윤정헌", .02))["status"] == "auto"


@pytest.mark.parametrize("other", ["하 승현", "승현", "하승현l"])      # 띄어쓰기·빠진 글자·기호는 비슷한 글자가 아니다
def test_other_kinds_of_candidates_do_not_count(other):
    assert check("성명", "하승현", ("하승현", .5), (other, .45))["status"] == "auto"


@pytest.mark.parametrize("label,kind", [("주소", "text"), ("사업장 소재지", "text"), ("용도", "text"), ("신청일", "date")])
def test_only_name_and_organization_fields(label, kind):
    assert check(label, "연북로", ("연북로", .5), ("연복로", .45), kind=kind)["status"] == "auto"


def test_earlier_reason_is_kept():
    r = check("성명", "영민재", ("영민재", .5), ("염민재", .45), status="review", reason="먼저 있던 사유")
    assert (r["status"], r["reason"]) == ("review", "먼저 있던 사유")
