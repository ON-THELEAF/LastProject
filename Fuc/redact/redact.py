"""개인정보 가리기(FEAT-040): 내보내기 값 가리기(SPEC-018)와 가린 사본 만들기(SPEC-019).
원본 문서·확인 화면·서버 JSON 로그는 바꾸지 않는다.

찾는 규칙은 kordoc(MIT License, Copyright (c) 2026 chrisryugj, https://github.com/chrisryugj/kordoc)
src/redact-rules.ts 를 참고해 다시 썼다(코드를 옮기지 않음): '법인' 라벨이 있으면 주민번호로 보지 않기
(여기서는 칸 이름이나 번호 바로 앞 라벨이 '법인등록번호'일 때만. 생년월일·검증 숫자는 보지 않음, 결정 56·64), 전화번호 가입자 번호가 모두 0이면 자리표시자로 보기.
가린 사본은 pypdfium2(Apache-2.0)로 쪽을 그림으로 만들고 Pillow로 칠한 뒤 그림만 담은 PDF로 묶는다(PyMuPDF는 쓰지 않음)."""
import io
import re
import threading
from pathlib import Path

DEFAULT_MASK = {"rrn": True, "phone": False, "account": False}    # SPEC-018 기본값


def check_mask(mask):
    """화면이 보낸 가리기 선택 → 세 가지가 다 있는 선택. 없거나 빠진 것은 기본값, 모르는 이름이나 참·거짓이 아닌 값은 거절."""
    if mask is None:
        return DEFAULT_MASK
    if not isinstance(mask, dict) or not mask.keys() <= DEFAULT_MASK.keys() or not all(type(v) is bool for v in mask.values()):
        raise ValueError("가리기 선택이 잘못됐어요 — 화면을 다시 열어 주세요")
    return {**DEFAULT_MASK, **mask}


DPI = 150           # 읽을 때 쪽 그림과 같은 해상도(글자 조각 좌표가 이 기준)
PAD = 2             # 칠하는 상자를 앞뒤로 넓히는 px

SEP = r"[-–‐‑−－—~]"   # 하이픈 비슷한 글자(전각·유니코드 하이픈 포함)
RRN_RE = re.compile(rf"(?<!\d)(\d{{6}})(\s*{SEP}?\s*)(\d{{7}})(?!\d)")
PHONE_RE = re.compile(r"(?<!\d)(01[016789]|02|0[3-6][1-5]|070|050\d)(\)?[-.\s]?)(\d{3,4})([-.\s]?)(\d{4})(?!\d)")
ACCOUNT_RE = re.compile(r"(?<![\d-])\d[\d\s-]{8,}\d(?![\d-])")
ACCOUNT_BARE_RE = re.compile(r"(?<![\d-])\d{2,6}(?:-\d{2,7}){1,3}(?![\d-])")


def _label_pattern(word):
    """띄어 쓴 라벨, '주민(법인)등록번호'처럼 괄호가 낀 라벨, 한글 한 글자를 잘못 읽은 라벨('추민등록번호')도 찾는다."""
    chars = list(word + "등록번호")
    wrong = [chars] + [chars[:i] + ["[가-힣]"] + chars[i + 1:] for i in range(len(chars))]
    gap = [r"\s*(?:\([^)]*\)\s*)?" if i == len(word) - 1 else r"\s*" for i in range(len(chars) - 1)] + [""]
    return "|".join("".join(c + g for c, g in zip(w, gap)) for w in wrong)


RRN_LABEL_RE = re.compile(f"(?:{_label_pattern('주민')}|{_label_pattern('외국인')})")
# 라벨 뒤에 붙은 '(외국인등록번호)', '·법인등록번호'까지가 라벨이고 그 뒤가 값이다
RRN_FIELD_RE = re.compile(RRN_LABEL_RE.pattern + r"(?:\s*\([^)]*\)|[^0-9가-힣]{0,3}(?:또는|및)?\s*법\s*인\s*등\s*록\s*번\s*호)?")
RRN_EXACT_RE = re.compile(r"[0-9]{6}-[0-9]{7}")
HIDDEN = "*******"   # 값 전체를 가릴 때. 길이가 늘 같아야 몇 자리로 읽었는지 드러나지 않는다
CORP_LABEL_RE = re.compile(r"법인등록번호[:：]?$")   # 번호 바로 앞(띄어쓰기 무시)이 이 라벨일 때만 법인등록번호로 본다
BOTH_LABEL_RE = re.compile(RRN_LABEL_RE.pattern + r"[^0-9]{0,4}법인등록번호[:：]?$")    # '주민등록번호·법인등록번호'는 가린다(결정 90)
EDGE = " :：·|()[]"       # 값 앞뒤에서 떼는 라벨 구분 기호


def _rrn_spans(text):
    """6-7자리 숫자는 모두 주민·외국인등록번호로 보고 뒷자리를 가린다(생년월일 검증 안 함: OCR 한 글자 오독에도 새지 않게).
    칸 이름이나 번호 바로 앞 라벨이 '법인등록번호'일 때만 뺀다(애매하면 가림)."""
    out = []
    for m in RRN_RE.finditer(text):
        before = re.sub(r"\s", "", text[:m.start()])
        if CORP_LABEL_RE.search(before) and not BOTH_LABEL_RE.search(before):
            continue
        out.append((m.start(3), m.end(3)))
    return out


def _phone_spans(text):
    return [(m.start(3), m.end(3)) for m in PHONE_RE.finditer(text) if set(m[3] + m[5]) != {"0"}]


def _keep_last4(text, s, e):
    digits = [i for i in range(s, e) if text[i].isdigit()]
    return [(i, i + 1) for i in digits[:-4]]


def _account_spans(text, context):
    """계좌 라벨(칸 이름·윗줄·같은 줄 앞)이 있으면 숫자 덩어리를, 라벨이 없어도 11~14자리 하이픈 숫자(전화번호 아님)는 계좌로 본다.
    끝 4자리만 남긴다."""
    out = []
    for m in ACCOUNT_RE.finditer(text):
        if "계좌" in context + text[max(0, m.start() - 20):m.start()]:
            out += _keep_last4(text, m.start(), m.end())
    for m in ACCOUNT_BARE_RE.finditer(text):
        n = sum(ch.isdigit() for ch in m[0])
        if 11 <= n <= 14 and not PHONE_RE.fullmatch(m[0]) and not RRN_RE.fullmatch(m[0]):
            out += _keep_last4(text, m.start(), m.end())
    return out


def find_spans(text, opts, context=""):
    """가릴 글자 자리 [(시작, 끝)…]. context: 칸 이름 등 값 앞의 글."""
    spans = []
    if opts.get("rrn"):     # 칸 이름을 앞에 붙여 '법인등록번호' 라벨을 보고, 자리는 값 기준으로 되돌린다
        shift = len(context) + 1
        spans += [(s - shift, e - shift) for s, e in _rrn_spans(context + " " + text)]
    if opts.get("phone"):
        spans += _phone_spans(text)
    if opts.get("account"):
        spans += _account_spans(text, context)
    return sorted({(max(0, s), e) for s, e in spans if e > 0})


def mask_text(text, opts, context=""):
    """→ (가린 글, 가린 자리). 숫자만 '*'로 바꾸고 '-'·띄어쓰기는 둔다."""
    spans = find_spans(text or "", opts, context)
    chars = list(text or "")
    for s, e in spans:
        for i in range(s, e):
            if chars[i].isdigit():
                chars[i] = "*"
    return "".join(chars), spans


def mask_value(field, opts):
    """내보낼 칸 값 하나. 칸 이름을 문맥으로 쓴다(계좌번호 칸, 법인등록번호 칸).
    주민·외국인등록번호 칸(법인등록번호와 같이 쓰는 칸도)은 값이 정확히 6자리-7자리면 뒷자리만, 아니면 잘못 읽은 번호로 보고
    값 전체를 가린다(결정 56·90)."""
    value, label = str(field.get("value") or ""), field.get("label", "")
    if opts.get("rrn") and value.strip() and RRN_LABEL_RE.search(label):
        return value[:7] + HIDDEN if RRN_EXACT_RE.fullmatch(value) else HIDDEN
    return mask_text(value, opts, label)[0]


_PDFIUM = threading.Lock()      # pdfium은 한 번에 한 곳에서만 쓸 수 있다


def pdf_images(src):
    """PDF(경로나 내용) → 쪽 그림(150dpi)."""
    import pypdfium2 as pdfium
    with _PDFIUM:
        pdf = pdfium.PdfDocument(src)
        try:
            return [pdf[i].render(scale=DPI / 72).to_pil().convert("RGB") for i in range(len(pdf))]
        finally:
            pdf.close()


def _page_images(paths):
    """원본 → 쪽 그림(PDF는 pypdfium2로 150dpi). 원본 파일은 읽기만 한다."""
    from Fuc.read_pipeline.read_pipeline import open_image
    out = []
    for p in map(Path, paths):
        if p.suffix.lower() == ".pdf":
            out += pdf_images(p)
        else:
            out.append(open_image(p))
    return out


def line_parts(L):
    """글자 줄 → (조각들, 조각을 띄어쓰기로 이은 글, 조각마다 글 안 시작 자리)."""
    parts = L.get("parts") or [L]
    text, offs = "", []
    for p in parts:
        if text:
            text += " "
        offs.append(len(text))
        text += p["text"]
    return parts, text, offs


def span_rects(parts, offs, s, e, pad=PAD, wide=False):
    """글 자리 [s, e)가 걸친 조각마다 상자. 조각 일부만 걸리면 글자 수 비율로 자르되 글자 폭 차이(하이픈은 숫자보다 좁음)에
    대비해 양끝을 반 글자씩 넓힌다. wide: 글꼴마다 다른 한글 폭을 숫자의 1.5배와 2배로 어림해
    더 넓은 쪽을 칠한다(가린 사본용. 엔진의 값 자리는 예전 그대로)."""
    out = []
    for p, o in zip(parts, offs):
        a, b = max(s, o), min(e, o + len(p["text"]))
        if a >= b:
            continue
        cuts = []
        for hangul in (1.5, 2) if wide else (1,):
            width = lambda t: sum(hangul if "가" <= ch <= "힣" else 1 for ch in t)
            cw = (p["x1"] - p["x0"]) / width(p["text"])
            cuts.append((p["x0"] + cw * (width(p["text"][:a - o]) - 0.5), p["x0"] + cw * (width(p["text"][:b - o]) + 0.5)))
        out.append((max(p["x0"], min(c[0] for c in cuts)) - pad, p["y0"] - pad,
                    min(p["x1"], max(c[1] for c in cuts)) + pad, p["y1"] + pad))
    return out


def _value_rects(pieces, h):
    """왼쪽부터 이어진 글자 조각 [(조각, 값 시작 자리)] → 번호 하나를 칠할 상자들. 숫자가 없으면 [].
    다음 라벨이나 이름(이어진 한글 두 글자)에서 멈춘다. 정확한 6자리-7자리면 뒷자리만, 아니면 값 전체(결정 90)."""
    chars, end = [], None
    for p, start in pieces:
        if end is not None and p["x0"] - end > 3 * h:       # 멀리 떨어진 다른 칸
            break
        word = re.search(r"[가-힣]{2}", p["text"][start:])
        stop = start + word.start() if word else len(p["text"])
        new = [(p, i) for i in range(start, stop) if not p["text"][i].isspace()]
        text = "".join(q["text"][i] for q, i in new)
        if re.search(r"[가-힣]", text) and not re.search(r"\d", text):
            break
        chars, end = chars + new, p["x1"]
        if word or RRN_EXACT_RE.fullmatch("".join(q["text"][i] for q, i in chars).strip(EDGE)):
            break
    text = "".join(p["text"][i] for p, i in chars)
    if not re.search(r"\d", text):
        return []
    chars = chars[len(text) - len(text.lstrip(EDGE)):len(text.rstrip(EDGE))]
    if RRN_EXACT_RE.fullmatch(text.strip(EDGE)):
        chars = chars[-7:]
    out = []
    for p in {id(p): p for p, _ in chars}.values():
        at = [i for q, i in chars if q is p]
        out += span_rects([p], [0], at[0], at[-1] + 1, wide=True)
    return out


def rrn_value_rects(lines):
    """한 쪽에서 주민·외국인등록번호 라벨의 오른쪽 값과 아래 열의 값들을 칠할 상자. 줄이 아니라 자리로 찾는다(값이 두 줄로 나뉘어도)."""
    out = []
    every = [p for L in lines for p in L.get("parts") or [L]]
    mid = lambda b: (b["y0"] + b["y1"]) / 2
    for L in lines:
        parts, text, offs = line_parts(L)
        for m in RRN_FIELD_RE.finditer(text):
            label = [(p, o) for p, o in zip(parts, offs) if o < m.end() and o + len(p["text"]) > m.start()]
            last, o = label[-1]
            boxes = span_rects(parts, offs, m.start(), m.end(), pad=0, wide=True)
            x0, x1, y, h = boxes[0][0], boxes[-1][2], mid(last), last["y1"] - last["y0"]
            # 두 줄로 나뉜 번호까지 모으되, 한글은 같은 줄일 때만 넣는다(기운 스캔에서 윗줄 글자에 멈추지 않게)
            row = lambda x, cy: [p for p in sorted(every, key=lambda p: p["x0"]) if (p["x0"] + p["x1"]) / 2 > x
                                 and abs(mid(p) - cy) <= (0.5 if re.search(r"[가-힣]", p["text"]) else 0.9) * h]
            rest = [(last, m.end() - o)] if last["text"][m.end() - o:].strip(EDGE) else []
            out += _value_rects(rest + [(p, 0) for p in row(last["x1"], y) if p is not last], h)
            bottom = last["y1"]
            for p in sorted(every, key=mid):        # 표 머리 아래 열: 값이 이어지는 동안
                if mid(p) - y <= 0.9 * h or p["x1"] <= x0 or p["x0"] >= x1:
                    continue
                rects = _value_rects([(p, 0)] + [(q, 0) for q in row(p["x1"], mid(p)) if q is not p], h)
                if p["y0"] - bottom > 2.5 * h or not rects:
                    break
                out, bottom = out + rects, p["y1"]
    return out


def piece_rects(lines_list, routes, opts):
    """쪽마다 칠할 상자 [(쪽, x0, y0, x1, y1)]. 글자 줄 안에서 규칙을 찾고(윗줄을 라벨 문맥으로), 주민번호 라벨의 값 자리를 더한다."""
    rects = []
    for pi, lines in enumerate(lines_list):
        above = ""
        for L in lines or []:
            parts, text, offs = line_parts(L)
            spans = find_spans(text, opts, above)
            above = text
            rects += [(pi, *r) for s, e in spans for r in span_rects(parts, offs, s, e, wide=True)]
        if opts.get("rrn"):
            rects += [(pi, *r) for r in rrn_value_rects(lines or [])]
    return sorted(set(rects))


def masked_copy(paths, opts, ocr):
    """가린 사본(PDF, 그림만). 글자는 읽기와 같은 방법(PDF 안 글자 또는 OCR)으로 다시 얻는다. 디스크에 쓰지 않는다.
    → (PDF 내용, 칠한 곳 수). 칠한 곳이 있어도 화면은 늘 "사본을 직접 확인하세요"라고 알린다
    (OCR이 번호나 라벨을 못 읽은 자리는 칠하지 못한다, 결정 90)."""
    from PIL import ImageDraw
    import bridgedocs as bd
    read, lines_list, routes = bd.read_pages([str(p) for p in paths], ocr, deskew=False)
    images = _page_images(paths)
    # 글자를 읽은 그림과 칠할 그림의 쪽 수나 크기가 다르면 엉뚱한 자리를 칠하거나 못 칠한 쪽이 남는다
    if len(images) != len(read) or any(abs(a - b) > 2 for x, y in zip(images, read) for a, b in zip(x.size, y.size)):
        raise ValueError("이 파일은 쪽 모양이 맞지 않아 사본을 만들 수 없어요")
    rects = piece_rects(lines_list, routes, opts)
    for pi, x0, y0, x1, y1 in rects:
        ImageDraw.Draw(images[pi]).rectangle([round(x0), round(y0), round(x1), round(y1)], fill="black")
    out = io.BytesIO()
    images[0].save(out, "PDF", save_all=True, append_images=images[1:], resolution=DPI)
    return out.getvalue(), len(rects)


def copy_name(source):
    """가린 사본의 파일 이름. 원래 이름에 번호가 있으면 이름으로 새지 않게 쓰지 않는다(사람 이름은 가리지 않는다, 결정 95)."""
    stem = re.sub(r"_p\d+$", "", Path(source).stem)
    return "가린 사본.pdf" if find_spans(stem, dict.fromkeys(DEFAULT_MASK, True)) else f"{stem}_가림.pdf"
