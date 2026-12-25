"""엑셀 모양 두 가지(결정 88): 문서당 한 줄·칸당 한 줄, 양식마다 시트, 가리기, 이어 붙이기."""
import csv
import re

import openpyxl
import pytest

import bridgedocs as bd
from Fuc.export import export

LONG = ["파일", "문서 종류", "항목", "값", "상태", "확인 사유", "쪽"]


def field(label, value="값", status="auto", key=None, **more):
    return {"key": key or label, "label": label, "kind": "text", "value": value, "status": status, "reason": "", "page": 1, **more}


def doc(name, *fields, form="가양식", new_type=False):
    return {"source": [name], "doc_name": form, "new_type": new_type, "fields": list(fields)}


@pytest.fixture(autouse=True)
def forms(monkeypatch):
    table = {"가양식": {"fields": {k: {} for k in ("성명", "주소", "전화")}}}
    monkeypatch.setattr(bd, "custom_forms", lambda: table)
    return table


def saved(docs, tmp_path, **kw):
    """저장한 xlsx를 openpyxl로 연 것 {시트: 줄}. 화면이 받는 표와 같은지도 본다."""
    [path] = export.export_files(docs, ["xlsx"], tmp_path / "o", force=True, **kw)
    book = {ws.title: [["" if c is None else c for c in r] for r in ws.iter_rows(values_only=True)] for ws in openpyxl.load_workbook(path)}
    shown = {s["name"]: [["" if c is None else c for c in r] for r in s["rows"]] for s in export.export_sheets(docs, kw.get("shape", "doc"))}
    assert book == shown
    return book


def test_one_row_per_doc_is_default(tmp_path):
    docs = [doc("1.png", field("성명", "가나"), field("주소", "서울", "review")), doc("2.png", field("성명", "다라"), field("주소", "부산"))]
    assert saved(docs, tmp_path) == {"가양식": [["파일", "문서 종류", "성명", "주소", "확인 필요 칸"],
                                              ["1.png", "가양식", "가나", "서울", "주소"], ["2.png", "가양식", "다라", "부산", ""]]}


@pytest.mark.parametrize("shape", ["doc", "field"])
def test_first_read_value_is_not_exported(tmp_path, shape):
    d = doc("1.png", field("성명", "고친값", "edited", read_value="처음값"))
    for p in export.export_files([d], ["xlsx", "csv", "txt"], tmp_path / "o", shape=shape):
        text = str(export.read_rows(p))
        assert "고친값" in text and "처음" not in text
    assert d["fields"][0]["read_value"] == "처음값"


def test_one_row_per_field_columns(tmp_path):
    book = saved([doc("1.png", field("성명", "가나", "review", reason="사유"))], tmp_path, shape="field")
    assert book == {"가양식": [LONG, ["1.png", "가양식", "성명", "가나", "확인 필요", "사유", 1]]}


@pytest.mark.parametrize("shape", ["doc", "field"])
def test_sheet_per_form_and_unknown_docs_by_name(tmp_path, shape):
    docs = [doc("1.png", field("성명", "a1")), doc("2.png", field("칸", "b1"), form="나양식"), doc("3.png", field("성명", "a2")),
            doc("4.png", field("성명", "u1"), new_type=True), doc("5.png", field("x", "u2"), form="", new_type=True)]
    book = saved(docs, tmp_path, shape=shape)
    assert list(book) == ["가양식", "나양식", "가양식 (2)", "문서"]
    assert [v for v in ("a1", "a2", "b1", "u1", "u2") if v in str(book["가양식"])] == ["a1", "a2"]
    assert "u1" in str(book["가양식 (2)"]) and "u2" in str(book["문서"])


def test_columns_follow_form_order_and_missing_cells_are_blank(tmp_path):
    docs = [doc("1.png", field("전화", "3")), doc("2.png", field("주소", "2"), field("전화", "33")), doc("3.png", field("성명", "1"), field("지운 칸", "x"), field("주소", "22"))]
    rows = saved(docs, tmp_path)["가양식"]
    assert rows == [["파일", "문서 종류", "성명", "지운 칸", "주소", "전화", "확인 필요 칸"], ["1.png", "가양식", "", "", "", "3", ""],
                    ["2.png", "가양식", "", "", "2", "33", ""], ["3.png", "가양식", "1", "x", "22", "", ""]]


def test_unknown_docs_with_different_fields_lose_nothing(tmp_path):
    docs = [doc("1.png", field("a", "1"), field("c", "2"), form="모름", new_type=True), doc("2.png", field("b", "3"), field("c", "4"), form="모름", new_type=True)]
    rows = saved(docs, tmp_path)["모름"]
    assert sorted(rows[0][2:-1]) == ["a", "b", "c"] and {v for r in rows[1:] for v in r[2:-1]} == {"1", "2", "3", "4", ""}


def test_same_labels_and_fixed_names_keep_every_value(tmp_path):
    fs = [field("성명", "임대", key="k1"), field("성명", "임차", "review", key="k2"), field("성명 (2)", "셋"), field("파일", "넷"), field("확인 필요 칸", "다섯"),
          field("겹침", "여섯", key="같음"), field("겹침", "일곱", key="같음")]
    head, row = saved([doc("1.png", *fs, form="옛 양식")], tmp_path)["옛 양식"]
    assert len(set(head)) == len(head) and head[:3] == ["파일", "문서 종류", "성명"] and head[-1] == "확인 필요 칸"
    assert row[2:-1] == ["임대", "임차", "셋", "넷", "다섯", "여섯", "일곱"] and row[-1] == head[3] == "성명 (2)"
    # 앞의 같은 이름 칸을 고르지 않은 문서도 제 열에 들어간다
    rows = saved([doc("1.png", *fs, form="옛 양식"), doc("2.png", field("성명", "임차2", key="k2"), form="옛 양식")], tmp_path)["옛 양식"]
    assert rows[2][2:4] == ["", "임차2"]


def test_more_than_26_columns(tmp_path):
    rows = saved([doc("1.png", *[field(f"칸{i}", f"v{i}") for i in range(800)], form="넓은 양식")], tmp_path)["넓은 양식"]
    assert rows[1][2:-1] == [f"v{i}" for i in range(800)]


def test_sheet_names_fit_excel(tmp_path):
    names = ["a/b:c*d?e[f]\\g", "가" * 40, "가" * 40 + "나", "Abc", "aBC", "'따옴표'", "History", " ", "😀" * 20, "제어\x01문자"]
    book = saved([doc(f"{i}.png", field("칸", f"v{i}"), form=n) for i, n in enumerate(names)], tmp_path)
    assert len(book) == len(names) == len({n.casefold() for n in book})
    for n in book:
        assert 1 <= len(n.encode("utf-16-le")) // 2 <= 31 and not re.search(r"[\\/*?:\[\]\x00-\x1f]", n)
        assert n.strip("' ") == n and n.casefold() != "history"


@pytest.mark.parametrize("shape", ["doc", "field"])
@pytest.mark.parametrize("label, value, out", [
    ("주민등록번호", "840309-1472323", "840309-*******"), ("외국인등록번호", "84030914723", "*******"), ("주민등록번호", "840309-147232", "*******"),
    ("비고", "840309-1472323", "840309-*******"), ("법인등록번호", "110111-1234567", "110111-1234567"), ("전화", "02-0000-1234", "02-0000-1234"), ("번호", "00123", "00123")])
def test_masking_and_text_cells_in_both_shapes(tmp_path, shape, label, value, out):
    rows = saved([doc("1.png", field(label, value, read_value=value), form="번호 양식")], tmp_path, shape=shape)["번호 양식"]
    assert rows[1][2 if shape == "doc" else 3] == out        # 글자로 저장돼 앞자리 0이 남는다
    [p] = export.export_files([doc("1.png", field(label, value, read_value=value))], ["csv"], tmp_path / "c", shape=shape)
    assert (value in p.read_text(encoding="utf-8-sig")) == (value == out)


def test_csv_puts_all_forms_in_one_table(tmp_path):
    docs = [doc("1.png", field("성명", "가"), field("전화", "1")), doc("2.png", field("등급", "나", "review"), field("성명", "다"), form="나양식")]
    csv_path, txt = export.export_files(docs, ["csv", "txt"], tmp_path / "o", force=True, sep="|")
    want = [["파일", "문서 종류", "성명", "전화", "등급", "확인 필요 칸"], ["1.png", "가양식", "가", "1", "", ""], ["2.png", "나양식", "다", "", "나", "등급"]]
    assert list(csv.reader(csv_path.open(encoding="utf-8-sig", newline=""))) == want == export.read_rows(txt, "|")


@pytest.mark.parametrize("shape", ["doc", "field"])
@pytest.mark.parametrize("kind", ["xlsx", "csv", "txt"])
def test_append_same_columns(tmp_path, shape, kind):
    a, b = doc("1.png", field("성명", "가")), doc("2.png", field("성명", "나"))
    export.export_files([a], [kind], tmp_path / "o", shape=shape)
    [p] = export.export_files([b], [kind], tmp_path / "o", append=True, shape=shape)
    [q] = export.export_files([a, b], [kind], tmp_path / "한번에", shape=shape)
    assert [[str(c) for c in r] for r in export.read_rows(p)] == [[str(c) for c in r] for r in export.read_rows(q)]


def test_append_goes_to_the_right_sheet_and_keeps_others(tmp_path):
    export.export_files([doc("1.png", field("성명", "가")), doc("2.png", field("등급", "나"), form="나양식")], ["xlsx"], tmp_path / "o")
    [p] = export.export_files([doc("3.png", field("등급", "다"), form="나양식")], ["xlsx"], tmp_path / "o", append=True)
    book = openpyxl.load_workbook(p)
    assert [[ws.title, ws.max_row] for ws in book] == [["가양식", 2], ["나양식", 3]]


OLD_HEAD = ["파일", "문서 종류", "항목", "값", "상태", "처음 읽은 값", "확인 사유", "쪽"]


@pytest.mark.parametrize("shape", ["doc", "field"])
@pytest.mark.parametrize("kind", ["xlsx", "csv", "txt"])
@pytest.mark.parametrize("rows, why", [
    ([OLD_HEAD, ["1.png", "가양식", "성명", "가", "자동 확정", "가", "", "1"]], "열이 달라"),
    ([["파일", "문서 종류", "주소", "확인 필요 칸"], ["1.png", "가양식", "서울", ""]], "열이 달라"),
    ([["이름", "나이"], ["가", "3"]], "열이 달라")])
def test_append_to_other_columns_is_refused_and_file_untouched(tmp_path, shape, kind, rows, why):
    p = tmp_path / f"o.{kind}"
    if kind == "xlsx":
        book = openpyxl.Workbook()
        for r in rows:
            book.active.append(r)
        book.save(p)
    else:
        p.write_text("\n".join(("," if kind == "csv" else "\t").join(r) for r in rows), encoding="utf-8-sig")
    before = p.read_bytes()
    with pytest.raises(ValueError, match=why):
        export.export_files([doc("2.png", field("성명", "나"))], [kind], tmp_path / "o", append=True, shape=shape)
    assert p.read_bytes() == before and list(tmp_path.iterdir()) == [p]


def test_append_refuses_other_type_and_user_sheets(tmp_path):
    [p] = export.export_files([doc("1.png", field("성명", "가"))], ["xlsx"], tmp_path / "o")
    before = p.read_bytes()
    with pytest.raises(ValueError, match="다른 문서 종류"):
        export.export_files([doc("2.png", field("성명", "나"), form="나양식")], ["xlsx"], tmp_path / "o", append=True)
    assert p.read_bytes() == before
    book = openpyxl.load_workbook(p)
    book.create_sheet("메모")["A1"] = "=1+1"
    book.save(p)
    before = p.read_bytes()
    with pytest.raises(ValueError, match="메모"):       # 다시 쓰면 수식·서식이 사라지므로 건드리지 않는다
        export.export_files([doc("2.png", field("성명", "나"))], ["xlsx"], tmp_path / "o", append=True)
    assert p.read_bytes() == before


def test_unknown_shape_is_refused(tmp_path):
    with pytest.raises(ValueError):
        export.export_files([doc("1.png", field("성명"))], ["xlsx"], tmp_path / "o", shape="x")
    assert not list(tmp_path.iterdir())
