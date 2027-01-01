"""A경로: 스캔 페이지를 등록 서식 자리에 맞춘다(2026-12-02 사용자 결정, 방법 1).
등록할 때 저장한 인쇄 글자 위치(anchors)와 이 페이지 OCR 글자 위치를 짝지어 밀림·기울기·크기를 구하고,
페이지를 등록 서식 좌표로 옮긴다. 짝이 모자라거나 잘 안 맞으면 None(= 정렬 실패 → 그 문서 A경로 칸은 확인 필요)."""
import re

import numpy as np
from PIL import Image

ALIGN_MIN = 6       # 맞출 인쇄 글자 짝이 이보다 적으면 실패
ALIGN_TOL = 0.006   # 짝마다 남는 어긋남 허용(쪽 너비 비율, A4 1654px 기준 약 10px)


def _key(t):
    return re.sub(r"\W", "", t or "")


def usable_anchors(anchors, page):
    """그 쪽에서 자리 맞추기에 쓸 수 있는 글자 수: 한 번만 나오는 2자 이상 글자(_pairs와 같은 기준)."""
    keys = [_key(a["text"]) for a in anchors if a.get("page", 1) == page]
    return sum(len(k) >= 2 and keys.count(k) == 1 for k in keys)


def _pairs(lines, anchors, page, size):
    """(등록 좌표 px, 페이지 좌표 px) 짝. 양쪽 모두 한 번만 나오는 글자(2자 이상)만 쓴다."""
    w, h = size
    reg = {}
    for a in anchors:
        if a.get("page", 1) == page and len(_key(a["text"])) >= 2:
            reg.setdefault(_key(a["text"]), []).append((a["x"] * w, a["y"] * h))
    got = {}
    for L in lines or []:
        for p in L.get("parts", [L]):
            got.setdefault(_key(p["text"]), []).append(((p["x0"] + p["x1"]) / 2, (p["y0"] + p["y1"]) / 2))
    return [(reg[k][0], got[k][0]) for k in reg if len(reg[k]) == 1 and len(got.get(k, [])) == 1]


def _fit(src, dst):
    """dst ≈ [[a,-b],[b,a]]·src + t (닮음 변환) 최소제곱."""
    A, y = [], []
    for (x, yy), (u, v) in zip(src, dst):
        A += [[x, -yy, 1, 0], [yy, x, 0, 1]]
        y += [u, v]
    a, b, tx, ty = np.linalg.lstsq(np.array(A), np.array(y), rcond=None)[0]
    return a, b, tx, ty


def _apply(m, pts):
    a, b, tx, ty = m
    return [(a * x - b * y + tx, b * x + a * y + ty) for x, y in pts]


def find_transform(lines, anchors, page, size):
    """등록 좌표 → 페이지 좌표 변환 (a, b, tx, ty), 실패하면 None. 어긋난 짝은 빼고 다시 맞춘다."""
    pairs = _pairs(lines, anchors, page, size)
    tol = ALIGN_TOL * size[0]
    for _ in range(3):
        if len(pairs) < ALIGN_MIN:
            return None
        m = _fit([s for s, _ in pairs], [d for _, d in pairs])
        err = [np.hypot(px - u, py - v) for (px, py), (_, (u, v)) in zip(_apply(m, [s for s, _ in pairs]), pairs)]
        keep = [p for p, e in zip(pairs, err) if e <= tol]
        if len(keep) == len(pairs):
            scale = np.hypot(m[0], m[1])
            return m if 0.9 <= scale <= 1.05 else None      # 결정 141: 90~105%만
        pairs = keep
    return None


def warp(img, m):
    """페이지 → 등록 서식 좌표의 이미지(같은 크기). 바깥은 흰색."""
    a, b, tx, ty = m
    return img.transform(img.size, Image.AFFINE, (a, -b, tx, b, a, ty), resample=Image.BICUBIC,
                         fillcolor=(255, 255, 255) if img.mode == "RGB" else 255)


def to_page(m, box_px):
    """등록 좌표 상자 (x0, y0, x1, y1) → 원래 페이지 좌표(확인 화면 표시용)."""
    x0, y0, x1, y1 = box_px
    pts = _apply(m, [(x0, y0), (x1, y0), (x0, y1), (x1, y1)])
    return [round(min(p[0] for p in pts)), round(min(p[1] for p in pts)), round(max(p[0] for p in pts)), round(max(p[1] for p in pts))]
