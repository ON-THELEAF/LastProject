"""문서 검증 중 값을 밖으로 보내지 않는 검사(결정 155): 주민등록번호와 생년월일, 날짜 순서, PDF 전자서명, QR에 적힌 주소.
진짜인지 가짜인지 판정하지 않는다. 확인 필요가 남은 칸은 잘못 읽은 값일 수 있어 보지 않는다."""
import hashlib
import re
from collections import Counter
from datetime import date

import cv2
import pymupdf

WARN, OK, UNKNOWN = "확인할 점 있음", "찾은 문제 없음", "확인할 수 없음"
CENTURY = {**dict.fromkeys("1256", 1900), **dict.fromkeys("3478", 2000), **dict.fromkeys("90", 1800)}      # 뒷자리 첫 숫자(5~8은 외국인)
# 앞의 날이 뒤의 날보다 늦을 수 없는 짝. 뜻이 분명한 것만 둔다
PAIRS = (("시작일", "종료일"), ("개시일", "종료일"), ("입사일", "퇴사일"), ("입학일", "졸업일"), ("입원일", "퇴원일"), ("개업일", "폐업일"), ("발급일", "만료일"))
ISSUED = (("신청일", "발급일"), ("접수일", "발급일"))      # 증명서에서만. 재발급 신청서의 발급일은 옛 증서의 것이다
CERTIFICATE = re.compile(r"(증명서|확인서|등본|초본|증)$")
DPI = 100
DIGESTS = {20: hashlib.sha1, 32: hashlib.sha256, 48: hashlib.sha384, 64: hashlib.sha512}
MESSAGE_DIGEST = bytes.fromhex("06092a864886f70d01090431")      # CMS messageDigest 속성의 이름표


def _result(name: str, found: list[tuple[str, str]], none: str) -> dict:
    """짝마다의 (상태, 근거) → 검사 하나의 결과. 하나라도 확인할 점이 있으면 그것이 먼저다."""
    states = [s for s, _ in found]
    state = next((s for s in (WARN, UNKNOWN, OK) if s in states), UNKNOWN)
    return {"name": name, "state": state, "lines": [line for s, line in sorted(found, key=lambda x: x[0] != WARN)] or [none]}


def squash(label) -> str:
    return "".join(str(label or "").split())


def _day(text) -> date | None:
    try:
        return date.fromisoformat(str(text or "").strip())
    except ValueError:
        return None


def _usable(*fields: dict) -> str:
    """검사에 쓸 수 없는 이유. 쓸 수 있으면 ""."""
    left = [f["label"] for f in fields if f["status"] == "review"]
    return f"{', '.join(left)} 칸이 아직 확인 필요예요. 먼저 확인하세요." if left else ""


def _by_ending(fields: list[dict], ending: str) -> dict[str, dict]:
    """칸 이름이 ending으로 끝나는 칸들 {앞부분(누구의 것인지): 칸}. 앞부분이 같은 칸이 둘 이상이면 어느 줄의 것인지 몰라 뺀다."""
    found = [(m[1], f) for f in fields if (m := re.fullmatch(rf"(.*?)(?:{ending})", squash(f["label"])))]
    count = Counter(who for who, _ in found)
    return {who: f for who, f in found if count[who] == 1}


def rrn_birth(fields: list[dict]) -> dict:
    found, births = [], _by_ending(fields, "생년월일")
    for who, f in _by_ending(fields, "주민등록번호|외국인등록번호|주민번호").items():
        if who not in births:
            continue
        other = births[who]
        m, day = re.fullmatch(r"(\d{6})\s*-?\s*([\d*]).*", str(f["value"] or "").strip(), re.ASCII), _day(other["value"])
        if why := _usable(f, other):
            found.append((UNKNOWN, why))
        elif not m or not day:
            found.append((UNKNOWN, f"{f['label']}나 {other['label']} 칸이 비었거나 형식이 달라 견줄 수 없어요."))
        else:
            century = CENTURY.get(m[2])
            same = m[1] == day.strftime("%y%m%d") and century in (None, day.year // 100 * 100)
            found.append((OK, f"{f['label']} 앞자리와 {other['label']} 칸이 같아요.") if same else (
                WARN, f"{other['label']} 칸은 {day}인데 {f['label']} 앞자리는 {m[1]}-{m[2]}이에요. 실제 생일과 등록된 생일이 다른 사람도 있어요."))
    return _result("주민등록번호 앞자리와 생년월일", found, "같은 사람의 주민등록번호와 생년월일이 함께 적힌 칸이 없어요.")


def date_order(fields: list[dict], doc_name: str) -> dict:
    days = [{**f, "label": re.sub(r"(연월일|일자)$", "일", squash(f["label"])), "shown": f["label"]} for f in fields]
    found = []
    for first, second in PAIRS + (ISSUED if CERTIFICATE.search(squash(doc_name)) else ()):
        ends = _by_ending(days, second)
        for who, a in _by_ending(days, first).items():
            b = ends.get(who)
            if not b:
                continue
            names, x, y = (a["shown"], b["shown"]), _day(a["value"]), _day(b["value"])
            if why := _usable({**a, "label": names[0]}, {**b, "label": names[1]}):
                found.append((UNKNOWN, why))
            elif not x or not y:
                found.append((UNKNOWN, f"{names[0]}이나 {names[1]} 칸이 비었거나 형식이 달라 견줄 수 없어요."))
            elif x > y:
                found.append((WARN, f"{names[1]}({y})이 {names[0]}({x})보다 빨라요."))
            else:
                found.append((OK, f"{names[0]}({x})과 {names[1]}({y})의 순서가 맞아요."))
    return _result("날짜 순서", found, "순서를 견줄 수 있는 날짜 짝이 없어요.")


def _looks(data: bytes, hide: dict[int, list] = {}) -> list[bytes]:
    """쪽마다 보이는 그림. hide: 쪽마다 비워 둘 자리(서명 도장)."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        out = []
        for i, page in enumerate(doc):
            pix = page.get_pixmap(dpi=DPI)
            for rect in hide.get(i, ()):
                pix.set_rect((rect * (DPI / 72)).irect, (255, 255, 255))
            out.append(hashlib.sha256(pix.samples).digest())
        return out


def _stamps(data: bytes) -> dict[int, list]:
    """쪽마다 서명 칸의 자리."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return {i: [w.rect + (-1, -1, 1, 1) for w in page.widgets() if w.field_type == pymupdf.PDF_WIDGET_TYPE_SIGNATURE] for i, page in enumerate(doc)}


def _changed(data: bytes, ends: list[int], hide: dict[int, list]) -> set[int]:
    """서명한 때마다의 모습과 지금 모습이 다른 쪽 번호."""
    now, out = _looks(data, hide), set()
    for end in ends:
        then = _looks(data[:end], hide)
        out |= {i + 1 for i in range(max(len(then), len(now))) if then[i:i + 1] != now[i:i + 1]}
    return out


def _signatures(data: bytes) -> list[tuple[int, bool | None]]:
    """서명마다 (서명한 부분의 끝, 서명할 때의 내용 그대로인지. 모르면 None)."""
    out = []
    for m in re.finditer(rb"/ByteRange\s*\[\s*0\s+(\d+)\s+(\d+)\s+(\d+)\s*\]", data):
        b, c, d = map(int, m.groups())
        if not 0 < b < c <= c + d <= len(data):
            continue
        around = data[data.rfind(b" obj", 0, b):b] + data[c:max(c, data.find(b"endobj", c))]
        try:
            cms = bytes.fromhex(data[b:c].strip(b"<> \r\n").decode("ascii"))
        except ValueError:
            continue
        same = None
        at = cms.find(MESSAGE_DIGEST)
        if at >= 0 and re.search(rb"/SubFilter\s*/(adbe\.pkcs7\.detached|ETSI\.CAdES\.detached)", around):
            size = cms[at + len(MESSAGE_DIGEST) + 2]      # 31 <길이> 04 <길이> <요약값>
            kept = cms[at + len(MESSAGE_DIGEST) + 3:][:size]
            if size in DIGESTS:
                same = DIGESTS[size](data[:b] + data[c:c + d]).digest() == kept
        out.append((c + d, same))
    return sorted(out, key=lambda x: x[0])


def signature(data: bytes) -> dict:
    """서명한 부분이 그대로인지, 서명 뒤에 보이는 내용이 바뀌었는지. 서명 뒤에 덧붙었다는 것만으로는 의심하지 않는다:
    두 번째 서명이나 유효성 자료는 멀쩡한 문서에도 붙는다.
    shortcut: 누가 서명했는지(인증서)는 보지 않는다, 필요하면 pyHanko 같은 검증 도구를 넣는다."""
    name = "PDF 전자서명"
    if not data.startswith(b"%PDF"):
        return _result(name, [], "PDF 파일이 아니라 볼 수 없어요. 종이를 스캔한 문서에는 전자서명이 남지 않아요.")
    try:
        signed = _signatures(data)
        if not signed:
            return _result(name, [], "이 PDF에는 전자서명이 없어요. 서명이 없다고 문제가 있다는 뜻은 아니에요.")
        ends = [end for end, _ in signed if end < len(data)]
        changed = _changed(data, ends, {})
        beyond = _changed(data, ends, _stamps(data)) if changed else set()
    except Exception:      # 깨진 PDF: pymupdf는 여러 종류의 예외를 낸다
        return _result(name, [], "PDF의 서명을 읽지 못했어요.")
    found = []
    if beyond:
        found.append((WARN, f"서명한 뒤에 보이는 내용이 바뀌었어요: {', '.join(f'{n}쪽' for n in sorted(beyond))}"))
    if any(same is False for _, same in signed):
        found.append((WARN, "서명한 부분의 내용이 서명할 때와 달라요."))
    if not found and changed:
        found.append((UNKNOWN, "앞의 서명 뒤에 다른 서명 도장이 붙었어요. 정상일 수 있으니 도장을 직접 확인하세요."))
    if not found and any(same is None for _, same in signed):
        found.append((UNKNOWN, "전자서명이 있지만 이 프로그램이 볼 수 없는 방식이에요."))
    if not found:
        found.append((OK, f"전자서명 {len(signed)}개가 있고, 서명한 뒤에 바뀐 내용을 찾지 못했어요."))
    return _result(name, [*found, (found[0][0], "누가 서명했는지는 확인하지 않아요.")], "")


def qr(pages: list) -> dict:
    """QR에 적힌 주소를 보이기만 한다. 열지 않고, 좋고 나쁨을 정하지 않는다."""
    name, found = "QR에 적힌 주소", []
    for n, page in enumerate(pages, 1):
        big = cv2.resize(page, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)      # 작은 QR은 키워야 읽힌다
        for text in dict.fromkeys(t for image in (page, big) for t in cv2.QRCodeDetector().detectAndDecodeMulti(image)[1] if t):
            found.append((UNKNOWN, f"{n}쪽: {text}" if re.match(r"https?://", text, re.I) else f"{n}쪽: QR에 적힌 것이 주소가 아니에요."))
    if any("://" in line for _, line in found):
        found.append((UNKNOWN, "이 주소가 발급한 곳의 주소인지 직접 확인하세요. 프로그램은 이 주소를 열지 않아요."))
    return _result(name, found, "QR을 찾지 못했어요." if pages else "원본 파일이 없어 볼 수 없어요. 저장된 결과에는 쪽 그림이 남지 않아요.")
