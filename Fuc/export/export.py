"""판별 화면의 값 검사·판정·내보내기(xlsx·csv·txt). JSON은 문서를 읽을 때 이미 저장되므로 내보내지 않고 위치만 알려 준다. HTML 판별 화면의 JS(parseValue·decide·toRows·toXlsx)와 같은 규칙.

판정 함수는 원본 dict를 바꾸지 않고 새 dict를 돌려준다(화면이 되돌리기·다시 그리기를 쉽게).
정규식은 re.ASCII: JS의 \\d처럼 0-9만 숫자로 본다(전각 숫자 거부).
"""
import io
import os
import re
import zipfile
from datetime import date, datetime
from pathlib import Path

import bridgedocs as bd
from Fuc.hallucination_check.verify import cut_problem, format_problem, has_id_format, stuck_problem
from Fuc.redact.redact import DEFAULT_MASK, mask_value

FORMATS = ("xlsx", "csv", "txt")


def parse_value(kind: str, s: str) -> tuple[str | None, str]:
    """사용자가 직접 입력한 값 → (정리된 값, 오류 문구). 오류가 없으면 문구는 ""."""
    s = (s or "").strip()
    if not s:
        return None, "값이 비어 있어요"
    if kind == "date":
        m = re.search(r"(\d{4})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})", s, re.ASCII)
        if not m:
            return None, "날짜는 2025-06-13처럼 연-월-일로 입력"
        try:
            d = date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None, "없는 날짜"
        if cut_problem({"kind": kind}, s):
            return None, "날짜 하나만 입력(예: 2025-06-13)"
        return d.isoformat(), ""
    if kind == "amount":
        return (re.search(r"[\d,]+", s, re.ASCII)[0], "") if re.fullmatch(r"\d[\d,]*\s*원?", s, re.ASCII) else (None, "금액은 숫자로 입력(쉼표 가능, 예: 100,000,000)")
    if kind == "flag":
        return (None, "'있음' 또는 '없음'으로 입력") if cut_problem({"kind": kind}, s) else ("있음" if "있" in s else "없음", "")
    if kind == "name":
        return (s, "") if len(re.findall(r"[가-힣]", s)) >= 2 else (None, "이름은 한글 2자 이상")
    if kind == "number":
        return (re.search(r"[\d.]+", s, re.ASCII)[0], "") if re.fullmatch(r"\d+(\.\d+)?\s*(㎡|점)?", s, re.ASCII) else (None, "숫자로 입력(예: 84.97)")
    return s, ""


def value_problem(field: dict, value: str) -> str:
    """직원이 직접 봐야 하는 값이면 그 이유(빈 값·형식 오류·이름과 주소 검사·입력 형식), 아니면 ""(결정 72·77·84)."""
    if (value or "").strip() in ("", "없음"):
        return "값이 비어 있어요"
    return ((format_problem(field, value) or stuck_problem(field, value)).replace(" — 확인하세요", "")
            or ("" if has_id_format(field) else parse_value(field["kind"], value)[1]))


ACTIONS = {"confirmed": "승인", "edited": "수정"}


def decide(field: dict, value: str, status: str, as_written: bool = False, action: str = "") -> dict:
    """칸 판정. 처음 읽은 값(read_value)과 되돌릴 값(orig)은 처음 한 번만, 변경 기록(history)은 판정할 때마다 쌓는다(FEAT-037).
    value_problem이 있는 값은 직원이 '문서에 이렇게 적혀 있음'(as_written)을 고른 경우에만 확정한다.
    shortcut: 기록에 사용자가 없다, 로그인(FEAT-034)이 들어가면 넣는다."""
    problem = value_problem(field, value)
    if problem and not as_written:
        raise ValueError(f"{problem} — 문서와 같으면 [문서에 이렇게 적혀 있음]을 고르세요")
    entry = {"at": datetime.now().isoformat(timespec="seconds"), "action": action or ACTIONS.get(status, status),
             "before": field["value"], "after": value, **({"as_written": True, "problem": problem} if as_written else {})}
    return {"read_value": field["value"], "orig": {"value": field["value"], "status": field["status"]},
            **field, "value": value, "status": status, "history": [*field.get("history", []), entry]}


def decide_all(doc: dict) -> dict:
    """[전체 확정]: 확인 필요 칸을 보이는 값 그대로 확정한 새 문서. value_problem이 있는 칸은 확인 필요로 남긴다(결정 72·77).
    제목이 등록 양식과 다른 문서는 직원이 양식이 맞다고 고른 뒤에만(form_ok, 결정 137)."""
    if (doc.get("form_match") or {}).get("title", "same") != "same" and not doc.get("form_ok"):
        raise ValueError("이 양식이 맞는지 먼저 고르세요")
    return {**doc, "fields": [decide(f, f["value"], "confirmed", action="전체 확정")
                              if f["status"] == "review" and not value_problem(f, f["value"]) else f for f in doc["fields"]]}


def undo(field: dict) -> dict:
    if "orig" not in field:
        return dict(field)
    rest = {k: v for k, v in field.items() if k not in ("orig", "read_value")}
    return {**rest, **field["orig"]}


def review_left(docs: list[dict]) -> int:
    return sum(f["status"] == "review" for d in docs for f in d["fields"])


SHAPES = ("doc", "field")      # 문서당 한 줄(기본) · 칸당 한 줄 (결정 88)
DOC_HEAD, DOC_TAIL = ["파일", "문서 종류"], "확인 필요 칸"
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
SHEET_MAX = 31                 # 엑셀 시트 이름 제한(UTF-16 글자 수)


def _unique(names: list[str], taken: list[str] = (), limit: int = 0) -> list[str]:
    """겹치는 이름 뒤에 " (2)"를 붙인다(엑셀 시트처럼 대소문자는 같은 글자로 봄). limit: 최대 길이."""
    def cut(name, size):
        return name.encode("utf-16-le")[:2 * size].decode("utf-16-le", "ignore") if limit else name
    used, out = {t.casefold() for t in taken}, []
    for name in names:
        new, n = cut(name, limit), 1
        while new.casefold() in used:
            n += 1
            new = cut(name, limit - len(f" ({n})")) + f" ({n})"
        used.add(new.casefold())
        out.append(new)
    return out


def sheet_names(names: list[str]) -> list[str]:
    """양식 이름 → 엑셀이 받는 시트 이름(금지 글자·31자·겹침·예약된 이름 History)."""
    clean = [re.sub(r"[\\/*?:\[\]\x00-\x1f]", " ", n).strip("' ") or "문서" for n in names]
    # 31자에서 자른 끝이 따옴표나 빈칸이면 엑셀이 받지 않는다
    return _unique([c.encode("utf-16-le")[:2 * SHEET_MAX].decode("utf-16-le", "ignore").strip("' ") for c in clean], ["History"], SHEET_MAX)


def _groups(docs: list[dict]) -> list[list[dict]]:
    """시트 하나에 들어갈 문서끼리. 양식 모름 문서는 이름이 등록 양식과 같아도 따로."""
    out = {}
    for d in docs:
        out.setdefault((bool(d.get("new_type")), d.get("doc_name") or ""), []).append(d)
    return list(out.values())


def _cells(doc: dict) -> dict:
    """{(칸 이름, key, 몇 번째): 칸}. 옛 양식은 같은 칸 이름이 두 번 나올 수 있다."""
    out = {}
    for f in doc["fields"]:
        n = 0
        while (f["label"], f.get("key"), n) in out:
            n += 1
        out[f["label"], f.get("key"), n] = f
    return out


def _columns(docs: list[dict]) -> list[tuple]:
    """같은 양식 문서들에서 나온 칸 전부, 양식의 칸 순서로. 양식에 없는 칸은 그 문서에서 앞에 있던 칸 뒤에 넣는다."""
    form = {} if docs[0].get("new_type") else bd.custom_forms().get(docs[0].get("doc_name")) or {}
    order, used = [(label, label, 0) for label in form.get("fields", {})], set()
    for d in docs:
        at = 0
        for c in _cells(d):
            used.add(c)
            if c in order:
                at = order.index(c) + 1
            else:
                order.insert(at, c)
                at += 1
    return [c for c in order if c in used]


def _doc_rows(docs: list[dict], mask: dict) -> list[list]:
    """문서당 한 줄. 상태 열이 없으므로 아직 확인하지 않은 칸 이름을 맨 뒤에 적는다."""
    cols = list(dict.fromkeys(c for ds in _groups(docs) for c in _columns(ds)))
    names = _unique([label for label, _, _ in cols], [*DOC_HEAD, DOC_TAIL])
    rows = [[*DOC_HEAD, *names, DOC_TAIL]]
    for d in docs:
        cells = _cells(d)
        rows.append([", ".join(d.get("source") or []), d.get("doc_name") or "",
                     *(mask_value(cells[c], mask) if c in cells else "" for c in cols),
                     ", ".join(n for n, c in zip(names, cols) if c in cells and cells[c]["status"] == "review")])
    return rows


def _field_rows(docs: list[dict], mask: dict) -> list[list]:
    """칸당 한 줄."""
    return [list(bd.EXPORT_COLUMNS)] + [
        [", ".join(d.get("source") or []), d.get("doc_name") or "", f["label"], mask_value(f, mask),
         bd.STATUS_LABEL.get(f["status"], f["status"]), f.get("reason"), f.get("page")] for d in docs for f in d["fields"]]


def _table(docs: list[dict], shape: str, mask: dict | None) -> list[list]:
    if shape not in SHAPES:
        raise ValueError(f"모르는 표 모양 — {shape}")
    rows = (_doc_rows if shape == "doc" else _field_rows)(docs, DEFAULT_MASK if mask is None else mask)
    return [[CONTROL.sub("", v) if isinstance(v, str) else v for v in r] for r in rows]     # 엑셀에 못 넣는 글자는 화면 표에서도 뺀다


def export_sheets(docs: list[dict], shape: str = "doc", mask: dict | None = None) -> list[dict]:
    """엑셀에 들어갈 시트들 [{"name", "rows"(머리줄 포함)}], 양식마다 하나(결정 88). 화면의 표도 이것을 쓴다(결정 73).
    mask: 개인정보 가리기 옵션(FEAT-040)."""
    groups = _groups(docs)
    return [{"name": n, "rows": _table(ds, shape, mask)} for n, ds in zip(sheet_names([ds[0].get("doc_name") or "" for ds in groups]), groups)]


def write_csv(rows: list[list], path: Path) -> None:
    def q(v):
        v = "" if v is None else str(v)
        return '"' + v.replace('"', '""') + '"' if re.search(r'[",\r\n]', v) else v
    Path(path).write_text("﻿" + "\r\n".join(",".join(map(q, r)) for r in rows), encoding="utf-8", newline="")  # BOM: 엑셀에서 한글이 안 깨짐


def _x(s) -> str:
    s = CONTROL.sub("", str(s))
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _col(i: int) -> str:
    """열 번호(0부터) → 엑셀 열 이름(A, Z, AA…)."""
    return (_col(i // 26 - 1) if i >= 26 else "") + chr(65 + i % 26)


def xlsx_bytes(sheets: list[dict]) -> bytes:
    """엑셀 파일의 내용. 디스크에 쓰지 않는다(결정 89)."""
    out = io.BytesIO()
    write_xlsx(sheets, out)
    return out.getvalue()


def write_xlsx(sheets: list[dict], path: Path | io.BytesIO) -> None:
    """sheets: [{"name", "rows"}]. 글자는 글자 칸으로 저장해 번호의 앞자리 0이 남는다."""
    def cell(v, i, r):
        ref = f"{_col(i)}{r}"
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return f'<c r="{ref}"><v>{v}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{_x("" if v is None else v)}</t></is></c>'

    def body(rows):
        return "".join(f'<row r="{ri}">' + "".join(cell(v, i, ri) for i, v in enumerate(row)) + "</row>" for ri, row in enumerate(rows, 1))
    X = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    M = "http://schemas.openxmlformats.org/"
    R = M + "officeDocument/2006/relationships"
    nums = range(1, len(sheets) + 1)
    parts = {
        "[Content_Types].xml": f'{X}<Types xmlns="{M}package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' + "".join(f'<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for n in nums) + "</Types>",
        "_rels/.rels": f'{X}<Relationships xmlns="{M}package/2006/relationships"><Relationship Id="rId1" Type="{R}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'{X}<workbook xmlns="{M}spreadsheetml/2006/main" xmlns:r="{R}"><sheets>' + "".join(f'<sheet name="{_x(s["name"])}" sheetId="{n}" r:id="rId{n}"/>' for n, s in zip(nums, sheets)) + "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": f'{X}<Relationships xmlns="{M}package/2006/relationships">' + "".join(f'<Relationship Id="rId{n}" Type="{R}/worksheet" Target="worksheets/sheet{n}.xml"/>' for n in nums) + "</Relationships>",
        **{f"xl/worksheets/sheet{n}.xml": f'{X}<worksheet xmlns="{M}spreadsheetml/2006/main"><sheetData>{body(s["rows"])}</sheetData></worksheet>' for n, s in zip(nums, sheets)},
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text)


TXT_SEPS = {"탭": "\t", "쉼표": ",", "세미콜론": ";", "세로줄": "|"}


def write_txt(rows: list[list], path: Path, sep: str = "\t") -> None:
    """구분 기호(기본 탭)로 나눈 글자 파일(메모장·엑셀에서 열림). 값 안의 구분 기호·줄바꿈은 빈칸으로 바꾼다."""
    def c(v):
        return re.sub("[" + re.escape(sep) + r"\r\n]+", " ", "" if v is None else str(v))
    Path(path).write_text("\ufeff" + "\r\n".join(sep.join(map(c, r)) for r in rows), encoding="utf-8", newline="")


def read_rows(path: Path, sep: str = "\t") -> list[list[str]]:
    """내보낸 파일(xlsx는 첫 시트·csv·txt) → 행 목록(글자). txt는 sep으로 나눈다."""
    path = Path(path)
    if path.suffix.lower() == ".txt":
        return [line.split(sep) for line in path.read_text(encoding="utf-8-sig").splitlines()]
    return bd.read_table(path)


def json_folders(docs: list[dict]) -> list[str]:
    """문서를 읽을 때 저장한 JSON이 있는 폴더들(화면이 'JSON은 여기 있어요'로 보여 줌)."""
    return sorted({str(Path(d["json_path"]).parent) for d in docs if d.get("json_path")})


def _appended(path: Path, sheets: list[dict], sep: str = "\t") -> list[dict]:
    """기존 파일의 시트들에 새 줄(머리줄 빼고)을 더한 것. 문서 종류나 열이 다르면 ValueError(파일은 그대로)."""
    if not path.exists():
        raise ValueError(f"이어 붙일 파일이 없어요 — {path.name}")
    try:
        old = bd.read_sheets(path) if path.suffix.lower() == ".xlsx" else [{"name": "", "rows": read_rows(path, sep)}]
    except (OSError, ValueError, zipfile.BadZipFile, LookupError, SyntaxError) as err:      # SyntaxError: 깨진 XML
        raise ValueError(f"{path.name} 를 읽을 수 없어요 — 이 프로그램으로 내보낸 파일인지 확인하세요 ({err})") from err
    other = [s["name"] for s in old if not s["rows"] or s["rows"][0][:2] != DOC_HEAD]
    differs = f"{path.name} 는 열이 달라 이어 붙일 수 없어요 — 예전 모양이거나 표 모양·고른 칸이 다른 파일이에요. 새 파일로 저장하세요"
    if len(other) == len(old):
        raise ValueError(differs)
    if other:       # 통째로 다시 쓰므로 직원이 더한 시트의 수식·서식이 사라진다
        raise ValueError(f"{path.name} 에는 이 프로그램이 만들지 않은 시트({', '.join(other)})가 있어 이어 붙일 수 없어요 — 새 파일로 저장하세요")

    def types(rows):
        return {r[1] for r in rows[1:] if len(r) > 1}
    for new in sheets:
        same = [s for s in old if types(new["rows"]) <= types(s["rows"])]
        if not same:
            had = sorted(set().union(*(types(s["rows"]) for s in old)))
            raise ValueError(f"{path.name} 에는 다른 문서 종류({', '.join(had)})가 들어 있어요 — 같은 종류 파일에만 이어 붙일 수 있어요")
        hit = next((s for s in same if s["rows"][0] == new["rows"][0]), None)
        if hit is None:
            raise ValueError(differs)
        old = [{**s, "rows": s["rows"] + new["rows"][1:]} if s is hit else s for s in old]
    return old


def export_files(docs: list[dict], kinds: list[str], path_stem: Path, append: bool = False, sep: str = "\t",
                 force: bool = False, only: list[str] | None = None, mask: dict | None = None, shape: str = "doc") -> list[Path]:
    """고른 형식마다 파일 하나. append=True면 같은 이름의 기존 파일 뒤에 이어 붙인다(임시 파일에 먼저 쓰고 성공하면 바꿔치기).
    확인 필요 칸이 남았거나(force=True면 사용자가 승인한 것으로 보고 내보냄), 형식을 안 고르거나, JSON을 고르면
    ValueError(화면에 그대로 보여 줄 한국어). only: 이 칸 이름들만 내보낸다. sep: TXT 구분 기호.
    mask: 개인정보 가리기 옵션 {"rrn","phone","account"}(없으면 주민·외국인등록번호만: 뒷자리, 정확한 모양이 아니면 값 전체. SPEC-018).
    shape: "doc" 문서당 한 줄 · "field" 칸당 한 줄. xlsx는 양식마다 시트, csv·txt는 한 표(결정 88)."""
    if "json" in kinds:
        where = ", ".join(json_folders(docs)) or "문서 읽기 결과 폴더"
        raise ValueError(f"JSON은 문서를 읽을 때 이미 저장돼 있어요 — {where}")
    kinds = [k for k in FORMATS if k in kinds]
    if not kinds:
        raise ValueError("형식을 하나 이상 고르세요")
    left = review_left(docs)
    if left and not force:
        raise ValueError(f"남은 확인 {left}칸 — 다 끝내야 내보낼 수 있어요")
    if only is not None:
        keep = set(only)
        docs = [{**d, "fields": [f for f in d["fields"] if f["label"] in keep]} for d in docs]
        if not any(d["fields"] for d in docs):
            raise ValueError("내보낼 칸을 하나 이상 고르세요")
    path_stem = Path(path_stem)
    name = re.sub(r"\.(xlsx|csv|txt|json)$", "", path_stem.name, flags=re.I)     # 저장 창이 붙인 확장자는 뗀다
    name = re.sub(r'[\\/:*?"<>|]', "", name).strip(" .") or "확정"
    if name.upper().split(".")[0] in bd.WIN_RESERVED:
        name = "_" + name
    tables = {k: export_sheets(docs, shape, mask) if k == "xlsx" else [{"name": "", "rows": _table(docs, shape, mask)}] for k in kinds}
    targets = {k: path_stem.parent / f"{name}.{k}" for k in kinds}
    content = {k: _appended(t, tables[k], sep) if append else tables[k] for k, t in targets.items()}     # 다 확인한 뒤에 쓴다(일부만 쓰지 않게)
    writers = {"xlsx": write_xlsx, "csv": lambda t, p: write_csv(t[0]["rows"], p), "txt": lambda t, p: write_txt(t[0]["rows"], p, sep)}
    out, target = [], path_stem.parent
    try:
        target.mkdir(parents=True, exist_ok=True)
        for k in kinds:
            target = targets[k]
            tmp = target.with_name(target.name + ".tmp")     # 쓰다 실패해도 원래 파일은 그대로
            try:
                writers[k](content[k], tmp)
                os.replace(tmp, target)
            finally:
                tmp.unlink(missing_ok=True)
            out.append(target)
    except OSError as err:
        raise ValueError(f"{target.name} 를 저장할 수 없음 — 엑셀 등에서 열려 있으면 닫고 다시 시도하세요 ({err.strerror or err})") from err
    return out
