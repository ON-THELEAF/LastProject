"""A경로: 관리자가 그린 칸 상자 자리만 잘라 PaddleOCR로 읽는다(Qwen을 쓰지 않음). 두 번째 판독은 같은 상자를 확대해 한 번 더."""
import tempfile
from pathlib import Path

from PIL import Image

from Fuc.path_a_ocr.path_a_ocr import lines_xy, ocr_items

PAD = 8      # 상자를 조금 넉넉히: 관리자가 글자 끝에 딱 붙여 그려도 잘리지 않게
SECOND_SCALE = 2.5      # 두 번째 판독: 같은 상자를 2.5배 확대해 다시 읽는다(2026-12-02 사용자 결정: 2~3배)


def box_pixels(box, size):
    """비율 상자 → 쪽 이미지 픽셀 (x0, y0, x1, y1). size = (너비, 높이)."""
    w, h = size
    return round(box["x0"] * w), round(box["y0"] * h), round(box["x1"] * w), round(box["y1"] * h)


def read_box(ocr, img, box, scale=1):
    """쪽 이미지에서 칸 상자 자리를 잘라(scale배 확대) OCR한 글자. 줄은 위→아래, 줄 안은 왼→오른. 글자가 없으면 ""."""
    x0, y0, x1, y1 = box_pixels(box, img.size)
    crop = img.crop((max(0, x0 - PAD), max(0, y0 - PAD), min(img.width, x1 + PAD), min(img.height, y1 + PAD)))
    if scale != 1:
        crop = crop.resize((round(crop.width * scale), round(crop.height * scale)), Image.LANCZOS)
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "box.png"
        crop.save(tmp)
        items = ocr_items(ocr, tmp)
    # 상자 끝에 걸린 라벨 구분 기호('성명: 김하늘'의 ':')는 값이 아니다
    return " ".join(L["text"] for L in lines_xy(items, tol=10 * scale)).strip(" :：·|")
