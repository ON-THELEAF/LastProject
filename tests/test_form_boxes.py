"""AI가 칸 상자 먼저 그리기(2026-12-30): 표 선과 읽은 글자로 상자·칸 이름을 제안한다."""
from PIL import Image, ImageDraw

from Fuc.form_boxes.form_boxes import propose


def sheet(rows):
    """600×400 표. rows: [(y0, y1, [(x0, x1, 글)])] → (그림, OCR 줄 모양의 글자)."""
    img = Image.new("RGB", (600, 400), "white")
    d, texts = ImageDraw.Draw(img), []
    for y0, y1, cells in rows:
        for x0, x1, text in cells:
            d.rectangle((x0, y0, x1, y1), outline="black", width=2)
            if text:
                box = {"text": text, "x0": x0 + 8, "y0": y0 + 8, "x1": x0 + 8 + 14 * len(text), "y1": y0 + 24}
                d.rectangle((box["x0"], box["y0"], box["x1"], box["y1"]), fill=(245, 245, 245))      # 글자 자리(선으로 잡히지 않게 옅게)
                texts.append(box)
    return img, texts


def centers(got):
    return {f["label"]: ((f["box"]["x0"] + f["box"]["x1"]) * 300, (f["box"]["y0"] + f["box"]["y1"]) * 200) for f in got}


def inside(point, x0, y0, x1, y1):
    return x0 <= point[0] <= x1 and y0 <= point[1] <= y1


def test_empty_cell_beside_or_under_a_label_becomes_a_box():
    img, texts = sheet([(40, 72, [(20, 140, "성명"), (140, 340, ""), (340, 440, "전화번호"), (440, 580, "")]),
                        (100, 170, [(20, 580, "주소")])])
    got = centers(propose(img, texts, 1))
    assert set(got) == {"성명", "전화번호", "주소"}
    assert inside(got["성명"], 140, 40, 340, 72) and inside(got["전화번호"], 440, 40, 580, 72) and inside(got["주소"], 20, 124, 580, 170)


def test_a_filled_value_is_still_boxed_and_printed_notes_are_not_fields():
    img, texts = sheet([(40, 72, [(20, 140, "성명"), (140, 340, "김가짜")]), (100, 140, [(20, 580, "유의사항을 읽고 작성합니다")])])
    got = propose(img, texts, 1)
    assert [f["label"] for f in got] == ["성명"]
    assert got[0]["box"]["page"] == 1 and got[0]["box"]["x0"] < 160 / 600 and got[0]["box"]["x1"] > 320 / 600


def test_same_label_twice_gets_different_names():
    img, texts = sheet([(40, 72, [(20, 140, "성명"), (140, 340, "")]), (100, 132, [(20, 140, "성명"), (140, 340, "")])])
    assert [f["label"] for f in propose(img, texts, 1)] == ["성명", "성명 2"]


def test_blank_page_gives_nothing():
    assert propose(Image.new("RGB", (600, 400), "white"), [], 1) == []


def test_suggest_boxes_uses_the_last_blank_form(monkeypatch):
    import pytest

    import web_api
    svc = type("Svc", (), {"suggest_boxes": lambda self, pages: [{"label": f"칸{len(pages)}", "kind": "auto"}]})()
    api = web_api.Api(svc)
    with pytest.raises(ValueError, match="다시 올려"):
        api.suggest_boxes()
    api.blank[1] = ["쪽1", "쪽2"]
    assert api.suggest_boxes() == {"fields": [{"label": "칸2", "kind": "auto"}]}
