"""엑셀 숫자 칸을 엑셀에 보이는 글자로 바꾼다: 앞의 0, 쉼표, 날짜 모양(결정 150-④).
엑셀 파일에는 숫자와 표시 형식이 따로 들어 있다: 010-1234-5678은 1012345678과 "000-0000-0000"으로 저장된다."""
import re
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_MONEY = '_-* #,##0{0}_-;\\-* #,##0{0}_-;_-* "-"_-;_-@_-'
# 파일에 형식 글자 없이 번호만 적히는 것들(한국어 엑셀 기준)
BUILTIN = {1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 9: "0%", 10: "0.00%", 11: "0.00E+00", 12: "# ?/?", 13: "# ??/??",
           14: "yyyy-mm-dd", 15: "d-mmm-yy", 16: "d-mmm", 17: "mmm-yy", 18: "h:mm AM/PM", 19: "h:mm:ss AM/PM", 20: "h:mm", 21: "h:mm:ss",
           22: "yyyy-mm-dd h:mm", 30: "mm-dd-yy", 31: 'yyyy"년" mm"월" dd"일"', 32: 'h"시" mm"분"', 33: 'h"시" mm"분" ss"초"',
           37: "#,##0;-#,##0", 38: "#,##0;-#,##0", 39: "#,##0.00;-#,##0.00", 40: "#,##0.00;-#,##0.00",
           41: _MONEY.format(""), 42: _MONEY.format("").replace("* #", '"₩"* #'), 43: _MONEY.format(".00"), 44: _MONEY.format(".00").replace("* #", '"₩"* #'),
           45: "mm:ss", 46: "[h]:mm:ss", 48: "##0.0E+0", 49: "@", 57: 'yyyy"년" mm"월" dd"일"', 58: "mm-dd"}
_TOKEN = re.compile(r'"(?P<text>[^"]*)"|\\(?P<char>.)|(?P<skip>_.|\*.)|\[\$(?P<money>[^\]-]*)[^\]]*\]|(?P<elapsed>\[(?:h+|m+|s+)\])|(?P<drop>\[[^\]]*\])'
                    r"|(?P<ampm>AM/PM|A/P)|(?P<date>y+|m+|d+|h+|s+|a{3,4})|(?P<digit>[0#?])|(?P<other>.)", re.I | re.S)
_CONDITION = re.compile(r"\[(<=|>=|<>|<|>|=)(-?[\d.]+)\]")
_WEEK, _DAY = "월화수목금토일", ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTH = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def shown(raw: str, code: str, date1904: bool = False) -> tuple[str, bool]:
    """(보이는 글자, 그대로 옮겼는지). 옮길 줄 모르는 형식이면 숫자를 그대로 주고 False."""
    try:
        number = Decimal(raw)
        if abs(number) < 10**15:      # 엑셀의 숫자는 15자리까지만 정확하다
            number = Decimal(f"{number:.15g}")
    except (InvalidOperation, ValueError):
        return raw, True      # 숫자가 아닌 글자
    plain = f"{number:f}"
    plain = plain.rstrip("0").rstrip(".") if "." in plain else plain
    section, value = _section(code or "General", number)
    found = [(m.lastgroup, m[m.lastgroup]) for m in _TOKEN.finditer(section)]
    bare = re.sub(r"\[[^\]]*\]", "", section).strip().lower()
    if bare in ("general", "g/표준", "@"):
        return plain, True
    names = {kind for kind, _ in found}
    if "elapsed" in names or "other" in names and any(k == "other" and v in "/Ee" for k, v in found) and not names & {"date"}:
        return plain, False
    try:
        if "date" in names:
            return (plain, False) if "digit" in names else (_date(found, value, date1904), True)
        return _number(found, value), True
    except (OverflowError, ValueError):      # 날짜로 쓸 수 없는 숫자
        return plain, False


def _section(code: str, n: Decimal) -> tuple[str, Decimal]:
    """형식의 "양수;음수;0" 가운데 이 숫자에 쓰는 것과 거기에 넣을 숫자."""
    parts = re.findall(r'(?:"[^"]*"|\\.|[^;"\\])+|(?<=;)(?=;|$)', code, re.S) or [code]
    rules = [_CONDITION.search(p) for p in parts]
    if any(rules):
        tests = {"<=": n.__le__, ">=": n.__ge__, "<": n.__lt__, ">": n.__gt__, "=": n.__eq__, "<>": n.__ne__}
        return next((p for p, r in zip(parts, rules) if not r or tests[r[1]](Decimal(r[2]))), parts[-1]), n
    if n < 0 and len(parts) > 1:
        return parts[1], -n
    return (parts[2] if n == 0 and len(parts) > 2 else parts[0]), n


def _literal(kind: str, text: str) -> str:
    return text if kind in ("text", "char", "money", "other") else ""


def _date(found: list, n: Decimal, date1904: bool) -> str:
    if n < 0:
        raise ValueError
    days, part = divmod(n, 1)
    start = datetime(1904, 1, 1) if date1904 else datetime(1899, 12, 31) if days < 60 else datetime(1899, 12, 30)      # 엑셀은 없는 날 1900-02-29를 센다
    at = start + timedelta(days=int(days), seconds=int((part * 86400).to_integral_value(ROUND_HALF_UP)))
    half = any(kind == "ampm" for kind, _ in found)
    units = [(i, v[0].lower()) for i, (kind, v) in enumerate(found) if kind == "date"]
    minutes = {i for k, (i, u) in enumerate(units) if u == "m" and (k and units[k - 1][1] == "h" or k + 1 < len(units) and units[k + 1][1] == "s")}
    out = []
    for i, (kind, text) in enumerate(found):
        unit, size = text[:1].lower(), len(text)
        if kind == "ampm":
            out.append(("AM", "PM")[at.hour >= 12] if size > 3 else "AP"[at.hour >= 12])
        elif kind != "date":
            out.append(_literal(kind, text))
        elif unit == "y":
            out.append(f"{at.year:04}" if size > 2 else f"{at.year % 100:02}")
        elif unit == "a":
            out.append(_WEEK[at.weekday()] + ("요일" if size == 4 else ""))
        elif unit == "d" and size > 2 or unit == "m" and size > 2:
            name = _DAY[at.weekday()] if unit == "d" else _MONTH[at.month - 1]
            out.append(name[:3] if size == 3 else name[0] if size == 5 else name)
        else:
            number = at.minute if i in minutes else {"m": at.month, "d": at.day, "h": (at.hour % 12 or 12) if half else at.hour, "s": at.second}[unit]
            out.append(f"{number:0{min(size, 2)}}")
    return "".join(out).strip()


def _number(found: list, n: Decimal) -> str:
    spots = [i for i, (kind, _) in enumerate(found) if kind == "digit"]
    if not spots:
        return ("-" if n < 0 else "") + "".join(_literal(*t) for t in found).strip()
    dot = next((i for i, t in enumerate(found) if t == ("other", ".")), len(found))
    whole, tail = [i for i in spots if i < dot], [i for i in spots if i > dot]
    commas = [i for i, t in enumerate(found) if t == ("other", ",")]
    last = whole[-1] if whole else -1
    n = n * 100 ** sum(t == ("other", "%") for t in found) / 1000 ** sum(last < i < dot for i in commas)      # 맨 뒤 쉼표는 천 단위로 줄여 보인다
    grouped = any(whole and whole[0] < i < last for i in commas)
    digits, _, rest = f"{abs(n).quantize(Decimal(1).scaleb(-len(tail)), ROUND_HALF_UP):f}".partition(".")
    left = list(digits.lstrip("0"))
    out, placed = {}, 0
    for i in reversed(whole):
        take = left if i == whole[0] else left[-1:]      # 맨 앞자리는 남은 숫자를 모두 받는다
        took = list(take) or {"0": ["0"], "?": [" "]}.get(found[i][1], [])
        left = left[:len(left) - len(take)]
        text = ""
        for c in reversed(took):
            text = c + ("," if grouped and placed and placed % 3 == 0 and c != " " else "") + text
            placed += 1
        out[i] = text
    for k, i in enumerate(tail):
        out[i] = "" if found[i][1] != "0" and not rest[k:].strip("0") else rest[k]
    body = "".join(out[i] if kind == "digit" else "" if i in commas else _literal(kind, text) for i, (kind, text) in enumerate(found)).strip()
    return ("-" if n < 0 and any(c in "123456789" for c in body) else "") + body
