"""문서 읽기 진입점: 문서 입력·종류 판별·분석·자동 확정/확인 필요  (bridgedocs.py에서 나눔)"""
import difflib
import json
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path


import pymupdf  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402


# ============================================================================
# 엔진 진입점: 정답 없이 파일 → 값 + 자동 확정/확인 필요 (서버가 부른다. 명령줄 실행 main_run은 2026-12-02에 지웠다)
# ============================================================================
# 흐름: 쪽 이미지·글자 → 등록 양식 판별(칸 이름, 안 되면 AI) → 칸마다 A경로(칸 상자를 PaddleOCR로) 또는 B경로(Qwen)
#       → 두 번째 판독 + 페이지 글자 대조(verify.decide) → JSON

# 문서 양식은 코드에 두지 않는다: 관리자가 등록한 사용자 양식(storage.custom_forms)만 쓴다. 기본 양식 6종은 2026-12-02에 지웠다
from DB.forms import custom_form, joint_item, page_anchors, question  # noqa: E402


MAX_SIDE = 1754      # 이미지 파일의 긴 변이 이보다 크면 줄인다(A4 150dpi와 같은 크기, PDF와 같은 해상도로 읽는다. 결정 70)


@contextmanager
def opening():
    """파일을 여는 동안의 오류를 직원이 읽을 이유로 바꾼다(원래 문구는 영어이고 서버 폴더 경로가 들어 있다)."""
    try:
        yield
    except Image.DecompressionBombError as err:
        raise ValueError("그림이 너무 커요 — 크기를 줄여 다시 넣어 주세요") from err
    except (RuntimeError, OSError, SyntaxError) as err:       # SyntaxError: PIL이 깨진 PNG에 낸다
        if out_of_memory(err):
            raise
        raise ValueError("파일을 열 수 없어요 — 비었거나 깨진 파일이 아닌지 확인하세요") from err


def open_pdf(path):
    """내용을 읽어서 연다: 파일을 잡고 있지 않게(깨진 PDF도 지울 수 있게)."""
    doc = pymupdf.open(stream=Path(path).read_bytes(), filetype="pdf")
    if doc.needs_pass:
        raise ValueError("비밀번호가 걸린 PDF예요 — 비밀번호를 없앤 뒤 다시 넣어 주세요")
    return doc


def open_image(path):
    """이미지 파일 → 바로 세운(휴대폰 사진) RGB. 큰 이미지는 GPU 메모리가 넘치므로 긴 변을 MAX_SIDE로 줄인다.
    읽기·확인 화면·가린 사본이 모두 이 함수를 써야 상자 자리가 맞는다."""
    with opening(), Image.open(path) as im:
        img = ImageOps.exif_transpose(im).convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    return img


def out_of_memory(err):
    """GPU(torch·paddle)나 PC의 메모리 부족 오류인지. 이런 오류는 칸이 아니라 문서를 실패로 한다."""
    text = str(err).lower()
    return isinstance(err, MemoryError) or any(t in text for t in ("out of memory", "bad alloc", "bad_alloc", "not enough memory"))


def load_pages(paths):
    """PDF·이미지 경로들 → 쪽 이미지 목록(PDF는 150dpi)."""
    pages = []
    for p in map(Path, paths):
        if p.suffix.lower() == ".pdf":
            with opening():
                pages += [render(pg)[0] for pg in open_pdf(p)]
        else:
            pages.append(open_image(p))
    return pages


def read_pages(paths, ocr, deskew=False):
    """문서 → (쪽 이미지 목록, 쪽별 글자 줄, 쪽별 읽은 길). 읽은 길: 'pdf_text'(PDF 안 글자) | 'ocr'.
    PDF는 쪽마다 안의 글자를 믿을 수 있는지 진단해 믿을 수 있으면 그 글자, 아니면 그 쪽만 OCR. 좌표는 모두 150dpi 쪽 이미지 기준."""
    for p in paths:
        if Path(p).suffix.lower() == ".docx":      # DOCX는 읽지 않는다(2026-12-21 결정 53)
            raise ValueError(DOCX_REJECT)
    layer = {}
    for p in paths:
        if Path(p).suffix.lower() == ".pdf":
            with opening():
                open_pdf(p).close()
                layer[str(p)] = extract_text_layer(p)
    pages, lines_list, routes = [], [], []
    for p in paths:
        if str(p) in layer:
            info = layer[str(p)]
            for pg, li in zip(pymupdf.open(p), info):
                img = render(pg)[0]
                if li["usable"] and li["items"]:
                    pages.append(img); lines_list.append(lines_xy(li["items"])); routes.append("pdf_text")
                else:
                    pages.append(preprocess(img)[0] if deskew else img); lines_list.append(None); routes.append("ocr")
        else:
            img = open_image(p)
            pages.append(preprocess(img)[0] if deskew else img); lines_list.append(None); routes.append("ocr")
    for i, pg in enumerate(pages):
        if lines_list[i] is None:
            lines_list[i] = ocr_lines(ocr, pg)
    return pages, lines_list, routes


def ocr_lines(ocr, img):
    """쪽 이미지 → 글자 줄. OCR에 넘긴 임시 그림은 바로 지운다."""
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "page.png"
        img.save(tmp)
        return lines_xy(ocr_items(ocr, tmp))


def read_blank(paths, ocr):
    """빈 서식 파일 → (쪽 이미지 목록, 인쇄 글자 위치). PDF도 그림으로 읽는다: 나중에 올 스캔과 글자가 같은 모양으로 나뉘게."""
    pages = load_pages(paths)
    return pages, page_anchors([ocr_lines(ocr, pg) for pg in pages], [pg.size for pg in pages])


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


def joint_answers(model, proc, fm, keys_by_page, pages, lines_list, check):
    """문서를 두 번만 읽는다(쪽마다): 1차 = 사진 + OCR 줄, 2차 = 사진만. 1차 JSON에 빠진 칸만 칸마다 따로 묻는다.
    -> {칸: {"ans", "ans2"(없으면 None), "strict2": True}}"""
    out = {}
    for pi, keys in keys_by_page.items():
        q = joint_question(fm, keys)
        budget = 40 * len(keys) + 40
        check()
        first = parse_joint(ask(model, proc, pages[pi], with_ocr(q, lines_list[pi]), max_new=budget)[0], keys)
        check()
        second = parse_joint(ask(model, proc, pages[pi], q, max_new=budget)[0], keys)
        for k in keys:
            if k not in first:     # JSON이 깨졌거나 칸이 빠짐: 그 칸만 예전처럼 따로 묻는다
                check()
                one = question(fm["fields"][k])
                first[k] = ask(model, proc, pages[pi], with_ocr(one, lines_list[pi]), max_new=64)[0]
            out[k] = {"ans": first[k], "ans2": second.get(k), "strict2": True, "norm_c": False}
    return out


# ───────── 문서 종류: 등록 양식의 고유 인쇄 글자로 판별(Qwen 없이). 확실하지 않으면 '양식 모름' → B경로 ─────────
TYPE_PRE = "이 문서가 어떤 문서인지 판단하세요."
NEW_TYPE_Q = ("이 문서에서 꼭 필요한 항목(사람 이름·날짜·금액·주소·번호 등)을 골라, 항목 이름을 키로 문서에 적힌 값을 그대로 "
              "JSON 객체 하나로만 답하세요(설명·문장 없이). 항목은 15개 이하로 고르세요.")
FORM_MIN = 0.5       # 1등 양식의 고유 글자가 이만큼 이상 쪽에 있어야 그 양식
FORM_GAP = 0.2       # 1등과 2등의 점수 차이가 이보다 작으면 '양식 모름'(2026-12-02 사용자 결정)


def _form_tokens(fm):
    """양식의 글자 낱말(2자 이상). 서식 인쇄 글자(words)가 없으면(옛 등록) 칸 이름으로."""
    src = fm.get("words") or list(fm["fields"])
    return {w for t in src for w in map(squash, str(t).split()) if len(w) >= 2}


def form_scores(lines_list, forms):
    """양식마다 '다른 등록 양식에는 없는 낱말'이 쪽 글자에 있는 비율 → [(이름, 점수)] 높은 순.
    성명·주소처럼 여러 서식에 다 있는 글자는 판별에 쓰지 않는다(2026-12-02 220장 측정: 칸 이름 판별은 157장을 틀림)."""
    text = squash(" ".join(L["text"] for lines in lines_list for L in lines))
    toks = {n: _form_tokens(fm) for n, fm in forms.items()}
    out = []
    for n, t in toks.items():
        own = t - set().union(*(v for k, v in toks.items() if k != n))
        own = own or t
        out.append((n, sum(w in text for w in own) / len(own) if own else 0.0))
    return sorted(out, key=lambda x: -x[1])


def match_form(lines_list, forms):
    """→ (양식 이름 또는 None, 점수 목록). 1등이 FORM_MIN 미만이거나 2등과 FORM_GAP 미만 차이면 None(양식 모름)."""
    ranked = form_scores(lines_list, forms)
    if not ranked or ranked[0][1] < FORM_MIN or (len(ranked) > 1 and ranked[0][1] - ranked[1][1] < FORM_GAP):
        return None, ranked
    title = form_title(ranked[0][0], forms[ranked[0][0]])
    if title and not has_title(title, lines_list):
        return None, ranked
    return ranked[0][0], ranked


TITLE_LIKE = 0.5        # 인쇄 글자가 양식 이름과 이만큼 닮아야 제목으로 본다
TITLE_GENERIC = {"신청서", "신고서", "청구서", "확인서", "증명서", "동의서", "위임장", "통지서"}      # 어느 서식에나 있는 말


def letters(s):
    """제목 비교용: 글자·숫자만(괄호·가운뎃점·띄어쓰기는 OCR마다 다르다)."""
    return re.sub(r"[^0-9A-Za-z가-힣]", "", str(s))


def form_title(name, fm):
    """양식의 제목(글자만) 또는 None. 양식 정보에 저장한 제목(결정 143)이 있으면 그것, 없으면 1쪽 위쪽 인쇄 글자(둘로 나뉜 제목은 이어서) 중 '서·장·증'으로 끝나거나 양식 이름이 든 것에서
    이름과 가장 닮은 것. 없으면 None — 제목을 모르는 양식은 낱말 점수만으로 판별한다."""
    if fm.get("title"):
        return letters(fm["title"])
    name = letters(name)
    top = [a["text"] for a in fm.get("anchors") or [] if a.get("page", 1) == 1 and a.get("y", 0) < 0.35] or list(fm.get("words") or [])
    top = [letters(t) for t in top]
    cands = [c for c in top + [a + b for a, b in zip(top, top[1:])]
             if 3 <= len(c) <= 40 and c not in TITLE_GENERIC and (name in c or c.endswith(("서", "장", "증")))]
    like = lambda c: (name in c, difflib.SequenceMatcher(None, name, c, autojunk=False).ratio())
    best = max(cands, key=like, default=None)
    return best if best and max(like(best)) >= TITLE_LIKE else None


def has_title(title, lines_list):
    """쪽 글자 어딘가에 제목이 있는가. 글자 한두 개를 잘못 읽은 것은 같은 제목으로 본다(짧은 제목은 한 개)."""
    text = letters(" ".join(L["text"] for lines in lines_list for L in lines))
    row = [0] * (len(text) + 1)       # 편집 거리(제목 전체 ↔ 글의 아무 조각)
    for i, t in enumerate(title, 1):
        prev, row = row, [i]
        for j, c in enumerate(text, 1):
            row.append(min(prev[j - 1] + (t != c), prev[j] + 1, row[j - 1] + 1))
    return min(row) <= (1 if len(title) <= 6 else 2)


def _runs(texts, n=3):
    """잇닿은 글 n개까지를 붙인 것 모두(둘로 나뉘어 읽힌 제목도 찾게)."""
    return {"".join(texts[i:j]) for i in range(len(texts)) for j in range(i + 1, min(i + n, len(texts)) + 1)}


def title_state(name, fm, lines_list):
    """자동 확정해도 되는 제목인지(결정 135): "same" 한 글자도 다르지 않음 | "different" | "unknown" 양식의 제목을 모름.
    제목 앞뒤에 이어 읽힌 글자는 그 서식에 인쇄된 글자일 때만 허용한다('전속'처럼 다른 말이 붙으면 다른 양식)."""
    title = form_title(name, fm)
    if not title:
        return "unknown"
    printed = {""} | _runs([letters(w) for w in [a["text"] for a in fm.get("anchors") or []] or fm.get("words") or []])
    same = any(s[:m.start()] in printed and s[m.end():] in printed for lines in lines_list
               for s in _runs([letters(L["text"]) for L in lines]) for m in re.finditer(title, s))
    return "same" if same else "different"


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


def ask_doc_type(model, proc, pages, lines_list, names):
    q = type_question(names)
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
    """AI가 고른 칸 중 이름이 글자 없이 숫자·기호뿐인 것('1'·'7.' 같은 줄 번호)은 칸이 아니다."""
    return {k: v for k, v in got.items() if re.search(r"[가-힣A-Za-z]", k)}


NEW_FIELDS_MAX = 15      # 양식 모름 문서에서 찾는 칸 수. 다 차면 뒤쪽은 읽지 않는다


def unread_pages(fm, out, n):
    """n쪽 문서에서 읽지 않은 뒤쪽 번호들(화면 알림용, 결정 91). 등록 양식은 칸이나 인쇄 글자가 있는 마지막 쪽까지(AI 칸은 1쪽),
    양식 모름(fm=None)은 칸을 다 채운 쪽까지 읽는다."""
    if fm:
        last = max([1] + [sp["box"]["page"] for sp in fm["fields"].values() if sp.get("box")] + [a.get("page", 1) for a in fm["anchors"]])
    else:
        last = max(o["page"] for o in out) if len(out) >= NEW_FIELDS_MAX else n
    return list(range(last + 1, n + 1))


def custom_fields(model, proc, name, pages, lines_list, check):
    """처음 보는 문서 종류(모든 쪽): AI가 쪽마다 칸을 골라 읽는다(합쳐 15개까지).
    -> (양식(칸 종류는 이름으로 짐작), {칸: 첫 값}, {칸: 쪽 번호(0부터)})"""
    first, page_of = {}, {}
    for i in range(len(lines_list)):
        check()
        if len(first) >= NEW_FIELDS_MAX:
            break
        got = parse_json_obj(ask(model, proc, pages[i], with_ocr(NEW_TYPE_Q, lines_list[i]), max_new=600)[0])
        for k, v in label_items(got).items():
            if k not in first and len(first) < NEW_FIELDS_MAX:
                first[k], page_of[k] = v, i
    return custom_form(name, list(first)), first, page_of


class Cancelled(Exception):
    """사용자가 취소함: 읽던 문서는 버린다."""


def process_document(paths, model, proc, ocr, deskew=False, stop=None, form=None):
    """정답 없이 문서 하나를 처리한다. -> dict(source, files, route, doc_type, doc_name, new_type, pages, fields[...], summary) 또는 error.
    fields 각 항목: key, label, kind, value, status('auto'|'review'), reason, candidates, page, line_box,
    path('A' = 칸 상자를 PaddleOCR로 | 'B' = Qwen), checks{second, page}.
    stop: 부를 때마다 True면 Cancelled를 던진다(모델에 묻기 전마다 확인).
    form: 직원이 고른 양식 이름. 판별을 건너뛰고 그 양식으로 읽는다(""이면 양식 없음 = AI로 읽기, 결정 42·74)."""
    def check():
        if stop and stop():
            raise Cancelled()
    pages, lines_list, routes = read_pages(paths, ocr, deskew)
    check()
    base = {"source": [Path(p).name for p in paths], "files": [str(Path(p).resolve()) for p in paths], "deskew": deskew,
            "route": routes, "pages": len(lines_list), "doc_type": "custom",
            # 양식 등록 제안(SPEC-020)에 쓴다: 쪽 크기와 글자 위치(결과 JSON에만, 양식에는 값을 빼고 저장)
            "page_sizes": [list(p.size) for p in pages], "page_anchors": page_anchors(lines_list, [p.size for p in pages])}
    forms = custom_forms()
    name, ranked = match_form(lines_list, forms)
    if form is not None:
        if form and form not in forms:
            raise ValueError(f"'{form}' 양식이 없어요")
        name = form or None
    new_name = None
    if name is None:        # 양식 모름: 등록 양식으로 읽지 않는다(B경로 = 자동 확정 없음). AI에게는 문서 이름만 묻는다
        _, new_name = resolve_ai_type(ask_doc_type(model, proc, pages, lines_list, []), [])
        new_name = new_name or UNNAMED
        check()
    base["form_match"] = {"status": "chosen" if form is not None else "matched" if name else "unknown", "scores": [[n, round(v, 2)] for n, v in ranked[:3]]}
    if name:
        out = read_fields(forms[name], model, proc, ocr, pages, lines_list, check)
    else:
        fm, first, page_of = custom_fields(model, proc, new_name, pages, lines_list, check)
        out = read_new_fields(fm, first, page_of, model, proc, pages, lines_list, check)
    if name:
        base["form_match"]["title"] = title = title_state(name, forms[name], lines_list)
        out = [title_review(o, TITLE_REASON.get(title)) for o in out]
        out = apply_trial(forms[name], out)
    if any(map(is_english, lines_list)):
        out = [flag_review(o, R_ENGLISH) for o in out]
    n_rev = sum(o["status"] == "review" for o in out)
    return {**base, "doc_name": name or new_name, "new_type": not name, "fields": out,
            "unread_pages": unread_pages(forms[name] if name else None, out, len(pages)),
            "summary": {"auto": len(out) - n_rev, "review": n_rev}}


UNNAMED = "이름 없는 문서"
TITLE_REASON = {"different": "양식 제목이 조금 달라요", "unknown": "양식 제목을 확인할 수 없어요"}
R_ENGLISH = "영어 문서(아직 측정하지 않음) — 확인하세요"
R_TRIAL = "새 양식 시험 기간(처음 5건) — 확인하세요"


def is_english(lines):
    """이 쪽에 영문자가 한글보다 많은지(결정 81). 숫자·기호는 세지 않는다. 글자가 없는 쪽은 False."""
    text = "".join(L["text"] for L in lines or [])
    return len(re.findall("[A-Za-z]", text)) > sum(map(is_hangul, text))


def title_review(o, reason):
    """제목이 다른 문서의 칸은 모두 확인 필요로. 앞서 붙은 사유는 뒤에 남긴다."""
    if not reason:
        return o
    return flag_review(o, reason) if o["status"] == "auto" else {**o, "reason": " · ".join(filter(None, (reason, o["reason"])))}


def apply_trial(fm, out):
    """시험 기간 양식(SPEC-020)이면 자동 확정 칸도 확인 필요로."""
    if not fm.get("trial_left"):
        return out
    return [{**o, "status": "review", "reason": R_TRIAL} if o["status"] == "auto" else o for o in out]


def b_second(model, proc, img, lines, spec, first, ans2):
    """B경로 두 번째 판독: 이름·번호·날짜·기관명 칸은 값이 있는 줄을 잘라 확대해 다시, 나머지는 OCR 없이 쪽 전체로 다시 읽은 값(ans2)."""
    if zoom_second(spec):
        v = clean(spec["kind"], first or "", spec)
        occ = [i for i, _ in occurrences(spec["kind"], v, lines) if i >= 0] if v not in ("", "없음") else []
        if occ:
            return zoom_raw(model, proc, img, lines[occ[0]])
    return ans2


def _row(key, sp, r, page, box, path, lines):
    if box is None and r["value"]:      # B경로: 값이 적힌 줄에서 값 글자 자리(확인 화면 표시·양식 등록 제안 상자)
        occ = [i for i, _ in occurrences(sp["kind"], r["value"], lines) if i >= 0]
        box = value_box(lines[occ[0]], r["value"]) if occ else None
    return {"key": key, "label": sp["label"], "kind": sp["kind"], "page": page + 1, "line_box": box, "path": path,
            "source_of_box": "상자" if path == "A" else "AI", **r}


def value_box(L, value):
    """줄 안에서 값 글자 자리만큼 자른 상자 [x0, y0, x1, y1](라벨 뺌). 줄 글에 값이 없거나 두 번 이상 나오면(어느 자리인지 모름) 줄 전체.
    shortcut: 표기를 정리한 값(날짜 '2026-10-31' 등)은 줄 전체로 둔다, 관리자가 상자를 고치면 된다."""
    parts, text, offs = line_parts(L)
    ms = list(re.finditer(r"\s*".join(map(re.escape, re.sub(r"\s", "", value))), text))
    rs = span_rects(parts, offs, ms[0].start(), ms[0].end(), pad=0) if len(ms) == 1 else []
    if not rs:
        return [round(L[k]) for k in ("x0", "y0", "x1", "y1")]
    return [round(min(r[0] for r in rs)), round(min(r[1] for r in rs)), round(max(r[2] for r in rs)), round(max(r[3] for r in rs))]


def _b_decide(sp, first, ans2, page, model, proc, pages, lines_list):
    try:
        second, failed = b_second(model, proc, pages[page], lines_list[page], sp, first, ans2), False
    except Exception as err:   # 두 번째 판독 실패: 그 칸만 사용자 확인
        if out_of_memory(err):
            raise
        second, failed = None, True
    return decide(sp, first, second, lines_list[page], path="B", second_failed=failed)


def read_fields(fm, model, proc, ocr, pages, lines_list, check):
    """등록 양식 읽기. 칸 상자가 있는 칸 = A경로(read_a_field), 없는 칸 = B경로(Qwen이 OCR 줄을 근거로).
    상자의 쪽이 문서에 없는 칸은 읽지 않고 빈 값·확인 필요(다른 쪽 사람의 값이 들어가지 않게, 결정 78)."""
    specs = fm["fields"]
    asked = [k for k, sp in specs.items() if not sp.get("box")]
    got = joint_answers(model, proc, fm, {0: asked}, pages, lines_list, check) if asked else {}
    out, aligned = [], {}
    for key, sp in specs.items():
        check()
        if sp.get("box") and sp["box"]["page"] > len(pages):
            r = decide(sp, "", None, [], path="A")
            out.append(_row(key, sp, {**r, "reason": "칸 상자 쪽이 문서에 없음 — " + r["reason"]}, 0, None, "A", []))
        elif key not in asked:
            pi = sp["box"]["page"] - 1
            if pi not in aligned:
                aligned[pi] = align_page(fm, pages[pi], lines_list[pi], pi + 1)
            img, m, failed = aligned[pi]
            r = read_a_field(sp, model, proc, ocr, img, lines_list[pi], check)
            box = box_pixels(sp["box"], img.size)
            out.append(_row(key, sp, flag_review(r, R_ALIGN) if failed else r, pi,
                            to_page(m, box) if m else list(box), "A", lines_list[pi]))
        else:
            g = got.get(key, {})
            r = _b_decide(sp, g.get("ans", ""), g.get("ans2"), 0, model, proc, pages, lines_list)
            out.append(_row(key, sp, r, 0, None, "B", lines_list[0]))
    return tidy_printed(out, fm.get("words") or [])


def align_page(fm, img, lines, page):
    """A경로 칸을 자르기 전에 페이지를 등록 서식 자리에 맞춘다 → (읽을 이미지, 변환 또는 None, 정렬 실패 여부).
    인쇄 글자 위치가 저장되지 않은 양식도 맞출 수 없으므로 실패다(결정 141)."""
    m = find_transform(lines, fm["anchors"], page, img.size)
    return (img, None, True) if m is None else (warp(img, m), m, False)


def read_a_field(sp, model, proc, ocr, img, lines, check):
    """A경로 칸 하나(2026-12-02 사용자 결정).
    첫 값 = 상자 자리를 PaddleOCR로. 상자 안 인쇄 글자는 뺀다(빼고 비면 "빈칸으로 보여요").
    두 번째 판독 = 이름·번호·날짜·기관·주소 칸은 같은 상자를 확대해 Qwen에 OCR 힌트 없이, 나머지는 확대해 PaddleOCR로
    (이때 OCR 확신도가 낮으면 확인 필요). 글자가 상자 가장자리에 걸리면 어느 칸이든 확인 필요(잘린 값)."""
    printed = sp.get("printed", [])
    first, second, failed, warn, a = "", None, False, "", {}
    try:        # OCR·모델 오류는 그 칸만 사용자 확인(문서 전체를 멈추지 않음)
        a = read_box_info(ocr, img, sp["box"], cands=common_on())
        first = strip_printed(a["text"], printed)
        if a["text"] and not first:
            warn = R_PRINTED
        elif a["edge"]:
            warn = R_EDGE
        if zoom_second(sp):
            check()
            x0, y0, x1, y1 = box_pixels(sp["box"], img.size)
            second = strip_printed(zoom_raw(model, proc, img, {"x0": x0, "y0": y0, "x1": x1, "y1": y1}), printed)
        else:
            b = read_box_info(ocr, img, sp["box"], scale=SECOND_SCALE)
            second = strip_printed(b["text"], printed)
            if not warn and min(a["score"], b["score"]) < CONF_MIN:
                warn = R_CONF
    except Cancelled:
        raise
    except Exception as err:
        if out_of_memory(err):
            raise
        failed = True
    r = decide(sp, first, second, lines, path="A", second_failed=failed)
    if not failed and a.get("cands") is not None:
        r = ocr_candidate_check(sp, r, a["cands"], second)
    # 측정용 기록(값·상태에는 쓰지 않음): 가장자리 기준 비교(결정 61), 조각별 OCR 후보(FEAT-039 순위 표)
    r = {**r, "checks": {**r["checks"], "edge_over": a.get("edge_over"), "glyph_h": a.get("glyph_h"),
                         "ocr_cands": [[t for t, _ in c] for c in a["cands"]] if a.get("cands") else None}}
    if warn == R_PRINTED:       # 값이 서식 인쇄 글자뿐: 빈 값 사유 대신 이 사유로
        return {**r, "status": "review", "reason": R_BLANK}
    return flag_review(r, warn)


SIMILAR_GAP = 0.8      # 후보 1·2등 점수 차이가 이보다 작으면 의심(결정 145: 저장된 결과로 계산해 정함)


def similar_values(pieces):
    """1등 값과 글자 수가 같고 한글 한 글자만 다른 후보 값들('하승현'과 '하승헌')."""
    top = squash(" ".join(c[0][0] for c in pieces if c))
    def one_apart(v):
        diff = [(a, b) for a, b in zip(top, squash(v)) if a != b]
        return len(squash(v)) == len(top) and len(diff) == 1 and all("가" <= ch <= "힣" for ch in diff[0])
    return [v for v in alternatives(pieces) if one_apart(v)]


def ocr_candidate_check(sp, r, pieces, second):
    """OCR 후보(FEAT-039, 공통 검사). Qwen(두 번째 판독) 값이 2등 이하 후보로 만든 값과 같으면 확인 필요로 보내고 그 후보를 맨 앞에.
    1·2등 확률 차이는 checks.ocr_gap에 기록하고, 이름·기관 명칭 칸에서 비슷한 글자 후보와 차이가 작을 때만 사유로 쓴다(결정 65·145). 값은 바꾸지 않는다."""
    gaps = [g for g in map(ocr_gap, pieces) if g is not None]
    r = {**r, "checks": {**r["checks"], "ocr_gap": round(min(gaps), 4) if gaps else None}}
    alt = next((v for v in alternatives(pieces) if second and same_value(sp, v, second)), None)
    if alt and not same_value(sp, r["value"], second):
        cands = [alt] + [c for c in r.get("candidates", []) if c != alt]
        reason = r["reason"] if r["status"] == "review" and r["reason"] else R_OCR_QWEN     # 앞선 사유(형식 등)는 둔다
        return {**r, "status": "review", "reason": reason, "candidates": cands}
    if r["status"] == "auto" and gaps and min(gaps) < SIMILAR_GAP and is_name_or_org(sp) and (similar := similar_values(pieces)):
        return {**r, "status": "review", "reason": R_SIMILAR, "candidates": [r["value"], *similar]}
    return r


def read_new_fields(fm, first, page_of, model, proc, pages, lines_list, check):
    """처음 보는 종류의 칸: 쪽마다 OCR 없이 한 번 더 묻고(두 번째 판독) B경로로 판정."""
    second = {}
    for pi in sorted(set(page_of.values())):
        keys = [k for k in first if page_of[k] == pi]
        check()
        second.update(parse_joint(ask(model, proc, pages[pi], joint_question(fm, keys), max_new=40 * len(keys) + 40)[0], keys))
    rows = [_row(k, fm["fields"][k], _b_decide(fm["fields"][k], v, second.get(k), page_of[k], model, proc, pages, lines_list),
                 page_of[k], None, "B", lines_list[page_of[k]]) for k, v in first.items()]
    return tidy_printed(rows, [])


def group_documents(files):
    """명령줄 파일 → 문서 목록. 파일 하나가 문서 하나이고, 'X_p1.png', 'X_p2.png'처럼 쪽 번호가 붙은 이미지는 한 문서로 묶는다."""
    docs = {}
    for f in map(Path, files):
        m = re.fullmatch(r"(.+)_p(\d+)", f.stem)
        key = (str(f.parent / m[1]), "img") if m and f.suffix.lower() in (".png", ".jpg", ".jpeg") else (str(f), "one")
        docs.setdefault(key, []).append((int(m[2]) if key[1] == "img" else 0, f))
    return [[f for _, f in sorted(v)] for v in docs.values()]


ROUTE_LABEL = {"pdf_text": "PDF 안 글자", "ocr": "OCR"}
SUPPORTED = (".pdf", ".png", ".jpg", ".jpeg")
DOCX_REJECT = "이 파일은 읽을 수 없어요. Word에서 PDF로 저장한 뒤 넣어 주세요."


STATUS_LABEL = {"auto": "자동 확정", "confirmed": "사용자 확인", "edited": "사용자 수정", "review": "확인 필요"}
EXPORT_COLUMNS = ["파일", "문서 종류", "항목", "값", "상태", "확인 사유", "쪽"]


# 함수 안에서만 쓰는 다른 기능의 이름: 맨 아래에서 불러온다(서로 부르는 기능끼리 순환해도 됨)
from DB.storage import custom_forms  # noqa: E402,F401
from Fuc.hallucination_check.hallucination_check import occurrences, squash, zoom_raw  # noqa: E402,F401
from Fuc.path_a_ocr.path_a_ocr import lines_xy, make_ocr, ocr_items  # noqa: E402,F401
from Fuc.path_b_vlm.path_b_vlm import ask, garbled, load, with_ocr  # noqa: E402,F401
from Fuc.pdf_text.pdf_text import extract_text_layer, is_hangul  # noqa: E402,F401
from Fuc.read_pipeline.preprocess import preprocess, render  # noqa: E402,F401
from Fuc.scoring.scoring import clean  # noqa: E402,F401
from Fuc.hallucination_check.verify import R_ALIGN, R_BLANK, R_CONF, R_EDGE, R_OCR_QWEN, R_PRINTED, R_SIMILAR, common_on, decide, flag_review, is_name_or_org, same_value, tidy_printed, zoom_second  # noqa: E402,F401
from Fuc.path_a_ocr.ctc_beam import alternatives, ocr_gap  # noqa: E402
from Fuc.redact.redact import line_parts, span_rects  # noqa: E402
from Fuc.path_a_ocr.align import find_transform, to_page, warp  # noqa: E402
from Fuc.path_a_ocr.box_read import CONF_MIN, SECOND_SCALE, box_pixels, read_box, read_box_info, strip_printed  # noqa: E402,F401
