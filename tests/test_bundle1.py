"""작업 묶음 1의 새 동작(2026-12-01 사용자 결정)."""
import inspect

import pytest

import bridgedocs as bd

ISSUER = {"label": "발급기관", "kind": "person"}


# ── 발급기관 칸: 직함을 빼고 기관 이름만 ──
@pytest.mark.parametrize("raw, want", [
    ("한빛직업능력개발원장", "한빛직업능력개발원"),
    ("대한회계교육센터장", "대한회계교육센터"),
    ("서울대학교총장", "서울대학교"),
    ("한국산업인력공단 이사장", "한국산업인력공단"),
    ("○○협회장", "○○협회"),
    ("한국산업인력공단", "한국산업인력공단"),        # 직함이 없으면 그대로
])
def test_issuer_value_drops_title(raw, want):
    assert bd.clean("person", raw, ISSUER) == want


def test_title_rule_only_for_issuer_fields():
    assert bd.clean("person", "김원장", {"label": "이름", "kind": "person"}) == "김원장"


def test_issuer_without_title_still_matches_page_text():
    lines = [{"text": "한빛직업능력개발원장", "x0": 0, "x1": 300, "y0": 0, "y1": 20, "cy": 10, "parts": []}]
    r = bd.decide(ISSUER, "한빛직업능력개발원", "한빛직업능력개발원", lines, path="A", is_docx=False)   # 2-A: check_field 대신 판정 한 곳
    assert r["checks"]["page"] and r["status"] == "auto", r["reason"]


# ── 버그: B경로 DOCX에서 줄 번호("1"~"7")를 칸으로 고름 ──
def test_new_type_items_drop_line_numbers():
    got = bd.parse_json_obj('{"신청자": "정다은", "출장지": "부산", "1": "1", "2": "출장 신청서", "7.": "7"}')
    assert bd.label_items(got) == {"신청자": "정다은", "출장지": "부산"}


# ── 읽는 방식: B경로는 쪽마다 두 번 묻기(2026-12-01 실측으로 결정). 칸마다 묻는 방식(mode)은 없앴다(2-A) ──
def test_documents_are_read_twice_per_page_by_default():
    assert "mode" not in inspect.signature(bd.process_document).parameters
    assert "joint_answers" in inspect.getsource(bd.read_fields)
