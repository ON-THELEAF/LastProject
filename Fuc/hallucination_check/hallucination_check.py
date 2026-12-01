"""환각검증 도우미: 값이 페이지 글자에 있는지(occurrences), 값 형식(format_ok), 확대 재판독(zoom_raw).
판정(자동 확정/확인 필요)은 verify.decide 한 곳에서 한다. 기본 양식용 규칙 검사(check_field·교차 규칙 등)는 2026-12-02에 지웠다."""
import os
import re


from PIL import Image  # noqa: E402


DATE_ANY = re.compile(r"(?<!\d)((?:19|20)\d{2})(?:\s*년\s*|\s*[.\-/]\s*|\s+)(\d{1,2})(?:\s*월\s*|\s*[.\-/]\s*|\s+)(\d{1,2})(?!\d)")
# 페이지 OCR 캐시 키에 들어간다: OCR 설정이 바뀌면 옛 캐시를 쓰지 않도록 올린다
OCR_DET = "PP-OCRv5_server_det" if os.environ.get("BD_OCR") == "server" else "PP-OCRv5_mobile_det"


def squash(s):
    return re.sub(r"\s+", "", s or "")


def spaced(s):
    """OCR이 글자 사이에 공백을 넣거나("잔 금") 빼는 것에 상관없이 찾도록 글자 사이에 \\s*를 끼운 패턴"""
    return r"\s*".join(re.escape(c) for c in squash(s))


def format_ok(kind, v, spec=None):
    """값의 모양이 필드 종류에 맞는가(서식 불문). 문장·설명이 답으로 나오면 걸린다."""
    if kind == "name":
        return bool(re.fullmatch(r"[가-힣]{2,20}", squash(v)))      # 법인 소유자("주식회사…개발")도 있어 20자까지
    if kind == "date":
        m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", v)
        return bool(m) and 1 <= int(m[2]) <= 12 and 1 <= int(m[3]) <= 31
    if kind == "amount":
        return bool(re.fullmatch(r"\d[\d,]*", v))
    if kind == "number":
        return bool(re.fullmatch(r"\d+(\.\d+)?", v))
    if kind == "person":
        return 2 <= len(person_key(v)) <= 60 and not re.search(r"\d", v)
    if kind == "choice":
        return v in [c["value"] for c in (spec or {}).get("choices", [])]
    if kind in ("grade", "text") and ("\n" in v.strip() or len(v) > 80):     # 값 하나를 물었는데 문서 전체를 옮겨 적은 답
        return False
    if kind == "owners":
        pairs = parse_owners(v)
        return bool(pairs) and all(re.fullmatch(r"[가-힣]{2,20}", n) for n, _ in pairs) and share_sum_ok(pairs)
    return True


def share_sum_ok(pairs):
    """공유 지분은 합이 1이어야 한다(한 명뿐이고 지분이 없으면 통과)."""
    from fractions import Fraction
    if len(pairs) == 1 and not pairs[0][1]:
        return True
    if any(not s for _, s in pairs):
        return False
    try:
        return sum(Fraction(*map(int, s.split("/"))) for _, s in pairs) == 1
    except (ValueError, ZeroDivisionError):
        return False


def dates_in(text):
    """텍스트 안의 날짜 매치(월 1~12, 일 1~31만 인정)"""
    text = text.replace("_", " ")      # 양식의 밑줄 빈칸을 OCR이 '_'로 읽는다('_2025_년_6_월 _9_일'). 길이가 같아 위치는 그대로
    return [m for m in DATE_ANY.finditer(text) if 1 <= int(m[2]) <= 12 and 1 <= int(m[3]) <= 31]


EN_MON = {m[:3].lower(): i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                                   "September", "October", "November", "December"], 1)}
_MON = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
DATE_FORMS = [   # (패턴, 연·월·일 그룹 순서) — 한국식은 dates_in이 맡는다
    (re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+" + _MON + r",?\s+((?:19|20)\d{2})", re.I), "dmy"),
    (re.compile(_MON + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+((?:19|20)\d{2})", re.I), "mdy"),
]


def any_dates(text):
    """텍스트 안의 날짜(한국어·영어 표기) → [(연, 월, 일, 시작 위치)]. 없는 날짜는 뺀다."""
    out = [(int(m[1]), int(m[2]), int(m[3]), m.start()) for m in dates_in(text)]
    for pat, order in DATE_FORMS:
        for m in pat.finditer(text):
            if order == "dmy":
                y, mo, d = int(m[3]), EN_MON[m[2][:3].lower()], int(m[1])
            else:
                y, mo, d = int(m[3]), EN_MON[m[1][:3].lower()], int(m[2])
            if 1 <= mo <= 12 and 1 <= d <= 31 and (y, mo, d) not in [o[:3] for o in out]:
                out.append((y, mo, d, m.start()))
    return out


def occurrences(kind, v, lines):
    """페이지 줄에서 값 v가 나오는 곳 -> [(줄 번호, 줄 안 시작 위치)]. 줄 번호 -1 = 한 줄에서는 못 찾았지만 페이지 전체에는 있음(여러 줄에 걸친 긴 값)"""
    out = []
    if kind == "owners":      # 첫 소유자 이름의 위치(상자 표시용). 모든 이름 확인은 check_field가 한다
        pairs = parse_owners(v)
        return occurrences("name", pairs[0][0], lines) if pairs else []
    if kind == "number":
        want = norm("number", v)
        for i, L in enumerate(lines):
            out += [(i, m.start()) for m in NUM_RE.finditer(L["text"].replace(",", "")) if want is not None and float(m.group()) == want]
        return out
    if kind == "amount":
        want = norm("amount", v)
        for i, L in enumerate(lines):
            for m in re.finditer(r"\d[\d,]*", L["text"]):
                if want is not None and int(m.group().replace(",", "") or 0) == want:
                    out.append((i, m.start()))
    elif kind == "date":
        want = norm("date", v)
        for i, L in enumerate(lines):
            out += [(i, pos) for y, mo, d, pos in any_dates(L["text"]) if (y, mo, d) == want]
    elif kind == "grade":     # 등급은 낱말 단위로(증명서 번호 'N2…' 안의 '1급'을 등급으로 세지 않도록). 5급 = Level 5
        key = norm(kind, v)
        out += [(i, 0) for i, L in enumerate(lines) if key and any(grade_key(t) == key for t in re.split(r"[\s:：,/|]+", L["text"]))]
    elif kind == "person":    # 고유 이름: 글자만 비교(대소문자·공백 무시). 거친 스캔에서 OCR이 한 글자쯤 흐리게 읽어도 찾은 것으로 본다
        key = norm(kind, v)
        out += [(i, 0) for i, L in enumerate(lines) if key and key in norm(kind, L["text"])]
    else:      # name / text: OCR 공백 차이를 무시하고 찾는다
        h = "".join(re.findall(r"[가-힣]", v)) if kind == "name" else squash(v)
        if len(h) >= 2 if kind == "name" else h:
            pat = re.compile("(?=" + spaced(h) + ")")
            for i, L in enumerate(lines):
                out += [(i, m.start()) for m in pat.finditer(L["text"])]
            if not out and kind != "name" and h in squash(" ".join(L["text"] for L in lines)):
                out.append((-1, 0))
            if not out and kind != "name":     # 표 칸 안에서 줄이 바뀐 값('숙박시설(생활' / '숙박시설)'): 앞부분은 한 줄, 뒷부분은 다음 줄에
                sq = [squash(L["text"]) for L in lines]
                if any(h[:k] in sq[i] and h[k:] in sq[i + 1] for i in range(len(sq) - 1) for k in range(2, len(h) - 1)):
                    out.append((-1, 0))
    return out


# 종합설계 요약 3번 ③: 확대해 다시 읽는 칸은 양식의 칸 설정 zoom으로 정한다
#   zoom: "number"(번호·등급·날짜: 확대해 다시 읽은 값과 한 글자라도 다르면 사용자 확인) | "name"(이름·기관명)
#   이름 칸(name·owners)은 따로 적지 않아도 확대한다. 시험·과정 이름처럼 긴 값은 OCR 조각 하나에 안 담겨 하지 않는다


# ───────── 이름 칸 확대 재판독 ─────────
# OCR이 한 획 틀리게 읽은 이름(굿타임→곳타임)을 B가 그대로 따라 쓰면 규칙으로 못 잡는다. OCR 없이 페이지 전체를 다시 묻는 방식은
# 이름 자리에 주소를 답하는 일이 잦았다(실제 건축물대장 5건, 2026-10-25). 그 이름이 적힌 OCR 조각만 3배로 키워 글자를 옮겨 적게 하면 맞게 읽었다.
ZOOM_Q = "이 이미지에 적힌 글자를 한 글자씩 그대로 옮겨 적으세요. 설명 없이 글자만 답하세요."


def zoom_raw(model, proc, img, part, pad=8, scale=3):
    """OCR 조각 상자만 잘라 3배로 키워 글자를 옮겨 적게 한 답(원문)."""
    box = (max(0, int(part["x0"]) - pad), max(0, int(part["y0"]) - pad), min(img.width, int(part["x1"]) + pad), min(img.height, int(part["y1"]) + pad))
    crop = img.crop(box)
    crop = crop.resize((crop.width * scale, crop.height * scale), Image.LANCZOS)
    return ask(model, proc, crop, ZOOM_Q, max_new=48)[0]


# 함수 안에서만 쓰는 다른 기능의 이름: 맨 아래에서 불러온다(서로 부르는 기능끼리 순환해도 됨)
from Fuc.path_b_vlm.path_b_vlm import ask  # noqa: E402,F401
from Fuc.scoring.scoring import NUM_RE, grade_key, norm, parse_owners, person_key  # noqa: E402,F401
