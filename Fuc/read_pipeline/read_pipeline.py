"""문서 읽기 진입점: 문서 입력·종류 판별·분석·자동 확정/확인 필요  (bridgedocs.py에서 나눔)"""
import json
import re
import tempfile
from pathlib import Path


import pymupdf  # noqa: E402
from PIL import Image  # noqa: E402


# ============================================================================
# 엔진 진입점: 정답 없이 파일 → 값 + 자동 확정/확인 필요 (서버가 부른다. 명령줄 실행 main_run은 2026-12-02에 지웠다)
# ============================================================================
# 흐름: 쪽 이미지·글자 → 등록 양식 판별(칸 이름, 안 되면 AI) → 칸마다 A경로(칸 상자를 PaddleOCR로) 또는 B경로(Qwen)
#       → 두 번째 판독 + 페이지 글자 대조(verify.decide) → JSON

# 문서 양식은 코드에 두지 않는다: 관리자가 등록한 사용자 양식(storage.custom_forms)만 쓴다. 기본 양식 6종은 2026-12-02에 지웠다
from DB.forms import custom_form, joint_item, question  # noqa: E402


def load_pages(paths):
    """PDF·이미지 경로들 → 쪽 이미지 목록(150dpi)."""
    pages = []
    for p in map(Path, paths):
        if p.suffix.lower() == ".pdf":
            pages += [render(pg)[0] for pg in pymupdf.open(p)]
        else:
            pages.append(Image.open(p).convert("RGB"))
    return pages


def docx_body(lines):
    """docx 줄 → 질문에 붙일 본문. 긴 문서는 GPU 메모리가 넘치지 않게 값이 있을 만한 줄만 200자씩 남긴다."""
    if sum(len(L["text"]) for L in lines) > DOCX_MAX_CHARS:
        lines = [dict(L, text=L["text"][:200]) for L in lines if DOCX_KEEP.search(L["text"])]
    return "아래는 워드(docx) 문서에서 꺼낸 글자입니다(한 줄에 한 번호, 표는 한 행씩).\n" + "\n".join(f"{i + 1}. {L['text']}" for i, L in enumerate(lines))


def text_question(q):
    """이미지용 질문 → 글자만 주는 질문."""
    return q.replace("문서 이미지에 인쇄·기재된", "문서에 기재된").replace("이미지", "문서")


def read_pages(paths, ocr, deskew=False):
    """문서 → (쪽 이미지 목록, 쪽별 글자 줄, 쪽별 읽은 길). 읽은 길: 'pdf_text'(PDF 안 글자) | 'ocr' | 'docx'.
    PDF는 쪽마다 안의 글자를 믿을 수 있는지 진단해 믿을 수 있으면 그 글자, 아니면 그 쪽만 OCR. 좌표는 모두 150dpi 쪽 이미지 기준."""
    if len(paths) == 1 and Path(paths[0]).suffix.lower() == ".docx":
        return [], [docx_lines(paths[0])], ["docx"]
    layer = {}
    for p in paths:
        if Path(p).suffix.lower() == ".pdf":
            layer[str(p)] = extract_text_layer(p)
    pages, lines_list, routes = [], [], []
    for p in paths:
        if str(p) in layer:
            info = layer[str(p)]
            if info and info[0].get("error"):
                raise ValueError(f"{Path(p).name}: PDF를 열 수 없음({info[0]['error']})")
            for pg, li in zip(pymupdf.open(p), info):
                img = render(pg)[0]
                if li["usable"] and li["items"]:
                    pages.append(img); lines_list.append(lines_xy(li["items"])); routes.append("pdf_text")
                else:
                    pages.append(preprocess(img)[0] if deskew else img); lines_list.append(None); routes.append("ocr")
        else:
            img = Image.open(p).convert("RGB")
            pages.append(preprocess(img)[0] if deskew else img); lines_list.append(None); routes.append("ocr")
    for i, pg in enumerate(pages):
        if lines_list[i] is None:
            tmp = Path(tempfile.gettempdir()) / "_bd_page.png"
            pg.save(tmp)
            lines_list[i] = lines_xy(ocr_items(ocr, tmp))
    return pages, lines_list, routes


JOINT_PRE = ("이것은 문서 이미지에 인쇄·기재된 글자를 그대로 옮겨 적는 작업입니다. 아래 항목마다 값을 찾아 "
             "JSON 객체 하나로만 답하세요(설명·문장 없이). 키는 그대로 쓰고, 값은 문자열로 쓰세요. "
             "문서에 없거나 읽을 수 없으면 값을 '없음'으로 쓰세요.\n")


def joint_question(fm, keys):
    """칸 여러 개를 한 번에 묻는 질문(칸마다 같은 설명·위치 힌트)."""
    items = "\n".join(f'- "{k}": {joint_item(fm["fields"][k])}' for k in keys)
    return JOINT_PRE + items


def parse_joint(ans, keys):
    """한 번에 묻기 답 → {칸: 값 문자열}. 답에 없는 칸은 빠진다(JSON이 깨지면 {})."""
    m = re.search(r"\{.*\}", ans or "", re.S)
    if not m:
        return {}
    try:
        data = json.loads(m[0])
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else str(v)
            for k, v in data.items() if k in keys and v is not None}


def joint_answers(model, proc, fm, keys_by_page, pages, lines_list, is_docx, check):
    """문서를 두 번만 읽는다(쪽마다): 1차 = 사진 + OCR 줄, 2차 = 사진만. 1차 JSON에 빠진 칸만 칸마다 따로 묻는다.
    -> {칸: {"ans", "ans2"(없으면 None), "strict2": True}}"""
    out = {}
    for pi, keys in keys_by_page.items():
        q = joint_question(fm, keys)
        budget = 40 * len(keys) + 40
        check()
        if is_docx:
            first = parse_joint(ask_text(model, proc, docx_body(lines_list[0]) + "\n\n" + text_question(q), max_new=budget), keys)
            second = {}
        else:
            first = parse_joint(ask(model, proc, pages[pi], with_ocr(q, lines_list[pi]), max_new=budget)[0], keys)
            check()
            second = parse_joint(ask(model, proc, pages[pi], q, max_new=budget)[0], keys)
        for k in keys:
            if k not in first:     # JSON이 깨졌거나 칸이 빠짐: 그 칸만 예전처럼 따로 묻는다
                check()
                one = question(fm["fields"][k])
                first[k] = (ask_text(model, proc, docx_body(lines_list[0]) + "\n\n" + text_question(one)) if is_docx
                            else ask(model, proc, pages[pi], with_ocr(one, lines_list[pi]), max_new=64)[0])
            out[k] = {"ans": first[k], "ans2": second.get(k), "strict2": True, "norm_c": False}
    return out


# ───────── 문서 종류: 등록 양식이면 Qwen 없이 칸 이름으로 판별, 못 하면 AI에게 묻는다 ─────────
TYPE_PRE = "이 문서가 어떤 문서인지 판단하세요."
NEW_TYPE_Q = ("이 문서에서 꼭 필요한 항목(사람 이름·날짜·금액·주소·번호 등)을 골라, 항목 이름을 키로 문서에 적힌 값을 그대로 "
              "JSON 객체 하나로만 답하세요(설명·문장 없이). 항목은 15개 이하로 고르세요.")
FORM_MATCH = 0.5      # 양식의 칸 이름이 이만큼 이상 쪽 글자에 있으면 그 양식


def match_form(lines_list, forms):
    """Qwen 없이 등록 양식 판별: 칸 이름이 쪽 글자에 절반 이상 있는 양식 중 가장 많이 맞는 것. 없으면 None."""
    text = squash(" ".join(L["text"] for lines in lines_list for L in lines))
    score = {n: sum(squash(lab) in text for lab in fm["fields"]) / len(fm["fields"]) for n, fm in forms.items() if fm["fields"]}
    best = max(score, key=score.get, default=None)
    return best if best and score[best] >= FORM_MATCH else None


def type_question(names):
    listed = (" 아래 목록 중 하나면 그 이름을 그대로 적고, 목록에 없으면 문서 제목(문서 이름)을 적으세요. "
              if names else " 문서 제목(문서 이름)을 적으세요. ")
    return TYPE_PRE + listed + "설명 없이 이름만 한 줄로 답하세요." + ("\n목록: " + ", ".join(names) if names else "")


def resolve_ai_type(ans, names=()):
    """AI 답 → (등록 양식 이름, None) 또는 (None, 새 종류 이름). 알아듣지 못하면 (None, None)."""
    a = (ans or "").strip().splitlines()[0].strip(" '\"「」[]*.") if (ans or "").strip() else ""
    if not a or len(a) > 30 or garbled(a) or "{" in a:
        return None, None
    hit = next((n for n in names if squash(n) and squash(n) in squash(a)), None)     # 띄어쓰기만 달라도 같은 양식
    return (hit, None) if hit else (None, a)


def ask_doc_type(model, proc, pages, lines_list, is_docx, names):
    q = type_question(names)
    if is_docx:
        return ask_text(model, proc, docx_body(lines_list[0]) + "\n\n" + q, max_new=32)
    return ask(model, proc, pages[0], with_ocr(q, lines_list[0]), max_new=32)[0]


def parse_json_obj(ans):
    """답 안의 JSON 객체 → {이름: 값 문자열}(키를 미리 모를 때)."""
    m = re.search(r"\{.*\}", ans or "", re.S)
    try:
        data = json.loads(m[0]) if m else {}
    except ValueError:
        return {}
    return {str(k).strip(): v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else str(v)
            for k, v in data.items() if str(k).strip() and v is not None} if isinstance(data, dict) else {}


def label_items(got):
    """AI가 고른 칸 중 이름이 글자 없이 숫자·기호뿐인 것(DOCX 줄 번호 '1'·'7.')은 칸이 아니다."""
    return {k: v for k, v in got.items() if re.search(r"[가-힣A-Za-z]", k)}


def custom_fields(model, proc, name, pages, lines_list, is_docx, check):
    """처음 보는 문서 종류(모든 쪽): AI가 쪽마다 칸을 골라 읽는다(합쳐 15개까지).
    -> (양식(칸 종류는 이름으로 짐작), {칸: 첫 값}, {칸: 쪽 번호(0부터)})"""
    first, page_of = {}, {}
    for i in range(len(lines_list)):
        check()
        if len(first) >= 15:
            break
        if is_docx:
            got = parse_json_obj(ask_text(model, proc, docx_body(lines_list[i]) + "\n\n" + NEW_TYPE_Q, max_new=600))
        else:
            got = parse_json_obj(ask(model, proc, pages[i], with_ocr(NEW_TYPE_Q, lines_list[i]), max_new=600)[0])
        for k, v in label_items(got).items():
            if k not in first and len(first) < 15:
                first[k], page_of[k] = v, i
    return custom_form(name, list(first)), first, page_of


class Cancelled(Exception):
    """사용자가 취소함: 읽던 문서는 버린다."""


def process_document(paths, model, proc, ocr, deskew=False, stop=None):
    """정답 없이 문서 하나를 처리한다. -> dict(source, files, route, doc_type, doc_name, new_type, pages, fields[...], summary) 또는 error.
    fields 각 항목: key, label, kind, value, status('auto'|'review'), reason, candidates, page, line_box,
    path('A' = 칸 상자를 PaddleOCR로 | 'B' = Qwen), checks{second, page}.
    stop: 부를 때마다 True면 Cancelled를 던진다(모델에 묻기 전마다 확인)."""
    def check():
        if stop and stop():
            raise Cancelled()
    pages, lines_list, routes = read_pages(paths, ocr, deskew)
    check()
    is_docx = routes == ["docx"]
    base = {"source": [Path(p).name for p in paths], "files": [str(Path(p).resolve()) for p in paths], "deskew": deskew,
            "route": routes, "pages": len(lines_list), "doc_type": "custom"}
    forms = custom_forms()
    name, new_name = match_form(lines_list, forms), None
    if name is None:
        name, new_name = resolve_ai_type(ask_doc_type(model, proc, pages, lines_list, is_docx, list(forms)), list(forms))
        check()
    if name is None and new_name is None:
        return {**base, "doc_type": None, "fields": [], "summary": {"auto": 0, "review": 0},
                "error": "문서 종류를 알 수 없음(등록 양식과 맞지 않고 AI도 판단하지 못함)"}
    if name:
        out = read_fields(forms[name], model, proc, ocr, pages, lines_list, is_docx, check)
    else:
        fm, first, page_of = custom_fields(model, proc, new_name, pages, lines_list, is_docx, check)
        out = read_new_fields(fm, first, page_of, model, proc, pages, lines_list, is_docx, check)
    n_rev = sum(o["status"] == "review" for o in out)
    return {**base, "doc_name": name or new_name, "new_type": not name, "fields": out,
            "summary": {"auto": len(out) - n_rev, "review": n_rev}}


def b_second(model, proc, img, lines, spec, first, ans2):
    """B경로 두 번째 판독: 이름·번호·날짜·기관명 칸은 값이 있는 줄을 잘라 확대해 다시, 나머지는 OCR 없이 쪽 전체로 다시 읽은 값(ans2)."""
    if zoom_second(spec):
        v = clean(spec["kind"], first or "", spec)
        occ = [i for i, _ in occurrences(spec["kind"], v, lines) if i >= 0] if v not in ("", "없음") else []
        if occ:
            return zoom_raw(model, proc, img, lines[occ[0]])
    return ans2


def _row(key, sp, r, page, box, path, lines, is_docx):
    if box is None and r["value"] and not is_docx:      # B경로: 값이 적힌 줄을 확인 화면에 표시
        occ = [i for i, _ in occurrences(sp["kind"], r["value"], lines) if i >= 0]
        box = [round(lines[occ[0]][k]) for k in ("x0", "y0", "x1", "y1")] if occ else None
    return {"key": key, "label": sp["label"], "kind": sp["kind"], "page": page + 1, "line_box": box, "path": path, **r}


def _b_decide(sp, first, ans2, page, model, proc, pages, lines_list, is_docx, note=""):
    if is_docx:
        second, failed = None, False
    else:
        try:
            second, failed = b_second(model, proc, pages[page], lines_list[page], sp, first, ans2), False
        except Exception:   # 두 번째 판독 실패: 그 칸만 사용자 확인
            second, failed = None, True
    r = decide(sp, first, second, lines_list[page], path="B", is_docx=is_docx, second_failed=failed)
    return {**r, "reason": note + r["reason"]}


def read_fields(fm, model, proc, ocr, pages, lines_list, is_docx, check):
    """등록 양식 읽기. 칸 상자가 있는 칸 = A경로(상자 자리를 PaddleOCR로, 두 번째 판독은 같은 상자를 확대해 PaddleOCR로),
    없는 칸 = B경로(Qwen이 OCR 줄을 근거로). DOCX는 쪽 이미지가 없어 모든 칸을 글자로 묻는다(상자 있는 칸은 A로 표시)."""
    specs = fm["fields"]
    note = {k: "칸 상자 쪽이 문서에 없음 — " for k, sp in specs.items()
            if sp.get("box") and not is_docx and sp["box"]["page"] > len(pages)}
    path = {k: "A" if sp.get("box") and k not in note else "B" for k, sp in specs.items()}
    asked = [k for k in specs if is_docx or path[k] == "B"]
    got = joint_answers(model, proc, fm, {0: asked}, pages, lines_list, is_docx, check) if asked else {}
    out = []
    for key, sp in specs.items():
        check()
        if key not in asked:
            pi = sp["box"]["page"] - 1
            first, second, failed = "", None, False
            try:        # OCR 오류는 그 칸만 사용자 확인(문서 전체를 멈추지 않음)
                first = read_box(ocr, pages[pi], sp["box"])
                second = read_box(ocr, pages[pi], sp["box"], scale=SECOND_SCALE)
            except Exception:
                failed = True
            r = decide(sp, first, second, lines_list[pi], path="A", is_docx=False, second_failed=failed)
            out.append(_row(key, sp, r, pi, list(box_pixels(sp["box"], pages[pi].size)), "A", lines_list[pi], False))
        elif path[key] == "A":      # DOCX의 상자 있는 칸: 문서 글자 대조만으로 판정(FEAT-022 예외)
            r = decide(sp, got.get(key, {}).get("ans", ""), None, lines_list[0], path="A", is_docx=True)
            out.append(_row(key, sp, r, 0, None, "A", lines_list[0], True))
        else:
            g = got.get(key, {})
            r = _b_decide(sp, g.get("ans", ""), g.get("ans2"), 0, model, proc, pages, lines_list, is_docx, note.get(key, ""))
            out.append(_row(key, sp, r, 0, None, "B", lines_list[0], is_docx))
    return out


def read_new_fields(fm, first, page_of, model, proc, pages, lines_list, is_docx, check):
    """처음 보는 종류의 칸: 쪽마다 OCR 없이 한 번 더 묻고(두 번째 판독) B경로로 판정."""
    second = {}
    if not is_docx:
        for pi in sorted(set(page_of.values())):
            keys = [k for k in first if page_of[k] == pi]
            check()
            second.update(parse_joint(ask(model, proc, pages[pi], joint_question(fm, keys), max_new=40 * len(keys) + 40)[0], keys))
    return [_row(k, fm["fields"][k], _b_decide(fm["fields"][k], v, second.get(k), page_of[k], model, proc, pages, lines_list, is_docx),
                 page_of[k], None, "B", lines_list[page_of[k]], is_docx) for k, v in first.items()]


def group_documents(files):
    """명령줄 파일 → 문서 목록. 파일 하나가 문서 하나이고, 'X_p1.png', 'X_p2.png'처럼 쪽 번호가 붙은 이미지는 한 문서로 묶는다."""
    docs = {}
    for f in map(Path, files):
        m = re.fullmatch(r"(.+)_p(\d+)", f.stem)
        key = (str(f.parent / m[1]), "img") if m and f.suffix.lower() in (".png", ".jpg", ".jpeg") else (str(f), "one")
        docs.setdefault(key, []).append((int(m[2]) if key[1] == "img" else 0, f))
    return [[f for _, f in sorted(v)] for v in docs.values()]


ROUTE_LABEL = {"pdf_text": "PDF 안 글자", "ocr": "OCR", "docx": "docx 글자"}
SUPPORTED = (".pdf", ".png", ".jpg", ".jpeg", ".docx")


STATUS_LABEL = {"auto": "자동 확정", "confirmed": "사용자 확인", "edited": "사용자 수정", "review": "확인 필요"}
EXPORT_COLUMNS = ["파일", "문서 종류", "항목", "값", "상태", "처음 읽은 값", "확인 사유", "쪽"]


# 함수 안에서만 쓰는 다른 기능의 이름: 맨 아래에서 불러온다(서로 부르는 기능끼리 순환해도 됨)
from DB.storage import custom_forms  # noqa: E402,F401
from Fuc.docx_read.docx_read import DOCX_KEEP, DOCX_MAX_CHARS, ask_text, docx_lines  # noqa: E402,F401
from Fuc.hallucination_check.hallucination_check import occurrences, squash, zoom_raw  # noqa: E402,F401
from Fuc.path_a_ocr.path_a_ocr import lines_xy, make_ocr, ocr_items  # noqa: E402,F401
from Fuc.path_b_vlm.path_b_vlm import ask, garbled, load, with_ocr  # noqa: E402,F401
from Fuc.pdf_text.pdf_text import extract_text_layer  # noqa: E402,F401
from Fuc.read_pipeline.preprocess import preprocess, render  # noqa: E402,F401
from Fuc.scoring.scoring import clean  # noqa: E402,F401
from Fuc.hallucination_check.verify import decide, zoom_second  # noqa: E402,F401
from Fuc.path_a_ocr.box_read import SECOND_SCALE, box_pixels, read_box  # noqa: E402,F401
