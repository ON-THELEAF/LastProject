"""양식 등록의 'AI가 먼저 그리기': 표 선(그림 처리)과 읽은 글자(OCR)로 칸 상자와 칸 이름을 제안한다. 읽기·판정에는 쓰지 않는다.
shortcut: 칸 이름은 아래 낱말이 든 글자만 본다. 낱말에 없는 이름의 칸은 사람이 그린다."""
import re

import cv2
import numpy as np

LABEL = re.compile(r"성명|명칭|이름|성함|주소|소재지|거소|번호|일자|날짜|생년월일|연락처|전화|관계|사유|금액|기간|용도|차종|직업|직위|상호|대표|"
                   r"기관명|학교명|학과|학년|병명|은행|예금주|면적|지목|수량|국가|도시|세대주|신청인|대리인|발생일|발급일|접수일|내용")
MAX_LABEL = 16      # 이보다 긴 글은 안내문이지 칸 이름이 아니다
GAP = 4             # 상자를 선과 글자에서 띄우는 px


def _lines(img):
    """(가로 선, 세로 선) 그림. 글자는 짧아서 남지 않는다."""
    gray = np.asarray(img.convert("L"))
    ink = (gray < 235).astype(np.uint8)
    h, w = ink.shape
    return (cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, max(w // 15, 20)), np.uint8)),
            cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((max(h // 45, 14), 1), np.uint8)))


def _first(run, start, step):
    """run[start]에서 step 방향으로 처음 선이 있는 자리 또는 None."""
    i = start
    while 0 <= i < len(run):
        if run[i]:
            return i
        i += step
    return None


def _cell(hs, vs, x, y):
    """(x, y)를 둘러싼 표 칸 (x0, y0, x1, y1) 또는 None(위아래 선이 없음). 양옆 세로선이 없으면 위 가로선이 끝나는 곳까지."""
    h, w = hs.shape
    if not (0 <= x < w and 0 <= y < h):
        return None
    y0, y1 = _first(hs[:, x], y, -1), _first(hs[:, x], y, 1)
    if y0 is None or y1 is None:
        return None
    top = hs[y0]
    x0, x1 = _first(vs[y], x, -1), _first(vs[y], x, 1)
    if x0 is None:
        x0 = next((i for i in range(x, -1, -1) if not top[i]), -1) + 1
    if x1 is None:
        x1 = next((i for i in range(x, w) if not top[i]), w) - 1
    return x0, y0, x1, y1


def _within(t, c):
    return c[0] <= (t["x0"] + t["x1"]) / 2 <= c[2] and c[1] <= (t["y0"] + t["y1"]) / 2 <= c[3]


def _name(text):
    """칸 이름: 앞 번호와 괄호 안 설명, 기호를 뺀다."""
    out = re.sub(r"\([^)]*\)?|\[[^\]]*\]?", "", text)
    out = re.sub(r"^[\s\d①-⑳.,·:*□■√∨-]+|[\s:：*]+$", "", out)
    return re.sub(r"\s+", " ", out).strip()


def _is_label(text):
    bare = re.sub(r"\s", "", _name(text))
    return 1 < len(bare) <= MAX_LABEL and bool(LABEL.search(bare))


def _area(t, cell, texts, hs, vs):
    """칸 이름 글자 t에 딸린 값 자리 (x0, y0, x1, y1) 또는 None."""
    x0, y0, x1, y1 = cell
    height = t["y1"] - t["y0"]
    others = [o for o in texts if o is not t and _within(o, cell)]
    free = lambda c: c and c[2] - c[0] > 3 * height and not any(_is_label(o["text"]) for o in texts if _within(o, c))
    if y1 - t["y1"] >= 1.7 * height and t["y1"] < y0 + 0.5 * (y1 - y0) and not any(o["y0"] > t["y1"] for o in others):
        return x0, t["y1"], x1, y1                                  # 이름 아래에 쓰는 높은 칸
    if x1 - t["x1"] > max(6 * height, 0.55 * (x1 - x0)) and not any(_is_label(o["text"]) for o in others):
        return t["x1"], y0, x1, y1                                  # 같은 칸의 오른쪽
    cy = min(max(round((t["y0"] + t["y1"]) / 2), y0 + 1), y1 - 1)
    right = _cell(hs, vs, x1 + 6, cy)
    if free(right):
        return right
    below = _cell(hs, vs, min((x0 + x1) // 2, hs.shape[1] - 1), y1 + 6)
    return below if free(below) else None


def _overlap(a, b):
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return max(w, 0) * max(h, 0) / max(min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])), 1)


def propose(img, texts, page):
    """쪽 그림과 읽은 글자 [{"text", "x0", "y0", "x1", "y1"}](그림 px) → [{"label", "kind": "auto", "box": 쪽 비율}], 위→아래."""
    if not texts:
        return []
    hs, vs = _lines(img)
    w, h = img.size
    taken, names, out = [], {}, []
    for t in sorted(texts, key=lambda t: (round(t["y0"] / 12), t["x0"])):
        if not _is_label(t["text"]):
            continue
        cell = _cell(hs, vs, int((t["x0"] + t["x1"]) / 2), int((t["y0"] + t["y1"]) / 2))
        area = cell and _area(t, cell, texts, hs, vs)
        if not area:
            continue
        box = (area[0] + GAP, area[1] + GAP, area[2] - GAP, area[3] - GAP)
        if box[2] - box[0] < 20 or box[3] - box[1] < 8 or any(_overlap(box, b) > 0.5 for b in taken):
            continue
        taken.append(box)
        name = _name(t["text"])
        names[name] = names.get(name, 0) + 1
        out.append({"label": name if names[name] == 1 else f"{name} {names[name]}", "kind": "auto",
                    "box": {"page": page, "x0": round(box[0] / w, 4), "y0": round(box[1] / h, 4), "x1": round(box[2] / w, 4), "y1": round(box[3] / h, 4)}})
    return out
