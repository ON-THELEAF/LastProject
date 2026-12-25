"""자동 확정 판정 한 곳(FEAT-022, 결정 62). 조건: ① 위치 출처 상자(A경로) ② 두 번째 판독이 첫 값과 같음 ③ 값이 페이지 글자에 있음(페이지 대조)
④ 확인 필요로만 보내는 검사(형식 등)에 걸리지 않음. B경로(AI 칸): 같은 검사를 다 하되 상태는 늘 확인 필요."""
import datetime
import os
import re
import unicodedata

from Fuc.hallucination_check.hallucination_check import format_ok, occurrences, squash
from Fuc.scoring.scoring import clean, norm

ZOOM_KINDS = ("name", "person", "number", "date")
R_EMPTY = "값을 읽지 못함 — 확인하세요"
R_FAILED = "두 번째 판독 실패 — 확인하세요"
R_SECOND = "두 번째 판독 값이 다름 — 확인하세요"
R_PAGE = "페이지 글자에서 값을 못 찾음 — 확인하세요"
R_B = "위치 출처 AI — 확인하세요"      # 다른 검사를 모두 통과한 AI 칸(기능명세서 FEAT-022·INTERFACE와 같은 이름)
R_EDGE = "글자가 칸 상자 가장자리에 걸림 — 확인하세요"
R_CONF = "OCR 확신도가 낮음 — 확인하세요"
R_PRINTED = "서식 인쇄 글자만 읽힘 — 확인하세요"
R_ALIGN = "페이지를 서식 자리에 맞추지 못함 — 확인하세요"
R_FORMAT = "번호 형식이 맞지 않음 — 확인하세요"
R_DATE = "날짜 형식이 맞지 않음 — 확인하세요"
R_AMOUNT = "금액 형식이 맞지 않음 — 확인하세요"
R_CHECK = "번호 검증 숫자가 맞지 않음 — 확인하세요"
R_NAME = "이름 뒤에 다른 글자가 붙음 — 확인하세요"
R_ADDR = "주소 숫자가 붙어 있음 — 확인하세요"
R_NUMBER = "숫자 칸에 다른 글자가 있음 — 확인하세요"
R_OCR_QWEN = "OCR 오독 의심(Qwen 불일치) — 확인하세요"

# 번호 칸 형식(2026-12-02 사용자 결정, FEAT-022 예외): 숫자와 '-'만, 자릿수 모양이 맞아야 한다.
# 맞지 않으면 확인 필요로만 보낸다(값을 고치지 않고, 형식이 맞다고 자동 확정을 늘리지도 않는다).
ID_FORMATS = (
    (r"전화|연락처|휴대|핸드폰|팩스", r"0\d{1,2}-?\d{3,4}-?\d{4}"),
    (r"주민등록번호|외국인등록번호|법인등록번호", r"\d{6}-?\d{7}"),
    (r"사업자(등록)?번호", r"\d{3}-?\d{2}-?\d{5}"),
)


def id_format_bad(spec, value):
    """번호 칸인데 형식이 틀렸는지. 번호 칸이 아니면 False."""
    label = re.sub(r"\s", "", spec["label"])
    return any(re.search(lab, label) and not re.fullmatch(pat, value.strip()) for lab, pat in ID_FORMATS)


def common_on():
    """공통 검사(형식 확대·OCR 후보, 결정 59). BD_COMMON=0이면 끈다(측정에서 2026-12-02 방식 ①을 다시 낼 때)."""
    return os.environ.get("BD_COMMON", "1") != "0"


DATE_RE = re.compile(r"(\d{4}|\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})")
AMOUNT_OK = re.compile(r"[\d,.\s원₩\\금정일이삼사오육칠팔구십백천만억조()\-]+")


def _real_date(value):
    m = DATE_RE.search(value)
    if not m:
        return False
    y = int(m[1]) + (2000 if len(m[1]) == 2 else 0)
    try:
        datetime.date(y, int(m[2]), int(m[3]))
    except ValueError:
        return False
    return True


def _check_digit_ok(digits, weights, mod_extra=False):
    total = sum(int(d) * w for d, w in zip(digits, weights))
    if mod_extra:       # 사업자등록번호: 9번째 자리 × 5의 십의 자리를 더한다(국세청 공개 방식)
        total += int(digits[8]) * 5 // 10
    return (10 - total % 10) % 10 == int(digits[-1])


def format_problem(spec, value):
    """형식이 틀린 이유(확인 필요 사유) 또는 ''. 값을 고치지 않고, 맞다고 자동 확정을 늘리지도 않는다(결정 46·64).
    검증 숫자는 사업자등록번호만 본다. 주민·외국인·법인등록번호는 숫자·'-'·자릿수만."""
    v = (value or "").strip()
    if not v or v == "없음":
        return ""
    if id_format_bad(spec, v):
        return R_FORMAT
    if not common_on():
        return ""
    label = re.sub(r"\s", "", spec["label"])
    if spec["kind"] == "date" and not _real_date(v):
        return R_DATE
    if spec["kind"] == "amount" and not (AMOUNT_OK.fullmatch(v) and re.search(r"[\d일이삼사오육칠팔구십백천만억]", v)):
        return R_AMOUNT
    digits = re.sub(r"\D", "", v)
    if re.search(r"사업자(등록)?번호", label) and len(digits) == 10 and not _check_digit_ok(digits, (1, 3, 7, 1, 3, 7, 1, 3, 5), True):
        return R_CHECK
    return ""


def zoom_second(spec):
    """두 번째 판독을 그 자리를 잘라 확대한 이미지로 Qwen에 물을 칸인지: 이름·번호·날짜 종류이거나 기관명·주소 칸."""
    return spec["kind"] in ZOOM_KINDS or bool(re.search(r"기관|발급|주소|소재지|거소", spec["label"]))


def flag_review(r, reason):
    """자동 확정 판정이라도 OCR 쪽 경고(가장자리·확신도)가 있으면 확인 필요로."""
    if r["status"] != "auto" or not reason:
        return r
    return {**r, "status": "review", "reason": reason, "candidates": [r["value"]] if r["value"] else []}


ADDR_LABEL = r"주소|소재지|거소"


def is_address(spec):
    return bool(re.search(ADDR_LABEL, spec["label"]))


NAME_TAIL = re.compile(r"[가-힣][^가-힣]+$")
ADDR_STUCK = re.compile(r"[로길]\s*\d{5,}|\d{4,}\s*[동층]")


NUMBER_ONE = re.compile(r"(\d+|\d{1,3}(,\d{3})+)(\.\d+)?\s*[㎡점]?", re.ASCII)      # 허용하는 단위는 export.parse_value와 같다


def number_cut(spec, raw):
    """숫자 칸인데 읽은 글자가 숫자 하나가 아닌지. clean은 앞 숫자만 남기므로(110-123-456789 → 110) 정리하기 전 글자로 본다(결정 82)."""
    return spec["kind"] == "number" and bool(raw) and not NUMBER_ONE.fullmatch(raw)


def stuck_problem(spec, value):
    """이름 뒤에 붙은 글자·주소의 붙은 숫자(결정 76), 숫자 칸의 다른 글자(결정 82) 또는 ''. 최종 저장 값으로 보므로 format_problem과 따로 둔다. [전체 확정]·[승인] 경고에도 쓴다(결정 77)."""
    if spec["kind"] == "name" and NAME_TAIL.search(value.strip()):
        return R_NAME
    if is_address(spec) and ADDR_STUCK.search(value):
        return R_ADDR
    label = re.sub(r"\s", "", spec["label"])
    if number_cut(spec, value.strip()) and not any(re.search(lab, label) for lab, _ in ID_FORMATS):     # 정해진 번호 형식이 있으면 format_problem이 본다
        return R_NUMBER
    return ""


def same_value(spec, a, b):
    """두 판독값이 같은가. 주소 칸은 띄어쓰기·쉼표 차이를 같은 값으로 본다(2026-12-02 사용자 결정, 저장 값은 그대로)."""
    kind = spec["kind"]
    x, y = norm(kind, clean(kind, a, spec)), norm(kind, clean(kind, b, spec))
    if x is None or y is None or x == "" or y == "":
        return False
    if x == y or not (isinstance(x, str) and isinstance(y, str)):
        return x == y
    x, y = squash(unicodedata.normalize("NFKC", x)), squash(unicodedata.normalize("NFKC", y))
    if is_address(spec):
        x, y = x.replace(",", ""), y.replace(",", "")
    return x == y


def qwen_spacing(spec, value, second):
    """주소 칸: 두 번째 판독과 띄어쓰기만 다르면 그 띄어쓰기로 쓴 값(결정 71). 글자·쉼표가 하나라도 다르면 값 그대로."""
    if is_address(spec) and second and "".join(value.split()) == "".join(second.split()):
        return " ".join(second.split())
    return value


def decide(spec, first, second, lines, *, path, second_failed=False):
    """칸 하나의 판정 -> {value, status('auto'|'review'), reason, checks{second, page}, candidates}."""
    kind = spec["kind"]
    value = clean(kind, first or "", spec)
    empty = value.strip() in ("", "없음")
    page = not empty and bool(occurrences(kind, value, lines or []))
    sec = False if second_failed or second is None or empty else same_value(spec, first, second)
    second_v = clean(kind, second, spec) if second else ""
    final = qwen_spacing(spec, value, second_v)      # 저장할 값. 아래 검사 중 stuck_problem만 이 값으로 본다
    raws = [clean("text", r or "", spec) for r in (first, second)]
    cut = next((r for r in raws if number_cut(spec, r)), "")
    if cut and not empty:
        final = cut      # 잘린 숫자 대신 읽은 글자 그대로: 직원이 잘린 줄 모르고 확정하지 않게(결정 82)
    if empty:
        reason = R_EMPTY
    elif cut:
        reason = R_NUMBER
    elif format_problem(spec, value):
        reason = format_problem(spec, value)
    elif second_failed or second is None:
        reason = R_FAILED
    elif sec is False:
        reason = R_SECOND
    elif not page:
        reason = R_PAGE
    elif stuck_problem(spec, final):
        reason = stuck_problem(spec, final)
    elif path == "B":
        reason = R_B
    else:
        reason = ""
    review = bool(reason)
    cands = list(dict.fromkeys(v for v in ((final, *raws) if cut else (final, second_v if format_ok(kind, second_v, spec) else "")) if v)) if review else []
    return {"value": final, "status": "review" if review else "auto", "reason": reason,
            "checks": {"second": sec, "page": page}, "candidates": cands}
