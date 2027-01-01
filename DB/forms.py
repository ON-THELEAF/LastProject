"""문서 양식(칸·칸 종류·칸 상자·AI 질문) 만들기. 코드에는 양식을 두지 않는다.
- 사용자 양식만 있다: 새 문서 종류.json (storage.custom_forms). 칸마다 이름·종류(kind)·칸 상자(box)를 저장하고, 종류가 없으면 칸 이름으로 짐작한다.
- 기본 양식 6종(DB/기본 양식.json)은 2026-12-02에 지웠다(2단계 대조 결정 4).
모양: {"id", "name", "words", "fields": {key: 칸 설정}, "rules": []}
- words: 빈 서식에 인쇄된 글자(제목·고유 문구). 양식 판별에 쓴다(2026-12-02). 칸 설정의 printed: 칸 상자 안에 인쇄된 글자('(서명 또는 인)')."""
import re

from Fuc.path_a_ocr.align import ALIGN_MIN, usable_anchors
from Fuc.redact.redact import find_spans

KINDS = ("name", "person", "date", "amount", "number", "text", "flag", "owners", "grade", "choice")
PRE = ("이것은 문서 이미지에 인쇄·기재된 글자를 그대로 옮겨 적는 작업입니다. "
       "설명이나 문장 없이 값만 한 줄로 답하세요. 문서에 없거나 읽을 수 없으면 '없음'이라고만 답하세요.\n")
KIND_ASK = {"date": " YYYY-MM-DD 형식으로 적으세요.", "amount": " 쉼표 포함 숫자로만 적으세요(예: 120,000,000).",
            "number": " 숫자만 적으세요(예: 84.97).", "name": " 사람·회사·기관의 이름만 적으세요.", "flag": " '있음' 또는 '없음'만 적으세요."}
# 사용자 양식의 칸 이름은 문서에 그대로 적혀 있지 않을 수 있다('임대차 시작일' ↔ '…까지 임차인에게 인도하고')
SAME_MEANING = " 칸 이름이 문서에 그대로 없으면 뜻이 같은 항목의 값을 적으세요."


def guess_kind(label):
    """칸 이름으로 칸 종류를 짐작한다(사용자가 종류를 정하지 않은 칸). 모르면 text."""
    s = re.sub(r"\s", "", label or "")
    if re.search(r"(일자|날짜|일시|년월일|기간)$", s) or (s.endswith("일") and not s.endswith(("요일", "휴일"))):
        return "date"
    if re.search(r"(금액|대금|가격|보증금|최고액|비용|차임|월세|임대료|금$|료$|비$|액$)", s):
        return "amount"
    if re.search(r"(면적|㎡|수량|개수|층수)", s):
        return "number"
    if re.search(r"(성명|이름|소유자|대표자|명의인)", s) or (s.endswith("인") and len(s) <= 4):     # 임대인·매수인·대리인
        return "name"
    if re.search(r"(유무|여부)$", s):
        return "flag"
    return "text"


def field_kind(label, kind=None):
    """정해 둔 칸 종류가 맞으면 그대로, 아니면 칸 이름으로 짐작."""
    return kind if kind in KINDS else guess_kind(label)


def valid_box(box):
    """칸 상자 {"page": 1부터, "x0","y0","x1","y1": 쪽 크기 대비 0~1 비율} → 맞으면 그 상자, 아니면 None(그 칸은 B경로)."""
    if not isinstance(box, dict) or type(box.get("page")) is not int or box["page"] < 1:
        return None
    xy = [box.get(k) for k in ("x0", "y0", "x1", "y1")]
    if not all(type(v) in (int, float) and 0 <= v <= 1 for v in xy) or xy[0] >= xy[2] or xy[1] >= xy[3]:
        return None
    return {"page": box["page"], **dict(zip(("x0", "y0", "x1", "y1"), xy))}


def custom_form(name, fields, words=None, anchors=None, title=""):
    """사용자 양식 하나. fields: [{"label", "kind"?, "box"?, "printed"?}] 또는 칸 이름 목록(옛 형식). words: 서식 인쇄 글자. title: 문서에 인쇄된 제목(없으면 "")."""
    out = {}
    for f in fields:
        label = (f.get("label") if isinstance(f, dict) else str(f)).strip()
        kind = field_kind(label, f.get("kind") if isinstance(f, dict) else None)
        out[label] = {"key": label, "label": label, "kind": kind}
        box = valid_box(f.get("box")) if isinstance(f, dict) else None
        if box:
            out[label]["box"] = box
        printed = f.get("printed") if isinstance(f, dict) else None
        if isinstance(printed, list) and printed:
            out[label]["printed"] = [str(x) for x in printed if str(x).strip()]
        if kind == "flag":      # 기본 양식처럼 있음/없음을 확인할 낱말('주차 여부' → '주차')
            out[label]["flag_word"] = re.sub(r"\s|(유무|여부)$", "", label)
    return {"id": "custom", "name": name, "title": title, "words": [str(w) for w in words or [] if str(w).strip()],
            "anchors": [a for a in anchors or [] if isinstance(a, dict) and {"text", "x", "y"} <= a.keys()], "fields": out, "rules": []}


ALL_MASK = {"rrn": True, "phone": True, "account": True}
TRIAL_DOCS = 5      # 새로 등록한 양식은 처음 5건 자동 확정 안 함(SPEC-020)


def page_anchors(lines_list, sizes):
    """쪽마다 OCR 줄 → 글자와 그 가운데 위치 [{"text", "page": 1부터, "x", "y": 쪽 비율}]."""
    return [{"text": p["text"], "page": i, "x": round((p["x0"] + p["x1"]) / 2 / w, 5), "y": round((p["y0"] + p["y1"]) / 2 / h, 5)}
            for i, (lines, (w, h)) in enumerate(zip(lines_list, sizes), 1) for L in lines or [] for p in L.get("parts", [L])]


def _in_box(a, box):
    return a["page"] == box["page"] and box["x0"] <= a["x"] <= box["x1"] and box["y0"] <= a["y"] <= box["y1"]


def propose_form(doc):
    """확인을 끝낸 '양식 모름' 문서 → 새 양식 등록 제안 {"name", "fields": [{"label","kind","box"?}], "anchors"}.
    상자는 확정 값을 만든 글자 자리(line_box, 쪽 px)를 쪽 비율로 바꾼 것. 관리자가 화면에서 고친 뒤 register_form으로 저장.
    anchors(인쇄 글자 위치)에서 아는 값은 뺀다. 칸으로 뽑히지 않은 값은 남을 수 있어 화면에서 목록을 보고 뺀다(register_form의 remove)."""
    if not doc.get("new_type"):
        raise ValueError("양식 모름 문서만 새 양식으로 제안할 수 있어요")
    if any(f["status"] == "review" for f in doc["fields"]):
        raise ValueError("확인 필요 칸을 모두 끝낸 뒤 제안할 수 있어요")
    if not doc.get("page_anchors"):     # 결정 93 전에 읽은 결과
        raise ValueError("글자 위치가 없는 예전 결과예요 — 문서를 다시 읽은 뒤 등록하세요")
    sizes = doc.get("page_sizes") or []
    fields = []
    for f in doc["fields"]:
        out = {"label": f["label"], "kind": f["kind"]}
        b, pi = f.get("line_box"), (f.get("page") or 1) - 1
        if b and f.get("value") and pi < len(sizes):
            w, h = sizes[pi]
            box = valid_box({"page": pi + 1, "x0": round(b[0] / w, 4), "y0": round(b[1] / h, 4), "x1": round(b[2] / w, 4), "y1": round(b[3] / h, 4)})
            if box:
                out["box"] = box
        fields.append(out)
    # 뺄 글자: 값 자리에 있는 것, 확정 값과 처음 읽은 값, 그 낱말 조각(두 줄에 걸친 주소 등), 숫자 4자리 이상, 개인정보 규칙에 걸리는 것,
    # 읽지 않은 쪽(무엇이 값인지 모른다)
    raw = [v for f in doc["fields"] for v in (f.get("value"), f.get("read_value")) if v]
    values = {re.sub(r"\s", "", x) for v in raw for x in [v, *v.split()] if len(re.sub(r"\s", "", x)) >= 2}
    boxes = [f["box"] for f in fields if "box" in f]
    anchors = [a for a in doc["page_anchors"]
               if a["text"].strip() and a["page"] not in (doc.get("unread_pages") or []) and not any(_in_box(a, b) for b in boxes)
               and not re.search(r"\d{4}", re.sub(r"[\s-]", "", a["text"])) and not find_spans(a["text"], ALL_MASK)
               and not any(v in re.sub(r"\s", "", a["text"]) for v in values)]
    return {"name": doc.get("doc_name") or "", "fields": fields, "anchors": anchors}


def _kept(fields, anchors, remove=()):
    """양식 파일에 남길 인쇄 글자. 상자가 있는 쪽 글자만: 안내 쪽은 제출 문서에 없을 때가 많아, 판별에 쓰면 제 양식을 못 찾는다."""
    if not all(isinstance(a, dict) and isinstance(a.get("text"), str) and type(a.get("page")) is int
               and all(type(a.get(k)) in (int, float) and 0 <= a[k] <= 1 for k in "xy") for a in anchors):
        raise ValueError("인쇄 글자 위치가 잘못됐어요 — 등록을 처음부터 다시 하세요")
    gone = {"", *(t.strip() for t in remove)}
    used = {b["page"] for b in (valid_box(f.get("box")) for f in fields) if b}
    return [{k: a[k] for k in ("text", "page", "x", "y")} for a in anchors
            if a["text"].strip() not in gone and (not used or a["page"] in used)]


def form_texts(fields, anchors, remove=(), name=""):
    """양식 파일에 저장될 글자 {"texts": 판별·자리 맞추기 글자, "printed": {칸 이름: 상자 안 글자(읽은 값에서 뺀다)},
    "title": 양식 이름(name)으로 찾은 인쇄된 제목. 못 찾으면 ""(결정 143)}.
    값이 섞여 있으면 화면에서 골라 빼야 한다. register_form이 이 결과를 그대로 저장한다."""
    kept = _kept(fields, anchors, remove)
    boxes = {f["label"].strip(): valid_box(f.get("box")) for f in fields}
    found = {k: [a["text"] for a in kept if _in_box(a, b)] for k, b in boxes.items() if b}
    return {"texts": list(dict.fromkeys(a["text"] for a in kept)), "printed": {k: v for k, v in found.items() if v},
            "title": name.strip() and rp.form_title(name, {"anchors": kept}) or ""}


def _made_of(title, pieces):
    """제목 글자가 서식의 인쇄 글자 조각들을 이은 것인가. 가운데 선택칸이 끼어 떨어져 읽힌 제목도 있어 순서는 보지 않는다."""
    ends = {0}
    for i in range(len(title)):
        if i in ends:
            ends |= {i + len(p) for p in pieces if p and title.startswith(p, i)}
    return len(title) in ends


def register_form(name, fields, anchors, remove=(), title=""):
    """새 양식 등록(빈 서식·등록 제안 공통, 결정 93). fields: [{"label", "kind", "box"?}], anchors: page_anchors 모양,
    remove: 저장하지 않을 글자들, title: 문서에 인쇄된 제목(비우면 자동으로 찾은 것만 쓴다). 늘 시험 기간으로 시작한다."""
    blank = next((i for i, f in enumerate(fields, 1) if not f["label"].strip()), None)
    if blank:
        raise ValueError(f"{blank}번째 칸의 이름을 적으세요")
    kept, texts = _kept(fields, anchors, remove), form_texts(fields, anchors, remove)
    if not kept:
        raise ValueError("서식에서 인쇄 글자를 찾지 못했어요 — 글자가 또렷한 파일로 다시 하세요")
    title = title.strip()
    if title and not (rp.letters(title) and _made_of(rp.letters(title), {rp.letters(a["text"]) for a in kept})):
        raise ValueError("적은 제목이 서식의 인쇄 글자에 없어요 — 문서에 인쇄된 제목을 그대로 적으세요")
    fields = [{**f, "label": f["label"].strip()} for f in fields]
    boxes = {f["label"]: f["box"] for f in fields if f.get("box") is not None}
    for page in sorted({b["page"] for b in map(valid_box, boxes.values()) if b}):
        if usable_anchors(kept, page) < ALIGN_MIN:
            raise ValueError(f"{page}쪽에 자리를 맞출 인쇄 글자가 모자라요({ALIGN_MIN}개 이상 필요) — 빈 서식으로 등록하거나 뺀 글자를 줄이세요")
    return save_custom_type(name, [f["label"] for f in fields], {f["label"]: f.get("kind") for f in fields}, boxes=boxes,
                            words=texts["texts"], printed=texts["printed"], anchors=kept, trial=True, title=title)


def question(spec):
    """칸 하나를 묻는 질문. 양식에 질문이 있으면 그대로(+위치 힌트), 없으면 칸 이름과 종류로 만든다."""
    if spec.get("q"):
        return PRE + spec["q"] + " " + spec.get("hint", "")
    return PRE + f"문서에 적힌 '{spec['label']}'의 값을 적으세요." + SAME_MEANING + KIND_ASK.get(spec["kind"], "")


def joint_item(spec):
    """여러 칸을 한 번에 묻는 질문의 한 줄 설명."""
    if spec.get("q"):
        return f'{spec["q"]} {spec.get("hint", "")}'.rstrip()
    return f"문서에 적힌 '{spec['label']}'의 값" + KIND_ASK.get(spec["kind"], "")


# 맨 아래에서 불러온다: storage도 이 파일을 쓴다
from DB.storage import save_custom_type  # noqa: E402
from Fuc.read_pipeline import read_pipeline as rp  # noqa: E402
