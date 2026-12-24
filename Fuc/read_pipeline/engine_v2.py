"""읽기 엔진 새 방식(BD_ENGINE=new, 결정 50·51·60). 값은 문서 글자 조각에서만 만든다.
- 상자 칸(위치 출처 '상자'): 옛 A경로와 같다(상자 안 OCR → 인쇄 글자 빼기 → 확대 재판독). 자동 확정은 이 칸만.
- AI 칸(위치 출처 'AI'): Qwen은 값을 쓰지 않고 "조각 번호 + 그 조각에서 잘라 낼 부분"으로만 답한다.
  잘라 낼 부분은 띄어쓰기 차이만 허용해 조각 안에서 찾고, 값은 조각의 원래 글자다. 상태는 늘 확인 필요.
옛 방식 코드는 측정이 끝날 때까지 read_pipeline에 그대로 둔다(설계 2026-12-24)."""
import os
import re

R_IDS = "번호 검사 실패 — 확인하세요"
R_IDS_AMBIGUOUS = "번호 검사 실패(조각 안 같은 글자가 여러 자리) — 확인하세요"
R_AI = "위치 출처 AI — 확인하세요"


def engine():
    """'old'(A/B 경로) | 'new'. 측정을 통과할 때까지 기본은 old."""
    return "new" if os.environ.get("BD_ENGINE", "old") == "new" else "old"


def pieces_of(lines_list, routes):
    """쪽별 글자 줄(lines_xy) → 글자 조각 목록(읽기 순서). 조각 = PaddleOCR 글자 상자 하나 또는 PDF 글자 조각 하나.
    번호는 '쪽-순번'(1부터)."""
    out = []
    for pi, lines in enumerate(lines_list):
        n = 0
        src = "pdf" if routes[pi] == "pdf_text" else "ocr"
        for li, L in enumerate(lines or []):
            for p in L.get("parts") or [L]:
                if not p["text"].strip():     # 빈 조각은 번호를 주지 않는다(Qwen 목록만 길어짐)
                    continue
                n += 1
                out.append({"id": f"{pi + 1}-{n}", "page": pi, "line": li, "order": len(out), "text": p["text"],
                            "x0": p["x0"], "y0": p["y0"], "x1": p["x1"], "y1": p["y1"], "score": p.get("score", 1.0), "source": src})
    return out


def numbered_list(pieces, page):
    """Qwen에게 보여 줄 번호 붙은 조각 목록(한 줄에 글자 줄 하나)."""
    rows = {}
    for p in pieces:
        if p["page"] == page:
            rows.setdefault(p["line"], []).append(f"[{p['id']}] {p['text']}")
    return "\n".join("  ".join(v) for _, v in sorted(rows.items()))


ANSWER_FORM = ("한 줄에 하나씩 '항목: [번호] 부분' 으로만 답하세요(설명 없이). 부분은 그 조각에 적힌 글자 그대로 옮기고, "
               "값을 새로 쓰거나 고치지 마세요. 값이 두 조각에 걸치면 같은 항목을 읽는 순서대로 두 줄 쓰세요. 값이 없으면 '항목: 없음'.\n"
               "예:\n성명: [1-9] 김하늘\n주소: [1-17] 서울시 중구\n주소: [1-18] 세종대로 110\n비고: 없음\n")
IDS_PRE = "이것은 문서에서 항목 값이 적힌 글자 조각을 고르는 작업입니다. 아래 글자 조각마다 [번호]가 붙어 있습니다. " + ANSWER_FORM
NEW_IDS_Q = ("이것은 처음 보는 문서에서 꼭 필요한 항목(사람 이름·날짜·금액·주소·번호 등)을 15개 이하로 골라, 값이 적힌 글자 조각을 "
             "고르는 작업입니다. 아래 글자 조각마다 [번호]가 붙어 있습니다. 항목 이름은 문서에 적힌 칸 이름으로 쓰세요. " + ANSWER_FORM)


def ids_question(fm, keys, pieces, page):
    items = "\n".join(f'- "{k}": {joint_item(fm["fields"][k])}' for k in keys)
    form = "\n".join(f"{k}:" for k in keys)     # 채울 답 양식: 줄 첫머리를 항목 이름에 묶어 형식이 무너지지 않게
    return IDS_PRE + "항목:\n" + items + "\n\n글자 조각:\n" + numbered_list(pieces, page) + "\n\n아래 양식의 각 줄을 채워 답하세요:\n" + form


LINE_RE = re.compile(r"^\s*[-*]?\s*([^:：\[\]]+?)\s*[:：]\s*(.*)$")
PIECE_RE = re.compile(r"^\[(\d+-\d+)\]\s*(.*)$")


def parse_ids_answer(ans, keys=None):
    """답('항목: [번호] 부분' 줄들) → {항목: [[번호, 부분], …] | None(값 없음) | 'bad'(모양이 틀림)}. keys를 주면 그 항목만."""
    out = {}
    for line in (ans or "").splitlines():
        m = LINE_RE.match(re.sub(r"^\s*항목\s*[:：]\s*(?=[^:：\[]+[:：])", "", line))     # 설명의 '항목:'을 따라 쓴 답(칸 이름이 '항목'이면 둠)
        if not m:
            continue
        k, rest = m[1].strip().strip('"'), m[2].strip()
        if not k or (keys is not None and k not in keys) or out.get(k) == "bad":
            continue
        if rest in ("", "없음", "null", "None"):
            out.setdefault(k, None)
            continue
        pm = PIECE_RE.match(rest)
        if not pm or not pm[2].strip():
            out[k] = "bad"
            continue
        out[k] = (out.get(k) or []) + [[pm[1], pm[2].strip()]]
    return out


def _find_spaced(piece, part):
    """조각 글자에서 부분을 찾는다(띄어쓰기 차이만 허용). → 원래 글자 자리 [(시작, 끝)…]."""
    target = re.sub(r"\s", "", part)
    if not target:
        return []
    idx = [i for i, ch in enumerate(piece) if not ch.isspace()]
    squashed = "".join(piece[i] for i in idx)
    hits, start = [], squashed.find(target)
    while start >= 0:
        hits.append((idx[start], idx[start + len(target) - 1] + 1))
        start = squashed.find(target, start + 1)
    return hits


def value_from_ids(answer, pieces, page=None):
    """[[번호, 부분], …] → {"value", "ids", "problem", "ambiguous"}. 값은 조각의 원래 글자를 띄어쓰기 하나로 잇는다.
    page: Qwen에게 보여 준 쪽(0부터). 다른 쪽 번호는 번호 검사 실패."""
    if answer is None:
        return {"value": "", "ids": [], "problem": "", "ambiguous": False}
    if answer == "bad":
        return {"value": "", "ids": [], "problem": R_IDS, "ambiguous": False}
    by_id = {p["id"]: p for p in pieces if page is None or p["page"] == page}
    asked = [a[1] for a in answer]
    ids = [a[0] for a in answer]
    if len(set(ids)) != len(ids) or any(i not in by_id for i in ids):
        return {"value": "", "ids": ids, "problem": R_IDS, "ambiguous": False, "parts": asked}
    orders = [by_id[i]["order"] for i in ids]
    if orders != sorted(orders):
        return {"value": "", "ids": ids, "problem": R_IDS, "ambiguous": False, "parts": asked}
    parts = []
    for pid, part in answer:
        hits = _find_spaced(by_id[pid]["text"], part)
        if len(hits) != 1:
            return {"value": "", "ids": ids, "problem": R_IDS_AMBIGUOUS if hits else R_IDS, "ambiguous": len(hits) > 1, "parts": asked}
        s, e = hits[0]
        parts.append(by_id[pid]["text"][s:e])
    return {"value": " ".join(parts), "ids": ids, "problem": "", "ambiguous": False, "parts": asked}


def union_box(pieces, ids):
    ps = [p for p in pieces if p["id"] in ids]
    if not ps:
        return None
    return {"x0": min(p["x0"] for p in ps), "y0": min(p["y0"] for p in ps), "x1": max(p["x1"] for p in ps), "y1": max(p["y1"] for p in ps)}


def ids_in_box(pieces, page, box):
    """상자 칸: 쪽 글자 조각 중 가운데가 상자 안에 있는 것(SPEC-020 양식 등록 제안에 씀)."""
    x0, y0, x1, y1 = box
    return [p["id"] for p in pieces if p["page"] == page and x0 <= (p["x0"] + p["x1"]) / 2 <= x1 and y0 <= (p["y0"] + p["y1"]) / 2 <= y1]


def decide_ai(spec, got, second, second_failed):
    """AI 칸 판정(상태는 늘 확인 필요). 사유 우선순위: 번호 검사 → 빈 값 → 형식 → 두 번째 판독 → 위치 출처 AI."""
    value = got["value"]
    zoom = zoom_second(spec)
    sec = None if not zoom else (False if second_failed or second is None or not value else same_value(spec, value, second))
    if got["problem"]:
        reason = got["problem"]
    elif not value:
        reason = R_EMPTY
    elif format_problem(spec, value):
        reason = format_problem(spec, value)
    elif zoom and second_failed:
        reason = R_FAILED
    elif sec is False:
        reason = R_SECOND
    else:
        reason = R_AI
    second_v = clean(spec["kind"], second, spec) if second else ""
    cands = list(dict.fromkeys(v for v in (value, second_v) if v))
    return {"value": value, "status": "review", "reason": reason, "candidates": cands,
            "checks": {"second": sec, "ids": not got["problem"], "qwen_parts": got.get("parts")},   # qwen_parts: 측정용(Qwen이 옮긴 글자)
            "glyph_ids": got["ids"], "ambiguous": got["ambiguous"]}


def ai_row(key, sp, got, pieces, page, model, proc, pages, ocr, check):
    """AI 칸 하나: 두 번째 판독(이름·사람·번호·날짜·기관·주소 칸만, 고른 조각 자리를 확대해 Qwen에 OCR 힌트 없이) + 판정."""
    box = union_box(pieces, got["ids"])
    second, failed = None, False
    if zoom_second(sp) and box and got["value"]:
        check()
        try:
            second = zoom_raw(model, proc, pages[page], box)
        except Exception:   # 두 번째 판독 실패: 그 칸만 사유를 남긴다
            failed = True
    r = decide_ai(sp, got, second, failed)
    if common_on() and ocr is not None and box and any(p["source"] == "ocr" for p in pieces if p["id"] in got["ids"]):
        crops = [pages[page].crop((round(p["x0"]), round(p["y0"]), round(p["x1"]), round(p["y1"])))
                 for p in pieces if p["id"] in got["ids"]]
        try:
            gaps = [g for g in map(ocr_gap, line_candidates(ocr, crops)) if g is not None]
        except Exception:
            gaps = []
        r["checks"]["ocr_gap"] = round(min(gaps), 4) if gaps else None
        if gaps and min(gaps) < OCR_GAP_MIN and r["reason"] == R_AI:
            r["reason"] = R_OCR_GAP
    line_box = [round(box[k]) for k in ("x0", "y0", "x1", "y1")] if box else None
    return {"key": key, "label": sp["label"], "kind": sp["kind"], "page": page + 1, "line_box": line_box,
            "path": "B", "source_of_box": "AI", **r}


def read_fields_v2(fm, model, proc, ocr, pages, lines_list, routes, check):
    """등록 양식 읽기(새 방식). 상자 칸 = 옛 A경로 그대로 + 위치 출처 '상자'. 상자 없는 칸 = AI 칸(조각 번호 답)."""
    pieces = pieces_of(lines_list, routes)
    specs = fm["fields"]
    boxed = {k for k, sp in specs.items() if sp.get("box") and sp["box"]["page"] <= len(pages)}
    asked = [k for k in specs if k not in boxed]
    answers = {}
    if asked:
        check()
        answers = parse_ids_answer(ask(model, proc, pages[0], ids_question(fm, asked, pieces, 0), max_new=40 * len(asked) + 60)[0], asked)
    out, aligned = [], {}
    for key, sp in specs.items():
        check()
        if key in boxed:
            pi = sp["box"]["page"] - 1
            if pi not in aligned:
                aligned[pi] = align_page(fm, pages[pi], lines_list[pi], pi + 1)
            img, m, failed = aligned[pi]
            r = read_a_field(sp, model, proc, ocr, img, lines_list[pi], check)
            box = box_pixels(sp["box"], img.size)
            page_box = to_page(m, box) if m else list(box)
            row = _row(key, sp, flag_review(r, R_ALIGN) if failed else r, pi, page_box, "A", lines_list[pi])
            out.append({**row, "source_of_box": "상자", "glyph_ids": ids_in_box(pieces, pi, page_box)})
        else:
            got = value_from_ids(answers.get(key), pieces, page=0)
            out.append(ai_row(key, sp, got, pieces, 0, model, proc, pages, ocr, check))
    return out


def read_unknown_v2(name, model, proc, ocr, pages, lines_list, routes, check):
    """양식 모름(새 방식): 쪽마다 Qwen이 항목을 골라 조각 번호로 답한다(합쳐 15개까지). 모든 칸은 AI 칸."""
    pieces = pieces_of(lines_list, routes)
    picked, page_of = {}, {}
    for pi in range(len(lines_list)):
        check()
        if len(picked) >= 15:
            break
        q = NEW_IDS_Q + "\n글자 조각:\n" + numbered_list(pieces, pi)
        for k, v in parse_ids_answer(ask(model, proc, pages[pi], q, max_new=900)[0]).items():
            if k not in picked and len(picked) < 15 and re.search(r"[가-힣A-Za-z]", k):
                picked[k], page_of[k] = v, pi
    fm = custom_form(name, list(picked))
    return fm, [ai_row(k, fm["fields"][k], value_from_ids(v, pieces, page=page_of[k]), pieces, page_of[k], model, proc, pages, ocr, check)
                for k, v in picked.items()]


# 함수 안에서만 쓰는 다른 기능의 이름: 맨 아래에서 불러온다(서로 부르는 기능끼리 순환해도 됨)
from DB.forms import custom_form, joint_item  # noqa: E402
from Fuc.hallucination_check.hallucination_check import zoom_raw  # noqa: E402
from Fuc.hallucination_check.verify import (OCR_GAP_MIN, R_ALIGN, R_EMPTY, R_FAILED, R_OCR_GAP, R_SECOND,  # noqa: E402
                                            common_on, flag_review, format_problem, same_value, zoom_second)
from Fuc.path_a_ocr.box_read import box_pixels  # noqa: E402
from Fuc.path_a_ocr.align import to_page  # noqa: E402
from Fuc.path_a_ocr.ctc_beam import line_candidates, ocr_gap  # noqa: E402
from Fuc.path_b_vlm.path_b_vlm import ask  # noqa: E402
from Fuc.scoring.scoring import clean  # noqa: E402
from Fuc.read_pipeline.read_pipeline import _row, align_page, read_a_field  # noqa: E402
