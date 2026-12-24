"""A경로: 관리자가 그린 칸 상자 자리만 잘라 PaddleOCR로 읽는다. 두 번째 판독은 read_pipeline이 정한다
(이름·번호·날짜·기관·주소 칸은 같은 상자를 확대해 Qwen에, 나머지는 확대해 PaddleOCR로 — 2026-12-02 사용자 결정)."""
import os
import re
import tempfile
from pathlib import Path

from PIL import Image

from Fuc.path_a_ocr.ctc_beam import line_candidates, merge_candidates
from Fuc.path_a_ocr.path_a_ocr import lines_xy, ocr_items

PAD = 8      # 상자를 조금 넉넉히 잘라 OCR한다(상자 밖 글자는 값에 넣지 않고, 걸친 글자를 찾는 데만 쓴다)
SECOND_SCALE = 2.5      # 두 번째 판독: 같은 상자를 2.5배 확대해 다시 읽는다(2026-12-02 사용자 결정: 2~3배)
EDGE_TOL = 2            # 옛 기준: 글자 상자가 칸 상자 선을 이만큼(px, 확대 전) 넘어 양쪽에 걸치면 '가장자리에 걸림'
EDGE_RATIO = float(os.environ.get("BD_EDGE_RATIO", "0.07"))   # 새 기준(결정 61): 글자 높이 × 이 비율. 220장 중앙 글자 높이로 2px와 맞춘다
EDGE_MARKS = " :：·|"     # 값 앞뒤에서 떼는 라벨 구분 기호(후보에도 같은 규칙)
CONF_MIN = 0.9          # PaddleOCR 글자 확신도가 이보다 낮으면 확인 필요


def box_pixels(box, size):
    """비율 상자 → 쪽 이미지 픽셀 (x0, y0, x1, y1). size = (너비, 높이)."""
    w, h = size
    return round(box["x0"] * w), round(box["y0"] * h), round(box["x1"] * w), round(box["y1"] * h)


def _over(a0, a1, edge):
    """글자 상자가 선 양쪽으로 넘은 길이 중 짧은 쪽(선에 안 걸리면 0 이하)."""
    return min(edge - a0, a1 - edge)


def edge_overs(items, inside, box):
    """→ (선을 넘은 가장 긴 길이 px, 글자 높이 대비 가장 큰 비율). 가로 선은 값 글자만 본다."""
    bx0, by0, bx1, by1 = box
    overs = [(_over(i["x0"], i["x1"], e), i["y1"] - i["y0"]) for i in items for e in (bx0, bx1)] + \
        [(_over(i["y0"], i["y1"], e), i["y1"] - i["y0"]) for i in inside for e in (by0, by1)]
    return max((o for o, _ in overs), default=0.0), max((o / h for o, h in overs if h > 0), default=0.0)


def edge_hit(over_px, over_ratio):
    """BD_EDGE=ratio면 글자 높이 대비 기준, 아니면 옛 2px 기준(측정으로 바꿀 때까지)."""
    return over_ratio > EDGE_RATIO if os.environ.get("BD_EDGE", "px") == "ratio" else over_px > EDGE_TOL


def read_box_info(ocr, img, box, scale=1, cands=False):
    """칸 상자 자리를 잘라(scale배 확대) OCR → {"text", "score": 가장 낮은 글자 확신도, "edge": 상자 선에 걸친 글자가 있는지,
    "cands": cands=True면 값 조각마다 OCR 후보 [(글, 확률)](FEAT-039), 아니면 None}.
    값 = 가운데가 상자 안에 있는 글자만(옆 칸 이름·윗줄·아랫줄 글자는 뺀다). 줄은 위→아래, 줄 안은 왼→오른."""
    x0, y0, x1, y1 = box_pixels(box, img.size)
    cx0, cy0 = max(0, x0 - PAD), max(0, y0 - PAD)
    crop = img.crop((cx0, cy0, min(img.width, x1 + PAD), min(img.height, y1 + PAD)))
    if scale != 1:
        crop = crop.resize((round(crop.width * scale), round(crop.height * scale)), Image.LANCZOS)
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "box.png"
        crop.save(tmp)
        items = ocr_items(ocr, tmp)
    bx0, by0, bx1, by1 = ((x0 - cx0) * scale, (y0 - cy0) * scale, (x1 - cx0) * scale, (y1 - cy0) * scale)
    inside = [i for i in items if bx0 <= i["cx"] <= bx1 and by0 <= i["cy"] <= by1]
    over_px, over_ratio = edge_overs(items, inside, (bx0, by0, bx1, by1))
    over_px /= scale        # 확대 전 px
    heights = sorted((i["y1"] - i["y0"]) / scale for i in inside)
    # 상자 끝에 걸린 라벨 구분 기호('성명: 김하늘'의 ':')는 값이 아니다
    text = " ".join(L["text"] for L in lines_xy(inside, tol=10 * scale)).strip(EDGE_MARKS)
    pieces = None
    if cands:       # 값 조각을 줄 순서대로 다시 인식해 후보를 받는다
        ordered = [p for L in lines_xy(inside, tol=10 * scale) for p in L["parts"]]
        pieces = [merge_candidates(c, EDGE_MARKS) for c in
                  line_candidates(ocr, [crop.crop((round(p["x0"]), round(p["y0"]), round(p["x1"]), round(p["y1"]))) for p in ordered])]
    return {"text": text, "score": min((i["score"] for i in inside), default=1.0), "edge": edge_hit(over_px, over_ratio), "cands": pieces,
            "edge_over": (round(over_px, 2), round(over_ratio, 4)), "glyph_h": heights[len(heights) // 2] if heights else None}


def read_box(ocr, img, box, scale=1):
    """칸 상자 자리의 글자만. 글자가 없으면 ""."""
    return read_box_info(ocr, img, box, scale)["text"]


def strip_printed(text, printed):
    """읽은 값에서 상자 안에 인쇄된 서식 글자('(서명 또는 인)', '(시·도)')를 뺀다. 띄어쓰기는 달라도 된다.
    글자가 2자 미만인 조각('-', '☎', '년')은 값의 일부일 수 있어 빼지 않는다."""
    out = text or ""
    pieces = sorted({q for p in printed or [] for q in (p, *p.split())}, key=lambda q: -len(q.replace(" ", "")))
    for q in pieces:
        if len(re.sub(r"[\W_]", "", q)) < 2:
            continue
        out = re.sub(r"\s*".join(map(re.escape, q.replace(" ", ""))), " ", out)
    return re.sub(r"\s+", " ", out).strip(" :：·|")
