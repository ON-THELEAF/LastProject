"""표 파일(CSV·TXT·엑셀) 읽기, 워드 양식의 빈칸 찾기와 채우기(문서 만들기, 결정 149).
열과 빈칸 짝짓기는 plan.py, PDF로 바꾸기는 to_pdf.py."""
import html
import io
import re
import zipfile
from pathlib import Path

from Fuc.make_doc import cells


KIND_HINT = {"date": "날짜(예: 2025-06-13)", "amount": "금액(숫자, 예: 100,000,000)", "name": "한글 이름", "number": "숫자(예: 84.97)",
             "owners": "소유자(예: 홍길동 또는 홍길동(1/2), 김민지(1/2))", "person": "이름", "choice": "정해 둔 값 중 하나",
             "flag": "'있음' 또는 '없음'", "grade": "등급·점수", "text": "글자"}


WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def read_xlsx(path):
    """xlsx 첫 시트 → 행 목록(글자)."""
    return read_sheets(path)[0]["rows"]


def read_sheets(path, as_shown=False):
    """xlsx의 모든 시트(엑셀에 보이는 순서) → [{"name", "rows"(글자)}]. openpyxl 없이: 엑셀이 저장한 공유 문자열과 이 프로그램이 쓰는 inlineStr 둘 다 읽는다.
    as_shown: 숫자 칸을 엑셀에 보이는 모양으로 읽고, 모양을 옮기지 못한 칸의 (줄, 열)을 "odd"에 담는다."""
    import xml.etree.ElementTree as ET
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            # 읽는 법 표시(<rPh>, 후리가나)는 빼고 본문 글자(<t>, <r><t>)만
            shared = ["".join((t.text or "") for t in [*si.findall(ns + "t"), *si.findall(f"{ns}r/{ns}t")])
                      for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(ns + "si")]
        rel = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        target = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
        book = [(s.get("name"), target[s.get(rel)]) for s in ET.fromstring(z.read("xl/workbook.xml")).iter(ns + "sheet")]
        look = _looks(z, ns) if as_shown else None
        out = []
        for name, t in book:
            odd = set()
            rows = _sheet_rows(ET.fromstring(z.read(t[1:] if t.startswith("/") else "xl/" + t)), ns, shared, look, odd)
            out.append({"name": name, "rows": rows, **({"odd": odd} if as_shown else {})})
        return out


def _looks(z, ns):
    """칸의 모양 번호(s)와 숫자 → (엑셀에 보이는 글자, 그대로 옮겼는지)."""
    import xml.etree.ElementTree as ET
    codes = []
    if "xl/styles.xml" in z.namelist():
        root = ET.fromstring(z.read("xl/styles.xml"))
        own = {f.get("numFmtId"): f.get("formatCode", "") for f in root.iter(ns + "numFmt")}
        codes = [own.get(x.get("numFmtId", "0")) or cells.BUILTIN.get(int(x.get("numFmtId", "0")), "General") for x in root.findall(f"{ns}cellXfs/{ns}xf")]
    pr = ET.fromstring(z.read("xl/workbook.xml")).find(ns + "workbookPr")
    date1904 = pr is not None and pr.get("date1904") in ("1", "true")

    def look(style, raw):
        return cells.shown(raw, codes[int(style)] if style and int(style) < len(codes) else "General", date1904)
    return look


def _sheet_rows(root, ns, shared, look=None, odd=None):
    rows = []
    for row in root.iter(ns + "row"):
        row_cells = {}
        for c in row.iter(ns + "c"):
            col = re.match(r"[A-Z]+", c.get("r", "A"))[0]
            idx = 0
            for ch in col:
                idx = idx * 26 + ord(ch) - 64
            v = c.find(ns + "v")
            if c.get("t") == "s":
                row_cells[idx - 1] = shared[int(v.text)] if v is not None and v.text else ""
            elif c.get("t") == "inlineStr":
                row_cells[idx - 1] = "".join(t.text or "" for t in c.iter(ns + "t"))
            else:
                text = v.text if v is not None and v.text else ""
                if look and text and c.get("t") == "b":
                    text = "TRUE" if text == "1" else "FALSE"
                elif look and text and c.get("t", "n") == "n":
                    text, same = look(c.get("s"), text)
                    if not same:
                        odd.add((len(rows), idx - 1))
                row_cells[idx - 1] = text
        rows.append([row_cells.get(i, "") for i in range(max(row_cells) + 1)] if row_cells else [])
    return rows


TXT_SEPS = ("\t", ",", ";", "|")
KV_LINE = re.compile(r"^\s*([^:：=]{1,30}?)\s*[:：=]\s*(.*?)\s*$")


def read_text_any(path):
    """UTF-8(BOM 포함)로 읽고, 안 되면 한국어 Windows 엑셀이 저장하는 CP949로 읽는다."""
    raw = Path(path).read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp949")


def read_txt_table(path):
    """txt 데이터 → 행 목록. 구분 기호(탭·쉼표·세미콜론·세로줄)는 첫 줄에 가장 많이 나오는 것으로 정한다.
    구분 기호가 없고 줄마다 '칸: 값'이면 문서 하나로 보고 [머리줄, 값 줄]로 바꾼다."""
    import csv
    lines = [L for L in read_text_any(path).splitlines() if L.strip()]
    if not lines:
        return []
    sep = max(TXT_SEPS, key=lines[0].count)
    if lines[0].count(sep) == 0 or sum(bool(KV_LINE.match(L)) for L in lines) * 2 > len(lines):   # '보증금: 100,000,000' 같은 줄
        pairs = [KV_LINE.match(L) for L in lines]
        pairs = [(m[1], m[2]) for m in pairs if m]
        return [[k for k, _ in pairs], [v for _, v in pairs]] if pairs else []
    return list(csv.reader(lines, delimiter=sep))


def read_table(path):
    import csv
    suffix = Path(path).suffix.lower()
    if suffix == ".xlsx":
        return read_xlsx(path)
    if suffix == ".txt":
        return read_txt_table(path)
    return list(csv.reader(io.StringIO(read_text_any(path), newline="")))


DATA_TYPES = (".csv", ".xlsx", ".txt")


def read_data(path):
    """문서 만들기의 데이터 파일 → [{"name", "rows"(글자), "odd"}]. 엑셀은 시트마다, 나머지는 하나."""
    import csv
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in DATA_TYPES:
        raise ValueError(f"CSV·XLSX·TXT 파일만 넣을 수 있어요 — {path.name}")
    try:
        if suffix == ".xlsx":
            return read_sheets(path, as_shown=True)
        if suffix == ".txt":
            return [{"name": "", "rows": read_txt_table(path), "odd": set()}]
        text = read_text_any(path)
        first = text.lstrip().split("\n", 1)[0]
        sep = max((",", "\t", ";", "|"), key=first.count)
        return [{"name": "", "rows": list(csv.reader(io.StringIO(text, newline=""), delimiter=sep)), "odd": set()}]
    except (OSError, KeyError, IndexError, UnicodeDecodeError, SyntaxError, csv.Error, zipfile.BadZipFile, NotImplementedError, RuntimeError) as err:      # SyntaxError: XML 오류, RuntimeError: 암호가 걸린 압축
        raise ValueError(f"데이터 파일을 읽을 수 없어요 — {path.name}. 엑셀에서 다시 저장한 뒤 넣어 주세요") from err


SLOT = r"\{\{\s*(.*?)\s*\}\}"            # 양식의 빈칸 {{칸 이름}} ({{}}처럼 비워도 됨)
SLOT_PART = r"word/(document|header\d*|footer\d*)\.xml"
# Word는 글상자를 새 모양(Choice)과 옛 모양(Fallback)으로 두 번 저장한다. 옛 모양은 건너뛴다
_OLD_SHAPE = r"<mc:Fallback(?:\s[^>]*)?>.*?</mc:Fallback>"      # shortcut: 글상자 안의 글상자는 나누지 못한다, 그런 양식이 나오면 겹침을 센다
_PIECE = re.compile(_OLD_SHAPE + r"|<w:p(?:\s[^>]*)?>|</w:p>|(<w:t(?:\s[^>]*)?(?<!/)>)([^<]*)</w:t>", re.S)


def _paragraphs(xml):
    """문단마다 글자 조각 [(시작, 끝, 글자)]. Word는 한 낱말도 여러 조각으로 나눠 저장하므로 빈칸은 문단 단위로 찾는다."""
    out, open_ones = [], []
    for m in _PIECE.finditer(xml):
        if m[1]:
            if open_ones:
                open_ones[-1].append((m.start(), m.end(), html.unescape(m[2])))
        elif m[0] == "</w:p>":
            if open_ones:
                open_ones.pop()
        elif m[0].startswith("<w:p") and not m[0].endswith("/>"):
            out.append([])
            open_ones.append(out[-1])      # 글상자의 문단은 바깥 문단 안에 들어 있다
    return out


def _parts(template):
    """빈칸이 있을 수 있는 부분(본문·머리글·바닥글)의 (이름, XML)."""
    with zipfile.ZipFile(template) as z:
        z.getinfo("word/document.xml")
        return [(i.filename, z.read(i).decode("utf-8")) for i in z.infolist() if re.fullmatch(SLOT_PART, i.filename)]


def template_slots(template):
    """양식 docx의 빈칸 이름들을 fill이 채우는 순서대로."""
    return [s for _, xml in _parts(template) for p in _paragraphs(xml) for s in re.findall(SLOT, "".join(t for *_, t in p))]


def _xml_text(s):
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", s)     # 엑셀에서 붙여 넣은 값의 \x0b 등은 워드 파일을 깨뜨린다
    return html.escape(s, quote=False)


def _value_xml(s):
    return _xml_text(s.replace("\r\n", "\n").replace("\r", "\n")).replace("\n", '</w:t><w:br/><w:t xml:space="preserve">')


def _pieces(paragraph, take):
    """문단의 조각마다 [(글자, 몇 번째 빈칸의 값인지 또는 None)]. 값은 {{가 시작한 조각에 들어가 그 조각의 글자 모양을 따른다."""
    text = "".join(t for *_, t in paragraph)
    slots = [(m.start(), m.end(), *take()) for m in re.finditer(SLOT, text)]
    at, out = 0, []
    for *_, piece in paragraph:
        end, pos, new = at + len(piece), at, []
        for start, stop, value, n in slots:
            if start < end and stop > at:
                new += [(text[pos:start], None)] if start > pos else []
                new += [(value, n)] if start >= at else []
                pos = min(stop, end)
        out.append(new + ([(text[pos:end], None)] if pos < end else []))
        at = end
    return out, bool(slots)


def _taker(values):
    """빈칸을 만날 때마다 다음 (값, 번호). 값이 모자라면 비운다."""
    left = iter(enumerate(values))

    def take():
        n, value = next(left, (None, ""))
        return value, n
    return take


def fill(template, values):
    """양식(내용)의 빈칸을 values 순서대로 채운 docx의 내용. 빈칸이 아닌 글자와 글꼴, 표 모양은 그대로 둔다."""
    take, new = _taker(values), {}
    for name, xml in _parts(io.BytesIO(template)):
        edits = []
        for paragraph in _paragraphs(xml):
            pieces, changed = _pieces(paragraph, take)
            if changed:
                edits += [(s, e, "".join(_xml_text(t) if n is None else _value_xml(t) for t, n in piece)) for (s, e, _), piece in zip(paragraph, pieces)]
        for start, end, text in sorted(edits, reverse=True):
            xml = f'{xml[:start]}<w:t xml:space="preserve">{text}</w:t>{xml[end:]}'
        # 빈칸이 남은 옛 모양은 뺀다: 지금 Word는 새 모양만 쓴다
        new[name] = re.sub(_OLD_SHAPE, lambda m: "" if "{" in m[0] else m[0], xml, flags=re.S)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(template)) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, new[item.filename].encode("utf-8") if item.filename in new else zin.read(item))
    return out.getvalue()


def preview(template, values):
    """채운 문서의 글자만: 문단마다 [[글자, 몇 번째 빈칸의 값인지 또는 None]].
    shortcut: 글자만 보여 준다(표·그림 모양은 없음). 모양까지 필요하면 Word로 PDF를 만들어 그린다."""
    take, out = _taker(values), []
    for _, xml in _parts(io.BytesIO(template)):
        for paragraph in _paragraphs(xml):
            merged = []
            for text, n in (t for piece in _pieces(paragraph, take)[0] for t in piece):
                if merged and n is None and merged[-1][1] is None:
                    merged[-1][0] += text
                elif text or n is not None:
                    merged.append([text, n])
            if any(n is not None or t.strip() for t, n in merged):
                out.append(merged)
    return out


# 함수 안에서만 쓰는 다른 기능의 이름: 맨 아래에서 불러온다(서로 부르는 기능끼리 순환해도 됨)
