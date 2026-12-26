"""지금 엔진 동작 고정(작업 묶음 1). 2단계 대조에서 '그대로 씀'으로 분류한 함수들이 재작성 중에 바뀌지 않게 한다.
이 테스트들은 기존 동작을 적은 것이라 처음부터 통과한다(새 동작 테스트는 test_bundle1_*.py)."""
from pathlib import Path

import pytest

import bridgedocs as bd
from Fuc.export import export
from conftest import make_docx, make_pdf


# ── 글자 얻기 ──
def test_pdf_text_layer_reads_korean_lines(tmp_path, cert_lines):
    pdf = make_pdf(cert_lines, tmp_path / "c.pdf")
    info = bd.extract_text_layer(pdf)
    assert len(info) == 1 and info[0]["usable"]
    text = " ".join(L["text"] for L in bd.lines_xy(info[0]["items"]))
    assert "김하늘" in text and "한빛직업능력개발원장" in text


def test_read_pages_routes_by_file_type(tmp_path, cert_lines):
    pdf = make_pdf(cert_lines, tmp_path / "c.pdf")
    docx = make_docx(cert_lines, tmp_path / "c.docx")
    assert bd.read_pages([pdf], ocr=None)[2] == ["pdf_text"]     # 글자가 있는 PDF는 OCR을 부르지 않는다
    with pytest.raises(ValueError, match="Word에서 PDF로 저장"):     # DOCX는 읽지 않는다(결정 53)
        bd.read_pages([docx], ocr=None)


def test_group_documents_bundles_page_numbered_images():
    groups = bd.group_documents([Path("a_p2.png"), Path("a_p1.png"), Path("b.pdf"), Path("c_p1.jpg")])
    assert [list(map(str, g)) for g in groups] == [["a_p1.png", "a_p2.png"], ["b.pdf"], ["c_p1.jpg"]]


# ── 값 정리·비교 ──
def test_clean_amount_and_date():
    assert bd.clean("amount", "금 1억 2,000만원") == "120,000,000"
    assert bd.clean("date", "2026년 9월 1일") == "2026-09-01"
    assert bd.norm("amount", "320,000,000") == bd.norm("amount", "320000000")


def test_clean_name_drops_label_and_seal():
    assert bd.clean("name", "성명: 원도윤") == "원도윤"
    assert bd.clean("name", "방유준(인)") == "방유준"


def test_parse_joint_keeps_only_asked_keys():
    ans = '설명 {"a": "1", "b": ["x", "y"], "z": "버림"}'
    assert bd.parse_joint(ans, ["a", "b"]) == {"a": "1", "b": '["x", "y"]'}
    assert bd.parse_joint("JSON 아님", ["a"]) == {}


# ── 내보내기 파일 쓰기 ──
def test_csv_and_txt_are_utf8_with_bom(tmp_path):
    rows = [["항목", "값"], ["이름", "김,하늘"]]
    export.write_csv(rows, tmp_path / "x.csv")
    export.write_txt(rows, tmp_path / "x.txt", "|")
    assert (tmp_path / "x.csv").read_bytes().startswith(b"\xef\xbb\xbf")
    assert (tmp_path / "x.csv").read_text(encoding="utf-8-sig").splitlines()[1] == '이름,"김,하늘"'
    assert (tmp_path / "x.txt").read_text(encoding="utf-8-sig").splitlines()[1] == "이름|김,하늘"


def test_xlsx_round_trip(tmp_path):
    rows = [["항목", "값"], ["금액", "320,000,000"]]
    export.write_xlsx([{"name": "표", "rows": rows}], tmp_path / "x.xlsx")
    assert bd.read_table(tmp_path / "x.xlsx") == rows


def test_service_rejects_docx_with_pdf_hint(tmp_path, cert_lines):
    """문서 읽기는 DOCX를 받지 않고 'Word에서 PDF로 저장' 안내와 함께 제외한다(결정 53)."""
    from service import DesktopService
    docx = make_docx(cert_lines, tmp_path / "c.docx")
    ok, bad = DesktopService._split([docx])
    assert ok == [] and bad == [(docx, bd.DOCX_REJECT)] and ".docx" not in bd.SUPPORTED
