"""자동 확정 판정 한 곳(FEAT-022, 결정 62). 조건: ① 위치 출처 상자(A경로) ② 두 번째 판독이 첫 값과 같음 ③ 값이 페이지 글자에 있음(페이지 대조)
④ 확인 필요로만 보내는 검사(형식 등)에 걸리지 않음. B경로(AI 칸): 같은 검사를 다 하되 상태는 늘 확인 필요."""
import datetime
import os
import re
import unicodedata

from Fuc.hallucination_check.hallucination_check import DATE_FORMS, any_dates, format_ok, occurrences, squash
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
R_BLANK = "빈칸으로 보여요"
R_ALIGN = "페이지를 서식 자리에 맞추지 못함 — 확인하세요"
R_FORMAT = "번호 형식이 맞지 않음 — 확인하세요"
R_DATE = "날짜 형식이 맞지 않음 — 확인하세요"
R_AMOUNT = "금액 형식이 맞지 않음 — 확인하세요"
R_CHECK = "번호 검증 숫자가 맞지 않음 — 확인하세요"
R_NAME = "이름 뒤에 다른 글자가 붙음 — 확인하세요"
R_ADDR = "주소 숫자가 붙어 있음 — 확인하세요"
R_ADDR_DOT = "주소에 마침표가 있음 — 확인하세요"
R_RELATION = "관계를 나타내는 말이 아님 — 확인하세요"
R_SURNAME = "성씨 목록에 없는 이름 — 확인하세요"
R_SIMILAR = "비슷한 글자로 읽혔을 수 있음 — 확인하세요"
R_CUT_AMOUNT = "금액 하나가 아님 — 확인하세요"
R_CUT_DATE = "날짜 하나가 아님 — 확인하세요"
R_QUOTE = "이름의 따옴표 밖에 글자가 있음 — 확인하세요"
R_FLAG = "있음·없음 말고 다른 글자가 있음 — 확인하세요"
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


ADDR_ONLINE = re.compile(r"전자우편|메일|홈페이지|누리집|인터넷")      # 마침표가 원래 있는 주소
# 관계 칸에 적는 말. '차녀'는 '자녀'를 잘못 읽은 값으로도 나와 넣지 않는다(확인 필요로 갈 뿐이다)
RELATIONS = set("""본인 배우자 남편 아내 처 부 모 부모 아버지 어머니 부친 모친 자 녀 자녀 아들 딸 장남 장녀 차남 형제 자매 형제자매 형 누나 오빠 언니 동생 남동생 여동생
조부 조모 조부모 할아버지 할머니 외조부 외조모 외조부모 외할아버지 외할머니 손자 손녀 손자녀 외손자 외손녀 며느리 사위 자부 시부 시모 시부모 시아버지 시어머니
장인 장모 삼촌 숙부 숙모 백부 백모 고모 고모부 이모 이모부 외삼촌 조카 사촌 친척 친족 가족 동거인 후견인 성년후견인 법정대리인 지인 친구 동료 직원""".split())


# 한국 성씨(결정 142). 아주 드문 성('영' 등)은 '염' 같은 성을 잘못 읽은 값으로도 나와 넣지 않는다(확인 필요로 갈 뿐이다)
SURNAMES = tuple("""김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구라나민진지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용예경봉사부가복태목형피두감음빈동온호범좌팽승간상시갈단견당""") + tuple(
    "남궁 황보 제갈 사공 선우 서문 독고 동방 망절 어금 장곡 소봉 강전".split())
ORG_LABEL = re.compile(r"기관|회사|명칭|상호|업장|업체|사업자명|증권|금고|은행|대학|법인명|단체|발급처")
PERSON_LABEL = re.compile(r"성명|대표자|서명")


def is_person(spec):
    """사람 이름을 적는 칸인가. '사업자 성명'처럼 사람을 가리키는 말이 있으면 기관 낱말이 함께 있어도 사람이다."""
    label = squash(spec["label"])
    return spec["kind"] in ("name", "person") and bool(PERSON_LABEL.search(label) or not ORG_LABEL.search(label))



def is_name_or_org(spec):
    """사람 이름이나 기관·단체 명칭을 적는 칸인가(주소 칸은 빼고)."""
    return spec["kind"] in ("name", "person", "text") and not is_address(spec) and (is_person(spec) or bool(ORG_LABEL.search(squash(spec["label"]))))


NAME_TAIL = re.compile(r"[가-힣][^가-힣]+$")
ADDR_STUCK = re.compile(r"[로길]\s*\d{5,}|\d{4,}\s*[동층]")


def has_id_format(spec):
    """칸 이름에 정해진 번호 형식(연락처·등록번호 등)이 있는가. 있으면 값 모양은 format_problem이 본다."""
    label = re.sub(r"\s", "", spec["label"])
    return any(re.search(lab, label) for lab, _ in ID_FORMATS)


_COMMA = r"(\d+|\d{1,3}(,\d{3})+)"
_LOW = r"(\d{1,4}|\d,\d{3})"      # 만·원 자리: 1만보다 작은 수
_WEEKDAY = r"([(（]\s*[월화수목금토일](요일)?\s*[)）]|[월화수목금토일]요일)"
_CLOCK = r"(오전|오후)?\s*\d{1,2}\s*(:\s*\d{2}(\s*:\s*\d{2})?|시(\s*\d{1,2}\s*분)?)"
# clean이 값 하나만 남기는 칸에서 '원래 하나뿐인 값'의 모양. 이 모양이 아니면 뜻이 있는 글자가 떨어진 것이다
NUMBER_ONE = re.compile(_COMMA + r"(\.\d+)?\s*[㎡점]?", re.ASCII)      # 허용하는 단위는 export.parse_value와 같다
AMOUNT_ONE = re.compile(r"금?\s*[₩￦\\]?\s*(" + _COMMA + rf"|({_COMMA}\s*억\s*)?(\d\s*천만|{_LOW}\s*만)(\s*(\d\s*천|{_LOW}))?|{_COMMA}\s*억)\s*(원정?)?", re.ASCII)
DATE_ONE = re.compile(rf"(\d{{4}}\s*[-./년\s]\s*\d{{1,2}}\s*[-./월\s]\s*\d{{1,2}}|{'|'.join(p.pattern for p, _ in DATE_FORMS)})\s*일?\s*\.?\s*{_WEEKDAY}?\s*({_CLOCK})?\s*\.?", re.ASCII | re.I)


FLAG_ONE = re.compile(r"[있없](음|다|어요|습니다)\s*\.*")


def cut_problem(spec, raw):
    """clean이 뜻이 있는 글자를 떼어 내는 값이면 그 이유, 아니면 ''. 정리하기 전 글자로 본다(결정 82·83·86)."""
    kind, raw = spec["kind"], (raw or "").strip()
    if not raw:
        return ""
    if kind == "number":
        return "" if NUMBER_ONE.fullmatch(raw) else R_NUMBER
    if kind == "amount":      # 숫자가 없는 한글 금액은 clean이 자르지 않는다
        return R_CUT_AMOUNT if re.search(r"\d", raw) and not AMOUNT_ONE.fullmatch(raw) else ""
    if kind == "date":      # 날짜를 못 찾은 값은 clean이 그대로 두고 format_problem이 거른다
        return R_CUT_DATE if format_ok("date", clean("date", raw)) and not DATE_ONE.fullmatch(raw.replace("_", " ").strip()) else ""
    if kind == "name":      # 따옴표를 뺀 이름과 한글이 다르면 따옴표 밖이 떨어진 것
        return R_QUOTE if norm("name", clean("name", raw)) != norm("name", clean("name", re.sub(r"[\"“”'‘’]", "", raw))) else ""
    if kind == "flag":
        return "" if FLAG_ONE.fullmatch(raw) else R_FLAG
    return ""


def single_date(raw):
    """글자에 날짜가 정확히 하나면 그 날짜(2026-12-26 꼴), 아니면 ''(결정 85). 다른 숫자나 숫자에 붙은 영문자(O·l 오독)가 있으면 어디까지 날짜인지 알 수 없다."""
    dates = any_dates(raw)
    if len(dates) != 1 or re.search(r"\d[A-Za-z]|[A-Za-z]\d", raw):
        return ""
    y, m, d = dates[0][:3]
    value = f"{y}-{m:02d}-{d:02d}"
    numbers = sorted(int(n) for n in re.findall(r"\d+", raw))
    return value if numbers in (sorted((y, m, d)), sorted((y, d))) and _real_date(value) else ""      # (y, d): 달을 영어로 쓴 날짜


def stuck_problem(spec, value):
    """이름 뒤에 붙은 글자·주소의 붙은 숫자(결정 76), 주소의 마침표·모르는 관계 낱말(결정 135), 성씨 목록에 없는 이름(결정 142), 정리하다 떨어지는 글자(결정 82·83) 또는 ''. 최종 저장 값으로 보므로 format_problem과 따로 둔다. [전체 확정]·[승인] 경고에도 쓴다(결정 77)."""
    if spec["kind"] == "name" and NAME_TAIL.search(value.strip()):
        return R_NAME
    if is_address(spec) and ADDR_STUCK.search(value):
        return R_ADDR
    if is_address(spec) and re.search(r"[.．。]", value) and not ADDR_ONLINE.search(squash(spec["label"])):
        return R_ADDR_DOT
    if squash(spec["label"]).endswith("관계") and squash(value) not in {"", "없음"} | RELATIONS:
        return R_RELATION
    if is_person(spec) and squash(value) not in ("", "없음") and not squash(value).startswith(SURNAMES):
        return R_SURNAME
    return "" if has_id_format(spec) else cut_problem(spec, value)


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
    raws = [clean("", r).strip() for r in (first, second)]      # 종류별 정리를 하지 않은 글자
    empty = value.strip() in ("", "없음") and not (kind == "flag" and cut_problem(spec, raws[0]))      # '없지 않음'은 빈 값이 아니다(결정 86)
    page = not empty and bool(occurrences(kind, value, lines or []))
    sec = False if second_failed or second is None or empty else same_value(spec, first, second)
    second_v = clean(kind, second, spec) if second else ""
    final = qwen_spacing(spec, value, second_v)      # 저장할 값. 아래 검사 중 stuck_problem만 이 값으로 본다
    cut = next((r for r in raws if cut_problem(spec, r)), "")
    if cut and not empty:
        final = cut      # 잘린 값 대신 읽은 글자 그대로: 직원이 잘린 줄 모르고 확정하지 않게(결정 82·83)
    if empty:
        reason = R_EMPTY
    elif cut:
        reason = cut_problem(spec, cut)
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
    dates = [single_date(r) for r in raws] if cut and kind == "date" else []
    cands = list(dict.fromkeys(v for v in ((final, *raws, *dates) if cut else (final, second_v if format_ok(kind, second_v, spec) else "")) if v)) if review else []
    return {"value": final, "status": "review" if review else "auto", "reason": reason,
            "checks": {"second": sec, "page": page}, "candidates": cands}


# ───────── 빈칸·칸 이름(2026-12-30 승인). 확인 필요로만 보내고, 자동 확정을 늘리지 않는다 ─────────
# 서식 표 머리에 흔한 칸 이름. 값이 이 낱말 하나뿐이면 빈칸의 옆 칸 이름을 읽은 것. '배우자'처럼 값도 되는 낱말은 넣지 않는다
COMMON_LABELS = ("성명", "이름", "주소", "용도", "차종", "생년월일", "주민등록번호", "외국인등록번호", "전화번호", "휴대전화", "휴대전화번호", "연락처",
                 "접수번호", "접수일", "접수일시", "발급일", "발급일시", "처리기간", "처리일", "등록번호", "신청인", "대리인", "신고인", "수수료", "첨부서류", "구분", "관계", "비고")
HEADER_PRINT = re.compile(r"별지\s*제?\s*\d+\s*호(\s*의\s*\d+)?\s*서식")      # 서식 맨 위 법령 줄


def _strip_label(value, label, kind):
    """값 맨 앞·뒤의 칸 이름을 뗀다. 남는 것이 없으면 그대로. 이름 칸은 띄어져 있을 때만('성명수'라는 이름이 있다)."""
    name = r"\s*".join(map(re.escape, squash(label)))
    if not name:
        return value
    sep = r"[\s:：(]+" if kind == "name" else r"[\s:：]*"
    out = re.sub(rf"^\s*{name}{sep}(?=\S)|(?<=\S){sep}{name}\s*$", "", value)
    return out.strip() or value


def tidy_printed(rows, words):
    """칸 행들 → 새 행들. words: 등록 양식의 빈 서식 인쇄 글자(양식 모름이면 빈 목록).
    ① 값이 칸 이름·법령 줄뿐 → 값을 비우고 '빈칸으로 보여요' ② 값이 서식의 인쇄 글자뿐 → 값은 두고 확인 필요 ③ 값 앞뒤의 자기 칸 이름은 뗀다."""
    labels = {squash(x) for x in (*COMMON_LABELS, *(r["label"] for r in rows))}
    printed = {squash(w) for w in words}
    out = []
    for r in rows:
        value = (r["value"] or "").strip()
        key = squash(value)
        if key and (key in labels or HEADER_PRINT.search(value)):
            out.append({**r, "value": "", "status": "review", "reason": R_BLANK, "candidates": [value]})
            continue
        stripped = _strip_label(value, r["label"], r["kind"]) if value else value
        if stripped != value:
            r = {**r, "value": stripped, "status": "review", "reason": r["reason"] or R_PRINTED, "candidates": [stripped, value]}
        elif len(key) > 1 and key in printed and r["status"] == "auto":
            r = flag_review(r, R_PRINTED)
        out.append(r)
    return out
