"""새 양식 시험 기간 세기(SPEC-020, 결정 92): 다 확인한 서로 다른 문서 5건에서 고친 칸이 없을 때만 끝난다. 값은 모두 가짜."""
import contextvars
import json
import threading

import pytest

import web_api
from conftest import result_text
from DB import accounts, storage
from service import DesktopService

A, B = "시험 양식", "다른 양식"


class Office:
    """화면이 하는 일을 서버 API로만 흉내 낸다. 화면의 문서는 서버가 붙인 표시를 돌려받지 못한다."""
    def __init__(self, root):
        self.root, self.n = root, 0
        self.out = root / "결과"
        self.out.mkdir()
        svc = DesktopService.__new__(DesktopService)
        svc.default_out_dir = lambda: self.out
        self.api = web_api.Api(svc)
        accounts.prepare()      # 값을 바꾼 저장은 변경 기록에 남는다
        for name in (A, B):
            storage.save_custom_type(name, ["성명", "주소"], trial=True)

    def read(self, content=None, form=A, files=None):
        """새로 읽은 문서(시험 기간이라 모든 칸이 확인 필요). content: 원본 파일 내용."""
        self.n += 1
        if files is None:
            files = [self.api.save_upload("b", f"올린 파일{self.n}.png", (content or f"문서 {self.n}").encode())]
        d = {"source": ["a.png"], "files": files, "doc_name": form, "new_type": False, "json_path": str(self.out / f"{self.n}.bdr"),
             "fields": [{"key": k, "label": k, "kind": "text", "value": v, "status": "review", "reason": "", "page": 1}
                        for k, v in (("성명", "김하늘"), ("주소", "서울시 중구 세종대로 110"))]}
        self.api.results[d["json_path"]] = web_api.Result(web_api._me()[0], "x", "2099-01-01T00:00:00")
        self.api.save_doc(d)
        return d

    def confirm(self, d):
        return {**d, "fields": [f if f["status"] != "review" else self.api.decide(f, f["value"], "confirmed") for f in d["fields"]]}

    def done(self, *a, **k):
        return self.confirm(self.read(*a, **k))

    def fix(self, d, value, label="성명"):
        d = {**d, "fields": [self.api.decide(f, value, "edited") if f["label"] == label else f for f in d["fields"]]}
        self.api.save_doc(d)
        return d

    def save(self, *docs):
        """브라우저가 저장을 끝냈다고 알림. 화면은 자기 문서를 그대로 들고 있다(JSON으로 오가므로 사본). → 남은 건수"""
        self.api.exported(json.loads(json.dumps(docs)))
        return self.left()

    def left(self, form=A):
        return storage.custom_forms()[form]["trial_left"]


def a_twice(o):
    d = o.done()
    return [o.save(d), o.save(d)]


def b_save_doc_wipes_mark(o):
    d = o.done()
    first = o.save(d)
    o.api.save_doc(d)
    again = {**json.loads(result_text(d["json_path"])), "json_path": d["json_path"]}
    return [first, o.save(again)]


def c_review_left(o):
    d = o.read()
    return [o.save(d), o.save(o.confirm(d))]


def c_review_left_but_fixed(o):
    return [o.save(o.done()), o.save(o.done()), o.save(o.fix(o.read(), "김하울"))]


def d_fixed_after_counted(o):
    d = o.done()
    out = [o.save(d), o.save(o.done())]
    d = o.fix(d, "김하울")
    out += [o.save(d), o.save(d), o.save(o.done()), o.save(d)]      # 같은 고침으로는 한 번만
    return out + [o.save(o.fix(d, "김하늬"))]                        # 또 고치면 다시


def e_reread_back_to_same_form(o):
    d = o.done()
    first = o.save(d)
    other = o.done(form=B, files=d["files"])
    return [first, o.save(other), o.left(B), o.save(o.done(files=d["files"])), o.left(B)]


def f_many_at_once(o):
    return [o.save(o.done(), o.done(), o.done())]


def f_fixed_one_in_the_middle(o):
    return [o.save(o.fix(o.read(), "김하울"), o.done(), o.done())]


def f_double_click(o):
    d = o.done()
    parallel(o, [[d]] * 8)
    return [o.left()]


def f_two_screens(o):
    parallel(o, [[o.done()] for _ in range(4)])
    return [o.left()]


def g_same_file_again(o):
    return [o.save(o.done("같은 내용")), o.save(o.done("같은 내용"))]


def g_same_page_in_other_bundle(o):
    d = o.done()
    return [o.save(d), o.save(o.done(files=[*d["files"], *o.read()["files"]]))]


def h_fixed_after_trial_ended(o):
    docs = [o.done() for _ in range(5)]
    end = o.save(*docs)
    stranger = o.save(o.fix(o.done(), "김하울"))      # 5건에 없던 문서는 끝난 시험 기간을 되돌리지 않는다
    return [end, stranger, o.save(o.fix(docs[0], "김하울"))]


def h_original_gone(o):
    d = o.done()
    open(d["files"][0], "w").close()
    __import__("os").remove(d["files"][0])
    return [o.save(d)]


def h_auto_fields_nobody_looked_at(o):
    d = o.read()
    return [o.save({**d, "fields": [{**f, "status": "auto"} for f in d["fields"]]})]


def parallel(o, calls):
    gate = threading.Barrier(len(calls))

    def run(docs):
        gate.wait()
        o.api.exported(json.loads(json.dumps(docs)))
    ts = [threading.Thread(target=contextvars.copy_context().run, args=(run, c)) for c in calls]
    [t.start() for t in ts]
    [t.join() for t in ts]


CASES = [      # (경우, 저장할 때마다 남은 건수)
    (a_twice, [4, 4]),
    (b_save_doc_wipes_mark, [4, 4]),
    (c_review_left, [5, 4]),
    (c_review_left_but_fixed, [4, 3, 5]),
    (d_fixed_after_counted, [4, 3, 5, 5, 4, 4, 5]),
    (e_reread_back_to_same_form, [4, 4, 4, 4, 4]),
    (f_many_at_once, [2]),
    (f_fixed_one_in_the_middle, [5]),       # 저장 순서와 상관없이 덜 세는 쪽
    (f_double_click, [4]),
    (f_two_screens, [1]),
    (g_same_file_again, [4, 4]),
    (g_same_page_in_other_bundle, [4, 4]),
    (h_fixed_after_trial_ended, [0, 0, 5]),
    (h_original_gone, [5]),
    (h_auto_fields_nobody_looked_at, [5]),
]


@pytest.fixture
def office(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_CUSTOM", str(tmp_path / "양식.json"))
    monkeypatch.setattr(web_api, "UPLOADS", tmp_path / "up")
    return Office(tmp_path)


@pytest.mark.parametrize("case,want", CASES, ids=[c.__name__ for c, _ in CASES])
def test_trial_count(office, case, want):
    assert case(office) == want


def test_form_file_keeps_no_values(office):
    office.save(office.fix(office.done(), "김하울"))
    text = storage.custom_path().read_text(encoding="utf-8")
    assert not [v for v in ("김하늘", "김하울", "세종대로") if v in text]


def test_auto_turns_on_only_after_the_fifth_document(office, monkeypatch):
    """세기 → 양식 파일 → apply_trial까지: 같은 문서를 시험 기간이 끝나기 직전·직후·되돌린 뒤에 읽는다."""
    from PIL import Image
    from Fuc.read_pipeline import read_pipeline as rp
    monkeypatch.setattr(rp, "read_pages", lambda *a: ([Image.new("RGB", (100, 100))], [[]], ["ocr"]))
    monkeypatch.setattr(rp, "title_state", lambda *a: "same")      # 제목 규칙은 test_title_exact.py에서 본다
    monkeypatch.setattr(rp, "match_form", lambda *a: (A, []))
    monkeypatch.setattr(rp, "read_fields", lambda *a: [{"label": "성명", "status": "auto", "reason": ""}])

    def status():
        return rp.process_document(["a.png"], None, None, None)["fields"][0]["status"]
    docs = [office.done() for _ in range(5)]
    seen = [status()]
    for d in docs:
        office.save(d)
        seen.append(status())
    office.save(office.fix(docs[2], "김하울"))
    assert seen + [status()] == ["review"] * 5 + ["auto", "review"]
