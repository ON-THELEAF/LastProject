"""가린 사본(SPEC-019): 주민·외국인등록번호 라벨의 값 자리에 있는 글은 잘못 읽었어도 칠한다(결정 90). 번호는 모두 합성 값."""
import hashlib

import pytest

from Fuc.redact.redact import DEFAULT_MASK, HIDDEN, mask_text, mask_value, piece_rects

L = "주민등록번호"
BAD = ["850217-234567", "85027-2345678", "850217-23456789", "850217-2O45678", "850217-l345678", "850217-23이5678",
       "850217=2345678", "850217.2345678", "85O217 - 234567"]


def part(text, x, y, w=None):
    return {"text": text, "x0": x, "y0": y, "x1": x + (w or 20 * len(text)), "y1": y + 30}


def painted(*parts, opts=DEFAULT_MASK):
    """조각마다 칠한 너비 비율(0~1). 줄은 실제와 같이 lines_xy로 묶는다."""
    from Fuc.path_a_ocr.path_a_ocr import lines_xy
    items = [{**p, "cx": (p["x0"] + p["x1"]) / 2, "cy": (p["y0"] + p["y1"]) / 2} for p in parts]
    rects = piece_rects([lines_xy(items)], ["ocr"], opts)
    out = []
    for p in parts:
        xs = {x for _, a, y0, b, y1 in rects if y0 <= p["y0"] and y1 >= p["y1"] for x in range(round(max(a, p["x0"])), round(min(b, p["x1"])))}
        out.append(len(xs) / (p["x1"] - p["x0"]))
    return out


@pytest.mark.parametrize("label", [L, "외국인등록번호", "대리인 주민 등록 번호", "주민등록번호(외국인등록번호)", "주민(법인)등록번호", "주민등록번호·법인등록번호",
                                   "추민등록번호", "주민동록번호"])
@pytest.mark.parametrize("value", BAD)
def test_misread_number_beside_label_is_painted_whole(label, value):
    lab, val, name = painted(part(label, 0, 0), part(value, 500, 0), part("성명 김하늘", 900, 0))
    assert val == 1 and lab == 0 and name == 0


def test_value_box_overlapping_the_label_box():
    """실제 OCR에서 라벨과 번호 상자가 19px쯤 겹친 배치."""
    assert painted(part(L, 520, 0, 153), part("880821-119607", 654, 3, 224))[1] == 1


def test_text_of_the_row_above_does_not_stop_the_search():
    """실제 배치: 기운 스캔에서 윗줄의 '년 월 일'이 라벨과 번호 사이에 끼었다."""
    got = painted(part("년", 913, -31), part("월", 996, -31), part(L, 775, 0, 136), part("911018-141603", 920, 11, 222))
    assert got[3] == 1 and got[0] == got[1] == 0


def test_exact_number_keeps_front_and_label():
    lab, val = painted(part(L, 0, 0), part("850217-2345678", 500, 0))
    assert lab == 0 and 0.5 <= val < 0.65            # 뒷자리와 글자 폭 여유만


@pytest.mark.parametrize("dy", [0, 14, 34])
@pytest.mark.parametrize("back", ["2345678", "234567"])
def test_number_split_into_pieces_or_lines(dy, back):
    """앞뒤가 다른 조각, 어긋난 줄, 위아래 두 줄. 라벨은 두 줄의 가운데에 있다."""
    _, front, rear = painted(part(L, 0, dy // 2), part("850217-", 500, 0), part(back, 500 if dy == 34 else 660, dy))
    assert rear == 1


def test_label_above_column_of_values():
    got = painted(part("성명", 0, 0), part(L, 300, 0), part("주소", 700, 0),
                  part("김하늘", 0, 45), part("850217-2345678", 300, 45), part("서울시 중구 110", 700, 45),
                  part("박서준", 0, 90), part("900101-123456", 300, 90), part("부산시 남구 22", 700, 90))
    assert got[7] == 1 and 0.5 <= got[4] < 0.65
    assert [g for i, g in enumerate(got) if i not in (4, 7)] == [0] * 7


def test_header_row_with_corp_number_beside():
    """머리줄이 '주민등록번호 | 법인등록번호'면 정확한 주민번호도 새고 법인번호가 칠해졌다."""
    got = painted(part(L, 0, 0), part("법인등록번호", 400, 0), part("850217-2345678", 0, 45), part("110111-0005078", 400, 45))
    assert got[2] > 0.5 and got[0] == got[1] == 0


def test_label_and_value_in_one_piece():
    text = L + ": 850217-234567 성명: 김하늘"
    width = len(text) + 11          # 한글 11자는 두 배 너비
    (share,) = painted(part(text, 0, 0))
    assert 13 / width <= share <= 17 / width


def test_long_hangul_after_number_does_not_shift_the_paint():
    """한글이 숫자보다 넓어서, 글자 수로만 자르면 뒷자리 앞부분이 남았다. 자리는 맑은 고딕으로 잰다."""
    from PIL import ImageFont
    f = ImageFont.truetype("C:/Windows/Fonts/malgun.ttf", 26)
    for head, tail in (("", " 연락처 없음 비고 기타 사항입니다 확인함"), ("주민등록번호 ", " 연락처 없음 비고 기타 사항입니다"), ("성명 김하늘 대리인 주민등록번호 ", "")):
        text = head + "850217-2345678" + tail
        rects = piece_rects([[{"text": text, "parts": [part(text, 0, 0, f.getlength(text))]}]], ["ocr"], DEFAULT_MASK)
        a, b = f.getlength(head + "850217-"), f.getlength(head + "850217-2345678")
        assert min(r[1] for r in rects) <= a and max(r[3] for r in rects) >= b, text
        assert min(r[1] for r in rects) > f.getlength(head + "8502") and max(r[3] for r in rects) < b + 60


def test_other_registration_labels_are_not_rrn_labels():
    for label in ("사업자등록번호", "법인등록번호", "자동차등록번호", "등록번호", "대표자 사업자등록번호"):
        assert mask_value({"label": label, "value": "123-45-6789"}, DEFAULT_MASK) == "123-45-6789"


def test_neighbours_and_unlabelled_numbers_stay():
    got = painted(part(L, 0, 0), part("연락처", 300, 0), part("010-1234-5678", 500, 0),
                  part("생년월일", 0, 60), part("1985-02-17", 300, 60), part("법인등록번호", 0, 120), part("110111-0005078", 300, 120))
    assert got == [0] * 7
    assert painted(part(L, 0, 0), part("850217-234567", 500, 0), opts={**DEFAULT_MASK, "rrn": False}) == [0, 0]


@pytest.mark.parametrize("label", ["주민등록번호·법인등록번호", "주민등록번호 또는 법인등록번호", "외국인등록번호/법인등록번호", "법인등록번호·주민등록번호", "주민(법인)등록번호"])
def test_label_naming_both_masks_exact_number(label):
    assert mask_value({"label": label, "value": "850217-2345678"}, DEFAULT_MASK) == "850217-*******"
    assert mask_value({"label": label, "value": "850217-234567"}, DEFAULT_MASK) == HIDDEN
    assert mask_text(f"{label} 850217-2345678", DEFAULT_MASK)[0] == f"{label} 850217-*******"


def test_corp_label_alone_is_still_not_masked():
    for label in ("법인등록번호", "신청인 법인등록번호"):
        assert mask_value({"label": label, "value": "110111-0005078"}, DEFAULT_MASK) == "110111-0005078"
    assert mask_text("주민등록번호 850217-2345678 법인등록번호 110111-0005078", DEFAULT_MASK)[0] == "주민등록번호 850217-******* 법인등록번호 110111-0005078"


@pytest.mark.parametrize("value", ["850217-234567", "850217-2O45678", "850217=2345678"])
def test_copy_pixels_are_black_and_original_is_untouched(tmp_path, monkeypatch, value):
    """만든 PDF를 다시 그림으로 열어 번호 자리가 까맣고 라벨은 그대로인지 본다."""
    import pypdfium2 as pdfium
    from PIL import Image, ImageDraw
    import bridgedocs as bd
    from Fuc.path_a_ocr.path_a_ocr import lines_xy
    from Fuc.redact.redact import masked_copy
    lab, val = part(L, 80, 100), part(value, 400, 100)
    img = Image.new("RGB", (1240, 400), "white")
    ImageDraw.Draw(img).rectangle([80, 105, 200, 125], fill="gray")
    src = tmp_path / "s.png"
    img.save(src)
    before = hashlib.sha256(src.read_bytes()).hexdigest()
    items = [{**p, "cx": (p["x0"] + p["x1"]) / 2, "cy": 115} for p in (lab, val)]
    monkeypatch.setattr(bd, "read_pages", lambda *a, **k: ([img], [lines_xy(items)], ["ocr"]))
    out, n = masked_copy([src], tmp_path / "m.pdf", DEFAULT_MASK, None)
    pdf = pdfium.PdfDocument(out)
    got = pdf[0].render(scale=150 / 72).to_pil().convert("L").resize(img.size)
    assert n and pdf[0].get_textpage().count_chars() == 0
    pdf.close()
    assert max(got.crop((402, 103, 398 + 20 * len(value), 127)).tobytes()) < 40
    assert min(got.crop((85, 108, 195, 122)).tobytes()) > 100
    assert hashlib.sha256(src.read_bytes()).hexdigest() == before
