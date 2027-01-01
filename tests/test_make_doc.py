"""문서 만들기(결정 149·150): 표 파일의 값이 워드 양식의 빈칸에 순서와 모양 그대로 들어가는지."""
import io
import re
import zipfile
from datetime import date, datetime

import openpyxl
import pytest

from Fuc.make_doc import cells, make_doc, plan
from Fuc.read_pipeline.read_pipeline import EXPORT_COLUMNS

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'


def run(text, props=""):
    return f'<w:r>{props}<w:t xml:space="preserve">{text}</w:t></w:r>'


def para(*runs):
    return f"<w:p><w:pPr/>{''.join(runs)}</w:p>"


def docx(body, **parts):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f"<w:document {W}><w:body>{body}</w:body></w:document>")
        for name, xml in parts.items():
            z.writestr(f"word/{name}.xml", f"<w:hdr {W}>{xml}</w:hdr>")
        z.writestr("word/styles.xml", "<그대로/>")
    return buf.getvalue()


def part(data, name="document"):
    return zipfile.ZipFile(io.BytesIO(data)).read(f"word/{name}.xml").decode("utf-8")


def texts(data, name="document"):
    return [t for t in re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", part(data, name)) if t]


# ── 양식 채우기 ──
def test_fills_split_slots_tables_and_headers_in_order():
    bold = "<w:rPr><w:b/></w:rPr>"
    form = docx(para(run("이름: "), run("{"), run("{성", bold), run("명}"), run("} 님"))
                + f"<w:tbl><w:tr><w:tc>{para(run('{{ 생년월일 }}'))}</w:tc></w:tr></w:tbl>", header1=para(run("번호 {{번호}}")), footer1=para(run("{{}}")))
    assert make_doc.template_slots(io.BytesIO(form)) == ["성명", "생년월일", "번호", ""]
    out = make_doc.fill(form, ["김가짜", "1990-01-02", "007", "끝"])
    assert "".join(texts(out)) == "이름: 김가짜 님1990-01-02"
    assert texts(out, "header1") == ["번호 007"] and texts(out, "footer1") == ["끝"]
    assert part(out).count("<w:b/>") == 1 and "<w:tbl><w:tr><w:tc>" in part(out)
    assert zipfile.ZipFile(io.BytesIO(out)).read("word/styles.xml").decode() == "<그대로/>"


def test_other_text_keeps_its_own_run():
    form = docx(para(run("앞 {{가}} 뒤", "<w:rPr><w:i/></w:rPr>"), run("그대로", "<w:rPr><w:b/></w:rPr>")))
    assert texts(make_doc.fill(form, ["값"])) == ["앞 값 뒤", "그대로"]


def test_value_is_text_not_markup():
    form = docx(para(run("{{가}}|{{나}}")))
    out = make_doc.fill(form, ["<w:b/>&\x0b{{나}}", "첫 줄\n둘째 줄"])
    assert "&lt;w:b/&gt;&amp;{{나}}|첫 줄</w:t><w:br/>" in part(out)


def test_missing_value_becomes_blank():
    assert "".join(texts(make_doc.fill(docx(para(run("[{{가}}][{{나}}]"))), ["값"]))) == "[값][]"


def test_text_box_is_counted_once():
    """Word는 글상자를 새 모양(Choice)과 옛 모양(Fallback)으로 두 번 저장한다."""
    box = para(run("{{글상자}}"))
    form = docx(f"<w:p><w:r><mc:AlternateContent><mc:Choice>{box}</mc:Choice><mc:Fallback>{box}</mc:Fallback></mc:AlternateContent></w:r>{run('{{바깥}}')}</w:p>{para(run('{{뒤}}'))}")
    assert sorted(make_doc.template_slots(io.BytesIO(form))) == ["글상자", "뒤", "바깥"]
    slots = make_doc.template_slots(io.BytesIO(form))
    out = make_doc.fill(form, [f"값:{s}" for s in slots])
    assert sorted(texts(out)) == ["값:글상자", "값:뒤", "값:바깥"] and "{{" not in part(out)


def test_preview_marks_where_values_went():
    form = docx(para(run("이름 {{성"), run("명}}!")) + para(run("")) + para(run("끝")))
    assert make_doc.preview(form, ["김가짜"]) == [[["이름 ", None], ["김가짜", 0], ["!", None]], [["끝", None]]]


# ── 엑셀에 보이는 모양 ──
@pytest.mark.parametrize("raw, code, text", [
    ("1012345678", "000-0000-0000", "010-1234-5678"), ("1012345678", "00#-####-####", "010-1234-5678"),
    ("21231234567", "000000-0000000", "002123-1234567"), ("9001011234567", "000000\\-0000000", "900101-1234567"),
    ("7", "000", "007"), ("1234567.5", "#,##0", "1,234,568"), ("0", "#,##0", "0"), ("-1200", "#,##0;[Red]-#,##0", "-1,200"),
    ("1200", '"₩"#,##0', "₩1,200"), ("1200", '#,##0"원"', "1,200원"), ("0.125", "0.0%", "12.5%"), ("84.97", "0.00", "84.97"),
    ("1.5", "0.##", "1.5"), ("0.30000000000000004", "General", "0.3"), ("123456789012", "General", "123456789012"),
    ("1200", '_-* #,##0_-;\\-* #,##0_-;_-* "-"_-;_-@_-', "1,200"), ("0", '_-* #,##0_-;\\-* #,##0_-;_-* "-"_-;_-@_-', "-"),
    ("212345678", "[<=999999]####\\-####;\\(0##\\)\\ ####\\-####", "(02) 1234-5678"),
    ("45000", "yyyy-mm-dd", "2023-03-15"), ("45000", 'yyyy"년" m"월" d"일"', "2023년 3월 15일"), ("45000", "yyyy.mm.dd(aaa)", "2023.03.15(수)"),
    ("45000.75", "yyyy-mm-dd hh:mm", "2023-03-15 18:00"), ("0.5", "h:mm AM/PM", "12:00 PM"), ("45000", "[$-412]yyyy/m/d;@", "2023/3/15"),
])
def test_number_is_written_as_excel_shows_it(raw, code, text):
    assert cells.shown(raw, code) == (text, True)


@pytest.mark.parametrize("code", ["0.00E+00", "# ?/?", "[h]:mm"])
def test_unknown_format_keeps_the_number_and_says_so(code):
    assert cells.shown("1.5", code) == ("1.5", False)


def book(tmp_path, rows, formats=()):
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    for ref, code in formats:
        wb.active[ref].number_format = code
    wb.save(tmp_path / "자료.xlsx")
    return tmp_path / "자료.xlsx"


def test_xlsx_keeps_zeros_and_dates(tmp_path):
    path = book(tmp_path, [["전화", "주민", "날짜", "글자"], [1012345678, 101234567, date(2026, 3, 5), "0012"], ["010-1111-2222", None, datetime(2026, 3, 5, 9, 30), True]],
                [("A2", "000-0000-0000"), ("B2", "000000-0000000"), ("C2", "yyyy-mm-dd")])
    sheet = make_doc.read_data(path)[0]
    assert sheet["rows"][1] == ["010-1234-5678", "000010-1234567", "2026-03-05", "0012"]
    assert sheet["rows"][2] == ["010-1111-2222", "", "2026-03-05 9:30:00", "TRUE"] and not sheet["odd"]


@pytest.mark.parametrize("name, data", [("a.csv", "전화,이름\n01012345678,김\n".encode("utf-8-sig")), ("a.csv", "전화;이름\r\n01012345678;김".encode("cp949")),
                                        ("a.txt", "전화\t이름\n01012345678\t김".encode()), ("a.txt", "전화: 01012345678\n이름: 김".encode())])
def test_text_files_are_read_as_written(tmp_path, name, data):
    (tmp_path / name).write_bytes(data)
    assert make_doc.read_data(tmp_path / name)[0]["rows"] == [["전화", "이름"], ["01012345678", "김"]]


@pytest.mark.parametrize("name, data", [("a.xlsx", b"zip?"), ("a.csv", b"\xff\xff\x81"), ("a.json", b"{}"), ("a.xls", b"")])
def test_bad_data_file_gets_a_korean_message(tmp_path, name, data):
    (tmp_path / name).write_bytes(data)
    with pytest.raises(ValueError, match="[가-힣]"):
        make_doc.read_data(tmp_path / name)


# ── 열과 빈칸 짝짓기 ──
def sheet(*rows):
    return [{"name": "", "rows": [list(r) for r in rows], "odd": set()}]


def kinds(p):
    return {n["kind"]: n for n in p["notes"]}


def test_left_to_right_and_name_mismatch():
    p = plan.make_plan(sheet(["성명", "연락처"], ["김", "010"]), ["성 명", "생년월일"])
    assert p["header"] and p["count"] == 1
    assert [(m["slot"], m["column"], m["value"], m["same"]) for m in p["map"]] == [("성 명", "성명", "김", True), ("생년월일", "연락처", "010", False)]


def test_first_line_is_data_unless_it_looks_like_names():
    p = plan.make_plan(sheet(["김", "010"], ["이", "011"]), ["성명"])
    assert not p["header"] and p["count"] == 2 and p["map"][0]["column"] == "" and p["map"][0]["same"] is None
    assert plan.make_plan(sheet(["김"], ["이"]), ["성명"], header=True)["count"] == 1


def test_our_export_drops_its_own_columns_and_warns_about_review():
    rows = sheet(["파일", "문서 종류", "성명", "주소", "확인 필요 칸"], ["a.png", "신청서", "김", "서울", ""], ["b.png", "신청서", "이", "부산", "주소"])
    p = plan.make_plan(rows, ["성명", "주소"])
    assert [c["name"] for c in p["columns"] if c["on"]] == ["성명", "주소"] and p["header"]
    assert kinds(p)["review"]["count"] == 1 and kinds(p)["review"]["ask"] and "2번째" in kinds(p)["review"]["text"]
    assert "review" not in kinds(plan.make_plan(rows, ["성명"]))      # 쓰지 않는 열은 알리지 않는다


def test_field_shape_export_is_refused():
    with pytest.raises(ValueError, match="문서당 한 줄"):
        plan.make_plan(sheet(EXPORT_COLUMNS, list("abcdefg")), ["성명"])


def test_notes_for_short_long_blank_masked_and_lost_zero():
    p = plan.make_plan(sheet(["성명", "주민등록번호", "전화번호", "비고"], ["", "900101-1******", "1012345678", "x"]), ["성명", "주민등록번호", "전화번호"])
    k = kinds(p)
    assert set(k) == {"blank", "mask", "zero", "extra"} and k["mask"]["ask"] and k["zero"]["ask"] and not k["blank"]["ask"]
    assert kinds(plan.make_plan(sheet(["김"]), ["성명", "주소"]))["short"]["text"].count("주소") == 1


def test_choosing_columns_shifts_values():
    p = plan.make_plan(sheet(["가", "나", "다"], ["1", "2", "3"]), ["가", "다"], header=True, off=[1])
    assert [m["value"] for m in p["map"]] == ["1", "3"] and plan.values(p, 0) == ["1", "3"]


def test_header_only_file_has_nothing_to_make():
    assert "데이터" in plan.make_plan(sheet(["성명"]), ["성명"])["problem"]
    assert "빈칸" in plan.make_plan(sheet(["김"]), [])["problem"]
    with pytest.raises(ValueError):
        plan.make_plan(sheet(["", " "]), ["성명"])
