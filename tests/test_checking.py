"""문서 검증(결정 155~158): 켜졌고 인터넷이 될 때만, 직원이 누를 때만, 꼭 필요한 값만, 허용한 주소로만 보낸다. 모두 가짜 값·가짜 응답."""
import http.server
import io
import json
import logging
import threading
import urllib.error
import urllib.parse

import pytest

import checking
import web_api
from access import Caller, caller
from conftest import put_result, result_text
from DB import accounts, audit, storage
from DB.accounts import Account
from test_browser_save import field, own, site  # noqa: F401

KEY = "fake+key/for==tests0123456789"
NUMBER, DAY, NAME = "123-45-67891", "2019-03-04", "김가짜"
SENT = [["사업자등록번호", "1234567891"], ["개업일자", "20190304"], ["대표자명", NAME]]


@pytest.fixture
def net(monkeypatch):
    """가짜 국세청. net.answer에 답(dict·bytes)이나 예외를 넣고, net.sent에서 보낸 것을 본다."""
    class Net:
        sent, answer = [], {}

    def fake(request, timeout):
        assert timeout <= 15
        net.sent.append(request)
        if isinstance(net.answer, Exception):
            raise net.answer
        return io.BytesIO(net.answer if isinstance(net.answer, bytes) else json.dumps(net.answer).encode())
    net = Net()
    net.sent = []
    monkeypatch.setattr(checking, "_open", fake)
    monkeypatch.setattr(checking, "online", lambda: True)
    return net


@pytest.fixture
def api(site):
    site.api.set_check(True)
    site.api.set_check_key(KEY)
    return site.api


def put(site, *fields, **more):
    path = site.out / "a.bdr"
    put_result(path, {"source": ["a.png"], "files": [], "doc_name": "시험 양식", "new_type": False, **web_api.Result(1, "x", "2099-01-01T00:00:00").marks(),
                      "fields": list(fields), **more})
    return own(site, path)


def company(status="auto", name=NAME, day=DAY):
    return [field("사업자등록번호", NUMBER, status), field("개업연월일", day), field("대표자", name)]


def valid(code="01", state="01", **more):
    return {"status_code": "OK", "request_cnt": 1, "data": [{"b_no": "1234567891", "valid": code, "status": {
        "b_no": "1234567891", "b_stt": {"01": "계속사업자", "02": "휴업자", "03": "폐업자"}.get(state, ""), "b_stt_cd": state, "tax_type": "부가가치세 일반과세자", "end_dt": "", **more}}]}


def ask(api, path, n=0):
    item = api.check_doc(path)["nts"][n]
    return api.check_ask(path, item["id"], item["values"])["nts"][n]["result"]


# ── 켜기·인터넷 ──
def test_off_at_first_and_only_an_admin_can_turn_it_on(site, net):
    path = put(site, *company())
    assert site.api.check_status() == {"on": False, "online": False}      # 꺼져 있으면 인터넷도 보지 않는다
    for call in (lambda: site.api.check_doc(path), lambda: site.api.check_ask(path, "사업자등록번호", SENT), lambda: site.api.check_open(path, "gov24"),
                 lambda: site.api.check_mark(path, "gov24", {})):
        with pytest.raises(ValueError, match="켜야"):
            call()
    token = caller.set(Caller(Account(2, "staff", "이직원", "staff"), ""))
    with pytest.raises(ValueError, match="관리자만"):
        site.api.set_check(True)
    with pytest.raises(ValueError, match="관리자만"):
        site.api.set_check_key(KEY)
    caller.reset(token)
    assert net.sent == [] and not checking.settings_path().exists()


def test_without_internet_nothing_is_sent(site, api, net, monkeypatch):
    path = put(site, *company())
    monkeypatch.setattr(checking, "online", lambda: False)
    assert api.check_status() == {"on": True, "online": False}
    with pytest.raises(ValueError, match="인터넷에 연결하면 쓸 수 있어요"):
        api.check_ask(path, "사업자등록번호", SENT)
    assert net.sent == []


def test_online_answers_without_sending_anything():
    assert checking.online() in (True, False)


# ── 인증키 ──
def test_key_is_locked_and_never_shown(site, api, net, caplog):
    path = put(site, *company())
    caplog.set_level(logging.DEBUG)
    data = checking.settings_path().read_bytes()
    assert KEY.encode() not in data and api.check_settings() == {"on": True, "key": True, "broken": False}
    for answer in (urllib.error.URLError("x"), urllib.error.HTTPError(f"https://api.odcloud.kr/?serviceKey={KEY}", 401, KEY, {}, io.BytesIO(KEY.encode())), b"{"):
        net.answer = answer
        assert KEY not in json.dumps(ask(api, path), ensure_ascii=False)
    with pytest.raises(ValueError) as err:
        api.set_check_key("나쁜 키 " + KEY)
    assert KEY not in str(err.value) and KEY not in caplog.text and KEY not in result_text(path)
    assert KEY not in json.dumps(audit.audit_list(limit=100), ensure_ascii=False)


def test_encoded_key_is_sent_once_encoded(site, api, net):
    path = put(site, *company())
    for key in (KEY, urllib.parse.quote(KEY, safe="")):
        api.set_check_key(key)
        net.answer = valid()
        ask(api, path)
        assert urllib.parse.parse_qs(urllib.parse.urlsplit(net.sent[-1].full_url).query)["serviceKey"] == [KEY]


def test_no_key_tells_what_to_do_and_keeps_the_switch(site, api, net):
    path = put(site, *company())
    api.set_check_key("")
    assert api.check_settings() == {"on": True, "key": False, "broken": False}
    with pytest.raises(ValueError, match="인증키"):
        api.check_ask(path, "사업자등록번호", SENT)
    assert net.sent == [] and api.check_doc(path)["key"] is False


def test_settings_from_another_pc_are_off(site, api):
    checking.settings_path().write_bytes(b"broken")
    assert api.check_settings() == {"on": False, "key": False, "broken": True}


# ── 허용한 주소 ──
@pytest.mark.parametrize("url", [
    "http://api.odcloud.kr/api", "https://api.odcloud.kr.evil.com/api", "https://evil.com/api.odcloud.kr", "https://api.odcloud.kr@evil.com/",
    "https://user@api.odcloud.kr/", "https://api.odcloud.kr:8443/", "https://127.0.0.1/", "file:///c:/x", "https://www.gov.kr/"])
def test_other_addresses_are_blocked(net, url):
    with pytest.raises(ValueError, match="허용하지 않은 주소"):
        checking.post(url, {}, KEY)
    assert net.sent == []


def test_redirects_are_not_followed():
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            hits.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/other")
            self.end_headers()
        do_GET = do_POST

        def log_message(self, *a):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with pytest.raises(urllib.error.HTTPError):
        checking._open(urllib.request.Request(f"http://127.0.0.1:{server.server_port}/first", b"{}"), timeout=5)
    server.shutdown()
    server.server_close()
    assert hits == ["/first"]


# ── 보내는 값 ──
def test_preview_shows_exactly_what_is_sent(site, api, net):
    path = put(site, *company(), field("주민등록번호", "900102-1234567"))
    item = api.check_doc(path)["nts"][0]
    assert item["values"] == SENT and item["kind"] == "validate" and net.sent == []      # 보기만 해서는 보내지 않는다
    net.answer = valid()
    ask(api, path)
    sent = net.sent[0]
    assert sent.full_url.split("?")[0] == "https://api.odcloud.kr/api/nts-businessman/v1/validate" and sent.get_method() == "POST"
    assert json.loads(sent.data) == {"businesses": [{"b_no": "1234567891", "start_dt": "20190304", "p_nm": NAME}]}


def test_changed_values_are_not_sent(site, api, net):
    path = put(site, *company())
    seen = api.check_doc(path)["nts"][0]["values"]
    put(site, *company(name="박다름"))
    with pytest.raises(ValueError, match="값이 바뀌었어요"):
        api.check_ask(path, "사업자등록번호", seen)
    assert net.sent == []


@pytest.mark.parametrize("cells", [company("review"), [*company()[:2], field("대표자", NAME, "review")]])
def test_cells_to_check_first_are_not_sent(site, api, net, cells):
    path = put(site, *cells)
    item = api.check_doc(path)["nts"][0]
    assert "확인" in item["problem"]
    with pytest.raises(ValueError, match="확인"):
        api.check_ask(path, item["id"], item["values"])
    assert net.sent == []


@pytest.mark.parametrize("name,day", [("김가짜 900102-1234567", DAY), ("9001021234567", DAY), (NAME, "900102-1234567"), ("", DAY), (NAME, "2019-13-40")])
def test_odd_cells_are_left_out_and_only_the_number_is_sent(site, api, net, name, day):
    path = put(site, *company(name=name, day=day))
    net.answer = {"status_code": "OK", "data": [valid()["data"][0]["status"]]}
    r = ask(api, path)
    assert json.loads(net.sent[0].data) == {"b_no": ["1234567891"]} and net.sent[0].full_url.split("?")[0].endswith("/status")
    assert r["title"] == "계속사업자" and "영업 상태만" in r["why"]


def test_a_resident_number_in_the_number_cell_is_never_sent(site, api, net):
    path = put(site, field("사업자등록번호", "900102-1234567"))
    item = api.check_doc(path)["nts"][0]
    assert item["problem"] and item["values"] == []
    with pytest.raises(ValueError):
        api.check_ask(path, item["id"], [])
    assert net.sent == []


def test_each_company_keeps_its_own_cells(site, api, net):
    path = put(site, field("법인 신청인 사업자등록번호", NUMBER), field("법인 신청인 대표자", "김신청"), field("법인 위임자 사업자등록번호", "220-81-62517"),
               field("법인 위임자 대표자", "이위임"), field("법인 위임자 개업일", DAY))
    a, b = api.check_doc(path)["nts"]
    assert a["kind"] == "status" and a["values"] == [["사업자등록번호", "1234567891"]]
    assert b["kind"] == "validate" and ["대표자명", "이위임"] in b["values"]


# ── 답 ──
@pytest.mark.parametrize("answer,state,title", [
    (valid("01"), "찾은 문제 없음", "국세청 정보와 일치"), (valid("02"), "확인할 점 있음", "일치하지 않음"),
    (valid("01", "03", end_dt="20240105"), "확인할 점 있음", "국세청 정보와 일치 · 폐업자(2024-01-05)"), (valid("01", "02"), "확인할 점 있음", "국세청 정보와 일치 · 휴업자"),
    (valid("03"), "확인할 수 없음", "조회하지 못함"), ({"status_code": "OK", "data": []}, "확인할 수 없음", "조회하지 못함"),
    ({"status_code": "OK", "data": [{**valid("02")["data"][0], "b_no": "9999999999"}]}, "확인할 수 없음", "조회하지 못함"),
    ([], "확인할 수 없음", "조회하지 못함"), (b"<html>", "확인할 수 없음", "조회하지 못함"), (b"1" * 200_000, "확인할 수 없음", "조회하지 못함"),
    (TimeoutError(), "확인할 수 없음", "조회하지 못함"), (urllib.error.URLError(TimeoutError()), "확인할 수 없음", "조회하지 못함"),
    (urllib.error.URLError("no dns"), "확인할 수 없음", "조회하지 못함"), (ConnectionResetError(), "확인할 수 없음", "조회하지 못함"),
    *[(urllib.error.HTTPError("u", code, "m", {}, io.BytesIO(b"{}")), "확인할 수 없음", "조회하지 못함") for code in (302, 400, 401, 404, 413, 500)]], ids=lambda v: v if isinstance(v, str) else "answer")
def test_answers(site, api, net, answer, state, title):
    path = put(site, *company())
    net.answer = answer
    r = ask(api, path)
    assert (r["state"], r["title"]) == (state, title) and r["at"] and r["by"] == "김관리"


def test_status_only_answers(site, api, net):
    path = put(site, field("사업자등록번호", NUMBER))
    for more, state, title in (({"b_stt": "폐업자", "b_stt_cd": "03", "end_dt": "20240105"}, "확인할 점 있음", "폐업자(2024-01-05)"),
                               ({"b_stt": "", "b_stt_cd": "", "tax_type": "국세청에 등록되지 않은 사업자등록번호입니다"}, "확인할 점 있음", "국세청에 등록되지 않은 번호")):
        net.answer = {"status_code": "OK", "data": [{"b_no": "1234567891", **more}]}
        r = ask(api, path)
        assert (r["state"], r["title"]) == (state, title)


# ── 결과와 기록 ──
def test_result_is_kept_locked_and_dropped_when_the_cell_changes(site, api, net):
    path = put(site, *company())
    net.answer = valid()
    ask(api, path)
    assert api.check_doc(path)["nts"][0]["result"]["title"] == "국세청 정보와 일치"
    assert NAME.encode() not in (site.out / "a.bdr").read_bytes()
    doc = api.open_result("x")
    assert "checks" not in doc
    api.save_doc({**doc, "files": [], "checks": {"nts": {"사업자등록번호": {"title": "꾸민 결과"}}}})      # 화면이 보낸 검증 결과는 쓰지 않는다
    assert api.check_doc(path)["nts"][0]["result"]["title"] == "국세청 정보와 일치"
    changed = [{**f, "value": "박다름", "status": "edited"} if f["label"] == "대표자" else f for f in doc["fields"]]
    api.save_doc({**doc, "files": [], "fields": changed})
    assert api.check_doc(path)["nts"][0]["result"] is None


def test_log_has_who_when_where_but_no_values(site, api, net):
    path = put(site, *company())
    net.answer = valid()
    ask(api, path)
    rows = [r for r in audit.audit_list(limit=100) if r["kind"] == "문서 검증"]
    assert rows[0]["action"] == "국세청 진위확인" and rows[0]["login_id"] == "admin" and rows[0]["at"] and rows[0]["result_id"] == "x"
    text = json.dumps(rows, ensure_ascii=False)
    assert not any(v in text for v in (NAME, "1234567891", NUMBER, DAY, "20190304", "일치"))
    assert api.audit_list(kind="문서 검증")["total"] == len(rows) == 3


def test_nothing_is_sent_when_it_cannot_be_logged(site, api, net, monkeypatch):
    path = put(site, *company())
    item = api.check_doc(path)["nts"][0]

    def broken(*a, **k):
        raise web_api.sqlite3.OperationalError("locked")
    monkeypatch.setattr(audit, "record", broken)
    with pytest.raises(web_api.sqlite3.Error):
        api.check_ask(path, item["id"], item["values"])
    assert net.sent == []


def test_other_peoples_results_are_refused(site, api, net):
    path = put(site, *company())
    accounts.add_account("staff", "이직원", "staff", "가짜비밀번호1234", by=1)
    token = caller.set(Caller(Account(2, "staff", "이직원", "staff"), ""))
    for call in (lambda: api.check_doc(path), lambda: api.check_ask(path, "사업자등록번호", SENT), lambda: api.check_open(path, "gov24"), lambda: api.check_mark(path, "gov24", {})):
        with pytest.raises(ValueError, match="이 계정으로 읽은 문서가 아니에요"):
            call()
    caller.reset(token)
    assert net.sent == []


# ── 공식 사이트 ──
@pytest.fixture
def opened(monkeypatch):
    urls = []
    monkeypatch.setattr(checking.webbrowser, "open", lambda url: urls.append(url) or True)
    return urls


def test_open_uses_only_the_fixed_address_and_logs_it(site, api, net, opened):
    path = put(site, field("문서확인번호", "1234-5678-9012-34567"))
    s = next(s for s in api.check_doc(path)["sites"] if s["id"] == "gov24")
    assert s["numbers"] == [{"key": "문서확인번호", "label": "문서확인번호", "value": "1234-5678-9012-34567", "problem": ""}]
    api.check_open(path, "gov24")
    assert opened == [checking.SITES["gov24"]["url"]] and "1234" not in opened[0].split("?")[0]
    row = audit.audit_list(limit=1)[0]
    assert (row["action"], row["after"]) == ("공식 조회 화면 열기", "정부24") and "1234-5678" not in json.dumps(row)
    for bad in ("https://evil.com", "", None):
        with pytest.raises(ValueError, match="사이트"):
            api.check_open(path, bad)
    assert len(opened) == 1 and net.sent == []


def test_a_number_to_check_first_blocks_opening(site, api, net, opened):
    path = put(site, field("문서확인번호", "1234", "review"))
    with pytest.raises(ValueError, match="확인"):
        api.check_open(path, "gov24")
    assert opened == []


def test_sites_are_official_https_with_a_checked_date():
    hosts = {urllib.parse.urlsplit(s["url"]).hostname for s in checking.SITES.values()}
    assert len(checking.SITES) == 6 and hosts == {"www.gov.kr", "www.iros.go.kr", "hometax.go.kr", "www.nps.or.kr", "www.q-net.or.kr"}
    assert all(s["url"].startswith("https://") and s["checked"] == "2027-01-02" for s in checking.SITES.values())
    assert checking.SITES["hometax"]["period"] == checking.SITES["resident"]["period"] == ""      # 확인하지 못한 기간은 적지 않는다
    assert "16" not in str(checking.SITES["gov24"])


def test_compare_line_by_line(site, api, net):
    path = put(site, field("성명", NAME), {**field("발급금액", "1,000"), "kind": "amount"}, field("문서확인번호", "1-2"), field("주소", "서울"), field("전화번호", ""))
    view = api.check_doc(path)
    assert [r["label"] for r in view["rows"]] == ["성명", "발급금액", "문서확인번호"]
    state = lambda v: next(s for s in v["sites"] if s["id"] == "gov24")["state"]
    assert state(view) == ""
    assert state(api.check_mark(path, "gov24", {"성명": "같음"})) == "확인할 수 없음"
    assert state(api.check_mark(path, "gov24", {"발급금액": "같음", "문서확인번호": "같음"})) == "찾은 문제 없음"
    assert state(api.check_mark(path, "gov24", {"발급금액": "다름"})) == "확인할 점 있음"
    for bad in ({"성명": "진짜"}, {"없는 칸": "같음"}, []):
        with pytest.raises(ValueError):
            api.check_mark(path, "gov24", bad)
    doc = api.open_result("x")
    api.save_doc({**doc, "fields": [{**f, "value": "박다름", "status": "edited"} if f["label"] == "성명" else f for f in doc["fields"]]})
    assert "성명" not in next(s for s in api.check_doc(path)["sites"] if s["id"] == "gov24")["marks"]      # 값이 바뀌면 그 줄은 다시 견준다


def test_local_checks_come_with_the_document(site, api, net):
    path = put(site, field("주민등록번호", "900103-1234567"), field("생년월일", "1990-01-02"))
    local = api.check_doc(path)["local"]
    assert [x["state"] for x in local] == ["확인할 점 있음", "확인할 수 없음", "확인할 수 없음", "확인할 수 없음"]
    assert net.sent == [] and "checks" not in result_text(path)


def test_key_request_is_small(site):
    import web_app
    assert "set_check_key" in web_app.TAKES_PASSWORD


@pytest.mark.parametrize("name", ["a.png", "a.pdf"])
def test_local_checks_read_the_original_file(site, api, net, name):
    """원본이 있으면 엔진이 읽는 쪽 그림으로 QR을, PDF면 서명을 본다."""
    from PIL import Image
    from test_doc_checks import page_with
    file = io.BytesIO()
    Image.fromarray(page_with("https://www.example.go.kr/a")).save(file, name[-3:].upper())
    path = put(site, field("성명", NAME), files=[api.save_upload("b", name, file.getvalue())])
    local = api.check_doc(path)["local"]
    assert "https://www.example.go.kr/a" in str(local[-1]["lines"]) and ("전자서명이 없어요" if name.endswith("pdf") else "PDF 파일이 아니라") in str(local[2]["lines"])


def test_rows_to_compare_go_by_the_cell_name_too(site, api, net):
    """칸 종류가 글자로 잡혀 있어도 이름이 대표자·생년월일·발급일이면 견준다. 주소 같은 칸은 아니다."""
    path = put(site, *[{**field(label, value), "kind": "text"} for label, value in (("대표자", NAME), ("생년월일", "1990-01-02"), ("발급일", "2026-12-01"), ("문서확인번호", "1-2"), ("주소", "가짜시"))])
    assert [r["label"] for r in api.check_doc(path)["rows"]] == ["대표자", "생년월일", "발급일", "문서확인번호"]
