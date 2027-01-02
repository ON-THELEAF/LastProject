"""문서 검증(결정 155~158): 온라인 전용. 밖으로 나가는 길은 이 파일의 post 하나뿐이고, 직원이 [조회]를 누를 때 사업자등록번호·개업일자·대표자명만 국세청에 보낸다.
문서 그림, 파일, 주민등록번호는 보내지 않는다. 진짜인지 가짜인지 판정하지 않고, 오류는 "일치하지 않음"이 아니라 "조회하지 못함"으로 보인다."""
import ctypes
import http.client
import json
import logging
import re
import urllib.error
import urllib.request
import webbrowser
from datetime import date, datetime
from urllib.parse import quote, unquote, urlsplit

from DB import storage, vault
from DB.forms import guess_kind
from doc_checks import OK, UNKNOWN, WARN, _by_ending, squash

log = logging.getLogger(__name__)
HOSTS = ("api.odcloud.kr",)
NTS = "https://api.odcloud.kr/api/nts-businessman/v1/"      # 국세청_사업자등록정보 진위확인 및 상태조회 서비스
TIMEOUT, MAX_ANSWER = 10, 100_000
OFFLINE = "인터넷에 연결하면 쓸 수 있어요"
OFF = "관리자가 설정에서 켜야 쓸 수 있어요"
SAME, DIFFERENT = "같음", "다름"
COMPARED = ("name", "person", "owners", "amount", "number", "date")
GOV = "https://www.gov.kr/mw/EgovPageLink.do?link="
# 주소와 안내는 공식 사이트에서 직접 확인한 것만 적는다. 확인하지 못한 조회 기간은 비워 둔다
SITES = {k: {"name": name, "url": url, "cells": cells, "how": how, "period": period, "checked": "2027-01-02"} for k, name, url, cells, how, period in (
    ("gov24", "정부24", GOV + "confirm/AA040_confirm_id", "문서확인번호",
     "문서확인번호를 넣고 발급한 곳(정부24 또는 기타)을 고르세요. 발급번호와 다른 번호예요.", "접수일부터 90일까지 조회할 수 있어요."),
    ("resident", "주민센터·무인발급기 등초본", GOV + "etc/AA090_resident_reg_truth_confirm", "발급확인번호|발급일자|발급일",
     "등초본 왼쪽 위의 발급확인번호와 오른쪽 위의 발급일자를 넣으세요.", ""),
    ("registry", "등기사항증명서", "https://www.iros.go.kr/index.jsp", "발급확인번호",
     "인터넷등기소 메뉴에서 열람·발급 → 열람·발급 확인 → 증명서 발급확인으로 가세요. 증명서 오른쪽 아래의 발급확인번호를 넣으세요.",
     "발급일부터 3개월 안에 5번까지 확인할 수 있어요. 발급한 뒤 등기가 바뀌면 내용이 다를 수 있어요."),
    ("hometax", "국세청 증명", "https://hometax.go.kr/websquare/websquare.html?w2xPath=/ui/pp/index_pp.xml&tmIdx=43&tm2lIdx=4315000000&tm3lIdx=4315060000", "발급번호",
     "민원증명 원본 확인 화면에서 발급번호를 넣으세요. 주민등록번호나 사업자등록번호는 문서를 보고 사이트에 직접 넣으세요.", ""),
    ("nps", "국민연금 증명서", "https://www.nps.or.kr/elctcvlcpt/etc/getOHAC0065M0.do", "발급번호|발급일자|발급일|검증번호",
     "증명서 위쪽의 발급번호, 발급일자, 검증번호를 넣으세요. 검증번호는 영문 대문자와 소문자를 구별하고, 5번 넘게 틀리면 막혀요.", "최근 3개월 안에 발급된 증명서만 확인할 수 있어요."),
    ("qnet", "국가기술자격증", "https://www.q-net.or.kr/qlf006.do?id=qlf00601", "자격증번호|자격증내지번호|관리번호|발급연월일|발급일자|발급일|등록연월일",
     "수첩형은 이름, 생년월일, 자격증번호, 발급연월일, 자격증내지번호를, 상장형과 모바일형은 이름과 관리번호를 넣으세요.", "상장형은 발급일부터 90일 동안 조회할 수 있어요."),
)}


class Failed(Exception):
    """조회하지 못했다. 문구는 화면에 그대로 보인다: 주소와 인증키를 담지 않는다."""


# ── 켜기와 인증키 ──
def settings_path():
    return storage.custom_path().with_name("문서 검증 설정.dat")


def settings() -> dict:
    """{"on", "key", "broken"}. 처음에는 꺼져 있다. 열 수 없으면(깨짐, 다른 PC의 파일) 꺼진 것으로 본다."""
    try:
        found = json.loads(vault.unlock(settings_path().read_bytes()))
        return {"on": found["on"] is True, "key": str(found["key"]), "broken": False}
    except FileNotFoundError:
        return {"on": False, "key": "", "broken": False}
    except (OSError, ValueError, KeyError, TypeError) as err:
        log.warning("문서 검증 설정을 열지 못해 꺼 두었어요(%s)", type(err).__name__)
        return {"on": False, "key": "", "broken": True}


def save_settings(on: bool, key: str) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        storage.put_back(path, vault.lock(json.dumps({"on": on, "key": key}).encode()))
    except OSError as err:
        raise ValueError("문서 검증 설정을 저장하지 못했어요") from err


def clean_key(key: str) -> str:
    """공공데이터포털은 같은 키를 두 모양(Encoding·Decoding)으로 준다: 푼 모양 하나로 저장한다."""
    key = unquote(key.strip()) if isinstance(key, str) else "?"
    if key and not re.fullmatch(r"[A-Za-z0-9+/=_-]{20,300}", key):
        raise ValueError("인증키 모양이 아니에요. 공공데이터포털에서 복사한 일반 인증키를 그대로 붙여 넣으세요")
    return key


def online() -> bool:
    """Windows가 인터넷에 연결됐다고 보는지. 이 프로그램은 아무것도 보내지 않는다. 3: 인터넷에 연결됨."""
    class Hint(ctypes.Structure):
        _fields_ = [("level", ctypes.c_int), ("cost", ctypes.c_int), ("near", ctypes.c_bool), ("over", ctypes.c_bool), ("roaming", ctypes.c_bool)]
    hint = Hint()
    try:
        return ctypes.WinDLL("iphlpapi").GetNetworkConnectivityHint(ctypes.byref(hint)) == 0 and hint.level == 3
    except (OSError, AttributeError):
        return False


def status() -> dict:
    on = settings()["on"]
    return {"on": on, "online": on and online()}


def ready() -> None:
    now = status()
    if not now["on"]:
        raise ValueError(OFF)
    if not now["online"]:
        raise ValueError(OFFLINE)


# ── 밖으로 나가는 길 ──
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):      # 허용하지 않은 주소로 넘기는 답을 따라가지 않는다
        return None


_open = urllib.request.build_opener(_NoRedirect).open


def post(url: str, body: dict, key: str) -> dict:
    """허용한 공식 주소에만 HTTPS로 보낸다. 실패는 모두 Failed이고, 인증키가 든 주소는 문구에도 기록에도 남기지 않는다."""
    at = urlsplit(url)
    if at.scheme != "https" or at.netloc not in HOSTS:
        raise ValueError("허용하지 않은 주소에는 접속하지 않아요")
    request = urllib.request.Request(f"{url}?serviceKey={quote(key, safe='')}", json.dumps(body).encode(), {"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with _open(request, timeout=TIMEOUT) as answer:
            data = answer.read(MAX_ANSWER + 1)
        if len(data) > MAX_ANSWER:
            raise Failed("국세청 조회 서비스의 답이 너무 커서 읽지 않았어요")
        return json.loads(data)
    except urllib.error.HTTPError as err:
        code = err.code
        err.close()
        raise Failed("인증키가 맞지 않거나 아직 쓸 수 없어요. 관리자에게 알려 주세요" if code in (401, 403) else f"국세청 조회 서비스가 오류로 답했어요({code})") from None
    except (OSError, http.client.HTTPException, ValueError) as err:
        late = isinstance(err, TimeoutError) or isinstance(getattr(err, "reason", None), TimeoutError)
        raise Failed("시간 안에 답이 오지 않았어요" if late else "국세청 조회 서비스의 답을 읽을 수 없어요" if isinstance(err, ValueError) else "국세청 조회 서비스에 연결하지 못했어요") from None


# ── 국세청 조회 ──
def _day(value) -> str:
    try:
        return date.fromisoformat(str(value or "").strip()).strftime("%Y%m%d")
    except ValueError:
        return ""


def _name(value) -> str:
    """숫자가 섞인 이름은 쓰지 않는다: 이름 칸에 주민등록번호가 함께 읽혔을 수 있다."""
    value = " ".join(str(value or "").split())
    return value if re.fullmatch(r"[가-힣A-Za-z][가-힣A-Za-z .,'-]{1,59}", value) else ""


def nts_plan(doc: dict) -> list[dict]:
    """사업자등록번호마다 무엇을 보낼지. values: 보낼 값 그대로, problem: 보낼 수 없는 이유."""
    fields, out = doc["fields"], []
    numbers = _by_ending(fields, "사업자등록번호|사업자번호")
    if not numbers and "사업자등록" in squash(doc.get("doc_name")):
        numbers = _by_ending(fields, "등록번호")
    names = _by_ending(fields, r"대표자성명|대표자명|대표자이름|대표자|대표이사|성명\(대표자\)|대표자\(성명\)")
    days = _by_ending(fields, "개업연월일|개업년월일|개업일자|개업일")
    saved = (doc.get("checks") or {}).get("nts") or {}
    for who, number in numbers.items():
        digits = re.fullmatch(r"(\d{3})-?(\d{2})-?(\d{5})", squash(number["value"]), re.ASCII)
        values, used, problem = [], [number], ""
        if digits:
            values = [["사업자등록번호", "".join(digits.groups())]]
            day, name = days.get(who), names.get(who)
            if day and name and _day(day["value"]) and _name(name["value"]):
                values += [["개업일자", _day(day["value"])], ["대표자명", _name(name["value"])]]
                used += [day, name]
            # 확인하지 않은 칸이 있으면 상태조회로 낮추지 않고 먼저 확인하게 한다
            used += [f for f in (day, name) if f and f["status"] == "review" and f not in used]
        else:
            problem = f"{number['label']} 칸이 숫자 10자리가 아니에요. 문서를 보고 고치세요."
        left = [f["label"] for f in used if f["status"] == "review"]
        if left:
            problem = f"{', '.join(left)} 칸을 먼저 확인하세요."
        id = str(number["key"])
        old = saved.get(id)
        out.append({"id": id, "label": number["label"], "kind": "validate" if len(values) == 3 else "status", "values": values, "problem": problem,
                    "result": {k: v for k, v in old.items() if k != "values"} if old and old["values"] == values and not problem else None})
    return out


def _state(found: dict) -> tuple[str, str]:
    """영업 상태 → (상태, 보일 글자). 모르는 답이면 Failed."""
    code, label = found.get("b_stt_cd"), found.get("b_stt")
    if code not in ("01", "02", "03"):
        if "등록되지 않은" in str(found.get("tax_type")):
            return WARN, "국세청에 등록되지 않은 번호"
        raise Failed("국세청 조회 서비스의 답을 읽을 수 없어요")
    label = str(label or {"01": "계속사업자", "02": "휴업자", "03": "폐업자"}[code])
    end = str(found.get("end_dt") or "")
    return OK if code == "01" else WARN, f"{label}({end[:4]}-{end[4:6]}-{end[6:]})" if re.fullmatch(r"\d{8}", end, re.ASCII) else label


def _answer(item: dict, key: str) -> tuple[str, str, str]:
    sent = dict(item["values"])
    number = sent["사업자등록번호"]
    full = item["kind"] == "validate"
    body = {"businesses": [{"b_no": number, "start_dt": sent["개업일자"], "p_nm": sent["대표자명"]}]} if full else {"b_no": [number]}
    reply = post(NTS + item["kind"], body, key)
    rows = reply.get("data") if isinstance(reply, dict) else None
    row = rows[0] if isinstance(rows, list) and rows else None
    if not isinstance(row, dict) or row.get("b_no") != number:
        raise Failed("국세청 조회 서비스의 답을 읽을 수 없어요")
    if not full:
        state, title = _state(row)
        return state, title, "번호만 조회해서 영업 상태만 보여 줘요. 대표자와 개업일이 맞는지는 알 수 없어요."
    if row.get("valid") == "02":
        return WARN, "일치하지 않음", "번호, 개업일자, 대표자명 중 국세청 정보와 다른 것이 있어요. 새로 개업한 곳은 등록에 1~2일 걸려요."
    if row.get("valid") != "01":
        raise Failed("국세청 조회 서비스의 답을 읽을 수 없어요")
    why = "번호, 개업일자, 대표자명이 국세청 정보와 같아요. 문서의 다른 내용은 확인하지 않았어요."
    try:
        state, label = _state(row.get("status") or {})
    except Failed:
        return OK, "국세청 정보와 일치", why + " 영업 상태는 받지 못했어요."
    return state, "국세청 정보와 일치" + ("" if state == OK else f" · {label}"), why


def ask_nts(item: dict, key: str, who: str) -> dict:
    """조회 한 번. 실패해도 결과를 돌려준다: 오류를 "일치하지 않음"으로 보이지 않는다."""
    try:
        state, title, why = _answer(item, key)
    except Failed as err:
        state, title, why = UNKNOWN, "조회하지 못함", f"{err}. 값이 틀렸다는 뜻은 아니에요."
    return {"state": state, "title": title, "why": why, "kind": item["kind"], "at": datetime.now().isoformat(timespec="seconds"), "by": who, "values": item["values"]}


# ── 공식 사이트 ──
def site(id) -> dict:
    if not isinstance(id, str) or id not in SITES:
        raise ValueError("조회할 사이트를 고르세요")
    return SITES[id]


def site_numbers(doc: dict, id: str) -> list[dict]:
    """그 사이트에 넣을 번호로 읽은 칸."""
    return [{"key": f["key"], "label": f["label"], "value": f["value"], "problem": f"{f['label']} 칸을 먼저 확인하세요." if f["status"] == "review" else ""}
            for f in _by_ending(doc["fields"], site(id)["cells"]).values() if f["value"]]


def open_site(id: str) -> None:
    """정해 둔 공식 주소만 이 PC의 기본 브라우저로 연다. 번호는 주소에 넣지 않고, 사이트를 조작하지 않는다."""
    if not webbrowser.open(site(id)["url"]):
        raise ValueError("브라우저를 열지 못했어요")


def rows(doc: dict) -> list[dict]:
    """공식 화면과 한 줄씩 견줄 이름·번호·금액·날짜 칸."""
    return [{"key": f["key"], "label": f["label"], "value": f["value"]} for f in doc["fields"]
            if f["value"] and (f["kind"] in COMPARED or guess_kind(f["label"]) in COMPARED or "번호" in f["label"])]


def _site_view(doc: dict, id: str, lines: list[dict]) -> dict:
    saved = ((doc.get("checks") or {}).get("sites") or {}).get(id) or {}
    values = {r["key"]: r["value"] for r in lines}
    marks = {k: m["mark"] for k, m in (saved.get("marks") or {}).items() if values.get(k) == m["value"]}      # 값이 바뀐 줄은 다시 견준다
    state = "" if not marks else WARN if DIFFERENT in marks.values() else OK if len(marks) == len(lines) else UNKNOWN
    return {"id": id, **{k: SITES[id][k] for k in ("name", "url", "how", "period", "checked")}, "numbers": site_numbers(doc, id),
            "marks": marks, "state": state, "at": saved.get("at", "") if marks else "", "by": saved.get("by", "") if marks else ""}


def add_marks(doc: dict, id: str, marks: dict, who: str) -> dict:
    """견준 줄을 더한 검증 결과(checks)."""
    values = {r["key"]: r["value"] for r in rows(doc)}
    if not isinstance(marks, dict) or any(k not in values or m not in (SAME, DIFFERENT) for k, m in marks.items()):
        raise ValueError("줄마다 [같음]이나 [다름]을 고르세요")
    checks = doc.get("checks") or {}
    sites = checks.get("sites") or {}
    kept = (sites.get(id) or {}).get("marks") or {}
    new = {**kept, **{k: {"mark": m, "value": values[k]} for k, m in marks.items()}}
    return {**checks, "sites": {**sites, id: {"at": datetime.now().isoformat(timespec="seconds"), "by": who, "marks": new}}}


def view(doc: dict) -> dict:
    lines = rows(doc)
    return {"key": bool(settings()["key"]), "nts": nts_plan(doc), "sites": [_site_view(doc, id, lines) for id in SITES], "rows": lines}
