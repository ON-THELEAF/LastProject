"""자동 확정 판정 한 곳(FEAT-022). 조건은 두 가지뿐: ① 두 번째 판독이 첫 값과 같음 ② 값이 페이지 글자에 있음.
- DOCX: 쪽 이미지가 없어 두 번째 판독을 못 하므로 ②만 본다.
- B경로(칸 상자 없음·처음 보는 양식): 두 검사를 다 하되 상태는 늘 확인 필요."""
import re
import unicodedata

from Fuc.hallucination_check.hallucination_check import format_ok, occurrences, squash
from Fuc.scoring.scoring import clean, norm

ZOOM_KINDS = ("name", "person", "number", "date")
R_EMPTY = "값을 읽지 못함 — 확인하세요"
R_FAILED = "두 번째 판독 실패 — 확인하세요"
R_SECOND = "두 번째 판독 값이 다름 — 확인하세요"
R_PAGE = "페이지 글자에서 값을 못 찾음 — 확인하세요"
R_B = "처음 보는 칸(B경로) — 확인하세요"
R_EDGE = "글자가 칸 상자 가장자리에 걸림 — 확인하세요"
R_CONF = "OCR 확신도가 낮음 — 확인하세요"
R_PRINTED = "서식 인쇄 글자만 읽힘 — 확인하세요"
R_ALIGN = "페이지를 서식 자리에 맞추지 못함 — 확인하세요"
R_FORMAT = "번호 형식이 맞지 않음 — 확인하세요"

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


def decide(spec, first, second, lines, *, path, is_docx, second_failed=False):
    """칸 하나의 판정 -> {value, status('auto'|'review'), reason, checks{second, page}, candidates}."""
    kind = spec["kind"]
    value = clean(kind, first or "", spec)
    empty = value.strip() in ("", "없음")
    page = not empty and bool(occurrences(kind, value, lines or []))
    if is_docx:
        sec = None
    else:
        sec = False if second_failed or second is None or empty else same_value(spec, first, second)
    if empty:
        reason = R_EMPTY
    elif id_format_bad(spec, value):
        reason = R_FORMAT
    elif second_failed or (not is_docx and second is None):
        reason = R_FAILED
    elif sec is False:
        reason = R_SECOND
    elif not page:
        reason = R_PAGE
    elif path == "B":
        reason = R_B
    else:
        reason = ""
    review = bool(reason)
    second_v = clean(kind, second, spec) if second else ""
    cands = list(dict.fromkeys(v for v in (value, second_v if format_ok(kind, second_v, spec) else "") if v)) if review else []
    return {"value": value, "status": "review" if review else "auto", "reason": reason,
            "checks": {"second": sec, "page": page}, "candidates": cands}
