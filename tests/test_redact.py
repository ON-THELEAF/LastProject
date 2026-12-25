"""개인정보 가리기(FEAT-040, SPEC-018·019). 값은 모두 가짜(검증 규칙에 맞게 만든 합성 값)."""
import hashlib

import pytest

from Fuc.redact.redact import DEFAULT_MASK, mask_text, mask_value

ALL = {"rrn": True, "phone": True, "account": True}
HIDDEN = "*******"      # 값 전체를 가린 모양(자릿수가 드러나지 않게 길이가 늘 같다)
BAD_RRN = ["85021.7-2345678", "850217=2345678", "85:0217-2345678", "85027-2345678", "8502170-2345678",
           "850217-23456789", "8502172345678", "850217－2345678", "850217-2345678 850217", "８５０２１７-2345678"]


@pytest.mark.parametrize("text,opts,want", [
    ("900101-1234567", DEFAULT_MASK, "900101-*******"),
    ("주민등록번호 900101 - 2234567 입니다", DEFAULT_MASK, "주민등록번호 900101 - ******* 입니다"),
    ("901301-1234567", DEFAULT_MASK, "901301-*******"),           # 생년월일 검증은 하지 않음(OCR 한 글자 오독에도 가림)
    ("대표 홍길동 901231－1234567", DEFAULT_MASK, "대표 홍길동 901231－*******"),   # 전각 하이픈
    ("901231‑1234567", DEFAULT_MASK, "901231‑*******"),
    ("법인명 ㈜가나다 대표 홍길동 901231-1234567", DEFAULT_MASK, "법인명 ㈜가나다 대표 홍길동 901231-*******"),   # 먼 '법인'은 무시
    ("법인등록번호 110111-0005078", DEFAULT_MASK, "법인등록번호 110111-0005078"),   # 법인 라벨: 주민번호로 보지 않음
    ("법인등록번호: 110111-0005078", DEFAULT_MASK, "법인등록번호: 110111-0005078"),
    ("법인 110111-0005078", DEFAULT_MASK, "법인 110111-*******"),             # 라벨이 '법인등록번호'가 아니면 가림
    ("법인등록번호 대표자 110111-0005078", DEFAULT_MASK, "법인등록번호 대표자 110111-*******"),   # 바로 앞이 아니면 가림
    ("010-1234-5678", DEFAULT_MASK, "010-1234-5678"),             # 전화는 기본 꺼짐
    ("010-1234-5678", ALL, "010-****-5678"),
    ("02 321 4567", ALL, "02 *** 4567"),
    ("010-0000-0000", ALL, "010-0000-0000"),                     # 자리표시자
    ("계좌번호 110-234-567890", ALL, "계좌번호 ***-***-**7890"),
    ("110-234-567890", ALL, "***-***-**7890"),                   # 라벨 없어도 11~14자리 하이픈 숫자는 계좌로 봄
    ("123-45-67890", ALL, "123-45-67890"),                       # 사업자등록번호(10자리)는 아님
    ("010-1234 5678", ALL, "010-**** 5678"),                     # 섞인 구분자
    ("(02) 1234-5678", ALL, "(02) ****-5678"),
    ("Tel-010-1234-5678", ALL, "Tel-010-****-5678"),
])
def test_mask_text(text, opts, want):
    assert mask_text(text, opts)[0] == want


def test_mask_value_uses_label_context():
    f = {"label": "계좌번호", "value": "110-234-567890"}
    assert mask_value(f, ALL) == "***-***-**7890"
    assert mask_value({"label": "연락처", "value": "010-1234-5678"}, DEFAULT_MASK) == "010-1234-5678"


def test_export_masks_value_and_first_read_columns(tmp_path):
    from Fuc.export import export
    doc = {"source": ["a.pdf"], "doc_name": "위임장", "fields": [
        {"label": "주민등록번호", "kind": "number", "value": "900101-1234567", "status": "auto", "reason": "", "page": 1}]}
    (p,) = export.export_files([doc], ["csv"], tmp_path / "out")
    text = p.read_text(encoding="utf-8-sig")
    assert "1234567" not in text and "900101-*******" in text
    (p2,) = export.export_files([doc], ["txt"], tmp_path / "raw", mask={"rrn": False, "phone": False, "account": False})
    assert "900101-1234567" in p2.read_text(encoding="utf-8")
    assert doc["fields"][0]["value"] == "900101-1234567"      # 확인 화면 값은 그대로


@pytest.mark.parametrize("label", ["주민등록번호", "외국인등록번호", "대리인 주민 등록 번호", "주민등록번호(법인등록번호)"])
@pytest.mark.parametrize("value", BAD_RRN)
def test_misread_rrn_is_hidden_whole(label, value):
    """주민·외국인등록번호 칸은 정확한 6자리-7자리가 아니면 값 전체를 가린다(결정 56 '애매하면 가린다')."""
    f = {"label": label, "value": value}
    assert mask_value(f, DEFAULT_MASK) == HIDDEN
    assert mask_value(f, {**DEFAULT_MASK, "rrn": False}) == value        # 옵션을 끄면 가리지 않는다


def test_rrn_label_keeps_exact_and_empty_values():
    for label in ("주민등록번호", "외국인등록번호"):
        assert mask_value({"label": label, "value": "850217-2345678"}, DEFAULT_MASK) == "850217-*******"
        assert mask_value({"label": label, "value": ""}, DEFAULT_MASK) == ""
        assert mask_value({"label": label, "value": None}, DEFAULT_MASK) == ""


@pytest.mark.parametrize("value", BAD_RRN)
def test_misread_rrn_never_reaches_table_or_files(tmp_path, value):
    """표와 저장 파일 세 형식 모두: 읽은 값 그대로인 칸, 직원이 고친 칸(처음 읽은 값에 남음), 직원이 그대로 확정한 칸."""
    from Fuc.export import export
    raw = {"label": "주민등록번호", "kind": "number", "value": value, "status": "review", "reason": "", "page": 1}
    edited = export.decide({**raw, "label": "대리인 주민등록번호"}, "850217-2345678", "edited")
    kept = export.decide({**raw, "label": "외국인등록번호"}, value, "confirmed", as_written=True)
    doc = {"source": ["a.pdf"], "doc_name": "위임장", "fields": [raw, edited, kept]}
    want = [(HIDDEN, HIDDEN), ("850217-*******", HIDDEN), (HIDDEN, HIDDEN)]
    tables = {"표": export.export_rows([doc])}
    for p in export.export_files([doc], ["xlsx", "csv", "txt"], tmp_path / "out", force=True):
        tables[p.suffix] = export.read_rows(p)
    assert set(tables) == {"표", ".xlsx", ".csv", ".txt"}
    for name, rows in tables.items():
        assert [(r[3], r[5]) for r in rows[1:]] == want, name
        assert "2345678" not in str(rows) and value not in str(rows), name
    assert doc["fields"][0]["value"] == value and edited["read_value"] == value     # 확인 화면·결과 JSON 값은 그대로


SECRET = ["위 임 장", "성명: 홍길동", "주민등록번호: 900101-1234567", "연락처: 010-1234-5678", "주소: 서울시 중구 세종대로 110"]


def _src(tmp_path):
    import pymupdf
    from conftest import make_pdf
    p = make_pdf(SECRET, tmp_path / "src.pdf")
    d = pymupdf.open(p)
    d.set_metadata({"title": "원본제목-비밀", "author": "작성자-비밀"})
    d.saveIncr()
    d.close()
    return p


def test_masked_copy_has_no_text_layer_metadata_and_keeps_original(tmp_path):
    import pypdfium2 as pdfium
    from Fuc.redact.redact import masked_copy
    src = _src(tmp_path)
    before = hashlib.sha256(src.read_bytes()).hexdigest()
    out, n = masked_copy([src], tmp_path / "masked.pdf", ALL, ocr=None)
    assert n >= 2                                                           # 가린 곳 수를 돌려준다(0이면 화면이 경고)
    assert hashlib.sha256(src.read_bytes()).hexdigest() == before          # 원본은 그대로
    pdf = pdfium.PdfDocument(out)
    assert all(pdf[i].get_textpage().count_chars() == 0 for i in range(len(pdf)))   # 글자 층 없음
    meta = out.read_bytes()
    assert b"\xec\x9b\x90\xeb\xb3\xb8" not in meta and "비밀".encode("utf-16-be") not in meta and b"pymupdf" not in meta.lower()
    assert all(v in ("", None) or "비밀" not in str(v) for v in pdf.get_metadata_dict().values())


@pytest.fixture(scope="module")
def ocr():
    import bridgedocs as bd
    return bd.make_ocr()


@pytest.mark.gpu
def test_masked_copy_hides_values_in_image(tmp_path, ocr):
    """가린 사본을 다시 OCR해도 원래 값(주민번호 뒷자리·전화 가운데·)이 나오지 않는다."""
    import pypdfium2 as pdfium
    import bridgedocs as bd
    from Fuc.redact.redact import masked_copy
    out, _ = masked_copy([_src(tmp_path)], tmp_path / "masked.pdf", ALL, ocr=None)
    img = pdfium.PdfDocument(out)[0].render(scale=150 / 72).to_pil()
    img.save(tmp_path / "m.png")
    text = " ".join(i["text"] for i in bd.ocr_items(ocr, tmp_path / "m.png")).replace(" ", "")
    assert "홍길동" in text and "90010" in text     # 가리지 않는 것은 남는다(글자 수 비율로 자르므로 이웃 글자 하나는 같이 가려질 수 있음)
    assert "1234567" not in text and "5678" in text and "-1234-" not in text


def test_label_field_masks_all_13_digits_and_corp_label_needs_checksum():
    assert mask_value({"label": "주민등록번호", "value": "9013011234567"}, DEFAULT_MASK) == HIDDEN   # '-'가 없으면 정확한 모양이 아님
    assert mask_value({"label": "법인등록번호", "value": "110111-0005078"}, DEFAULT_MASK) == "110111-0005078"
    assert mask_value({"label": "법인등록번호", "value": "901231-1234567"}, DEFAULT_MASK) == "901231-1234567"   # 검증 숫자는 보지 않음(결정 64)
    assert mask_value({"label": "대표자 주민등록번호", "value": "901231-1234567"}, DEFAULT_MASK) == "901231-*******"


def test_piece_rects_uses_line_above_as_label_and_widens_cut():
    from Fuc.redact.redact import piece_rects
    P = lambda t, x0, x1, y: {"text": t, "x0": x0, "y0": y, "x1": x1, "y1": y + 20}
    lines = [[{"text": "계좌번호", "parts": [P("계좌번호", 0, 80, 0)]},
              {"text": "110-234-56789", "parts": [P("110-234-56789", 0, 130, 30)]},
              {"text": "901231-1234567", "parts": [P("901231-1234567", 0, 140, 60)]}]]
    rects = piece_rects(lines, ["ocr"], ALL)
    assert any(r[2] == 30 - 2 for r in rects)                                  # 윗줄 라벨로 계좌도 가림
    rrn = [r for r in rects if r[2] == 60 - 2]
    assert rrn and rrn[0][1] <= 70 - 5                                         # 뒷자리 시작(7번째 글자)보다 반 글자 넘게 왼쪽부터
