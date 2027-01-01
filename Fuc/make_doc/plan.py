"""문서 만들기: 표의 열과 양식의 빈칸을 짝짓고, 만들기 전에 알릴 것을 찾는다(결정 149·150)."""
import re

from Fuc.export.export import DOC_HEAD, DOC_TAIL
from Fuc.read_pipeline.read_pipeline import EXPORT_COLUMNS

MAX_DOCS = 500      # 한 번에 만드는 문서 수
_LOST_ZERO = (("전화", "휴대", "연락", "핸드폰", "팩스"), re.compile(r"(1[016789]|[2-6]\d?|70)\d{7,8}")), (("주민", "외국인등록"), re.compile(r"\d{9,12}"))
_ERROR = re.compile(r"#(N/A|REF!|VALUE!|DIV/0!|NAME\?|NUM!|NULL!)")
_SHOW = 5      # 알림에 적을 자리 수


def _same(text: str) -> str:
    return re.sub(r"\s", "", text).casefold()


def _lost_zero(name: str, value: str) -> bool:
    return any(any(w in name for w in words) and shape.fullmatch(value) for words, shape in _LOST_ZERO)


def make_plan(sheets: list[dict], slots: list[str], sheet: int = 0, header: bool | None = None, off: list[int] | None = None) -> dict:
    """header: 첫 줄이 제목인지. None이면 우리가 내보낸 엑셀이거나 첫 줄에 빈칸 이름이 있을 때만 제목으로 본다.
    off: 쓰지 않을 열 번호. None이면 우리 엑셀의 파일·문서 종류·확인 필요 칸만 뺀다.
    -> {"header", "columns": [{"index", "name", "on"}], "rows": 문서마다의 줄, "count", "map": 첫 문서의 짝, "notes": 알릴 것, "problem": 만들 수 없는 이유}"""
    if not 0 <= sheet < len(sheets):
        raise ValueError("시트를 다시 고르세요")
    found = sheets[sheet]
    lines = [(i, r) for i, r in enumerate(found["rows"]) if any(c.strip() for c in r)]
    if not lines:
        raise ValueError("파일에 값이 없어요 — 다른 파일이나 시트를 고르세요")
    head = [c.strip() for c in lines[0][1]]
    if head == list(EXPORT_COLUMNS):
        raise ValueError("칸마다 한 줄로 내보낸 엑셀이에요 — 내보내기에서 '문서당 한 줄'로 다시 저장해 넣어 주세요")
    ours = head[:2] == DOC_HEAD and head[-1] == DOC_TAIL
    if header is None:
        header = ours or bool({_same(h) for h in head} & {_same(s) for s in slots} - {""})
    if off is None:
        off = [0, 1, len(head) - 1] if ours and header else []
    body = lines[1:] if header else lines
    names = head if header else []
    width = max(len(r) for _, r in lines)
    filled = [c for c in range(width) if c < len(names) and names[c] or any(c < len(r) and r[c].strip() for _, r in body)]
    columns = [{"index": c, "name": names[c] if c < len(names) else "", "on": c not in off} for c in filled]
    picked = [c for c in columns if c["on"]]
    used = picked[:len(slots)]
    plan = {"header": header, "columns": columns, "count": len(body), "rows": [r for _, r in body], "used": [c["index"] for c in used], "slots": slots}
    first = values(plan, 0) if body else []
    plan["map"] = [{"slot": s, "column": used[i]["name"] if i < len(used) else None, "index": used[i]["index"] if i < len(used) else None,
                    "value": first[i] if first else "", "same": _same(s) == _same(used[i]["name"]) if i < len(used) and used[i]["name"] and s else None}
                   for i, s in enumerate(slots)]
    plan["problem"] = ("이 양식에는 {{빈칸}}이 없어요 — 다른 양식을 고르세요" if not slots else
                       "데이터 줄이 없어요 — 첫 줄도 값이면 '첫 줄은 제목'을 끄세요" if not body else
                       "쓸 열을 하나 이상 고르세요" if not used else
                       f"한 번에 {MAX_DOCS}장까지 만들 수 있어요 — 지금 {len(body)}줄이에요. 파일을 나눠 주세요" if len(body) > MAX_DOCS else "")
    plan["notes"] = _notes(plan, used, picked[len(slots):], found["odd"], [i for i, _ in body], len(head) - 1 if ours and header else None)
    return plan


def values(plan: dict, n: int) -> list[str]:
    """n번째 문서의 빈칸에 넣을 값들. 모자라면 비운다."""
    row = plan["rows"][n]
    got = [row[c].strip() if c < len(row) else "" for c in plan["used"]]
    return got + [""] * (len(plan["slots"]) - len(got))


def _notes(plan: dict, used: list[dict], extra: list[dict], odd: set, lines: list[int], review: int | None) -> list[dict]:
    """알릴 것 [{"kind", "text", "count", "ask": 만들기 전에 물을지}]."""
    def title(c):
        return c["name"] or f"{c['index'] + 1}번째 열"
    spots = {k: [] for k in ("mask", "review", "zero", "error", "format", "blank")}
    for n, (line, row) in enumerate(zip(lines, plan["rows"]), 1):
        left = f", {row[review]}, " if review is not None and review < len(row) else ""
        for c in used:
            value, spot = (row[c["index"]].strip() if c["index"] < len(row) else ""), f"{n}번째 문서 {title(c)}"
            if left and c["name"] and f", {c['name']}, " in left or value == "확인 필요":
                spots["review"].append(spot)
            if not value:
                spots["blank"].append(spot)
            elif "*" in value or "＊" in value:
                spots["mask"].append(spot)
            elif _ERROR.fullmatch(value):
                spots["error"].append(spot)
            elif _lost_zero(c["name"], value):
                spots["zero"].append(spot)
            elif (line, c["index"]) in odd:
                spots["format"].append(spot)
    say = {"mask": "가려진 번호(*)가 그대로 들어가요", "review": "확인 필요가 남은 값이 들어가요", "zero": "앞의 0이 빠진 것 같은 번호가 있어요",
           "error": "엑셀 오류 값이 들어가요", "format": "엑셀에 보이는 모양과 다르게 숫자만 들어가요", "blank": "값이 비어 있어 빈칸으로 남아요"}
    out = [{"kind": k, "count": len(s), "ask": k != "blank", "text": f"{say[k]} ({len(s)}칸): {', '.join(s[:_SHOW])}{' …' if len(s) > _SHOW else ''}"}
           for k, s in spots.items() if s]
    short = plan["slots"][len(used):]
    if short and used:
        out.append({"kind": "short", "count": len(short), "ask": False, "text": f"열이 모자라 빈칸 {len(short)}개는 비워 둬요: {', '.join(s or '(이름 없음)' for s in short)}"})
    if extra:
        out.append({"kind": "extra", "count": len(extra), "ask": False, "text": f"빈칸보다 많은 열 {len(extra)}개는 쓰지 않아요: {', '.join(map(title, extra))}"})
    return out
