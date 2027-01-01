"""확인 화면의 확정·내보내기 표·주소 띄어쓰기(결정 71~73), 양식 바꿔 읽기·취소·묶음(결정 74)."""
import json
import threading
from pathlib import Path

import pytest

from DB import accounts
from Fuc.export import export
from Fuc.hallucination_check.verify import decide
from Fuc.read_pipeline import read_pipeline as rp


def F(label, value, status="review", kind="text", **k):
    return {"key": label, "label": label, "kind": kind, "value": value, "status": status, "reason": "사유", "page": 1, **k}


BAD = [F("신청인 사업자등록번호", "209-57=19212"), F("신청인 생년월일", "1984.7:20", kind="date"), F("주소", ""), F("성명", "없음", kind="name")]


# ── [전체 확정]·[승인] (결정 72)
def test_confirm_all_leaves_bad_format_and_empty_fields():
    doc = {"fields": [F("성명", "김하늘", kind="name"), *BAD, F("연락처", "010-1234-5678", "auto")]}
    out = export.decide_all(doc)["fields"]
    assert [f["status"] for f in out] == ["confirmed", "review", "review", "review", "review", "auto"]
    assert out[1] == BAD[0]


@pytest.mark.parametrize("field", BAD)
def test_single_approve_of_bad_value_needs_as_written(field):
    with pytest.raises(ValueError, match="문서에 이렇게 적혀 있음"):
        export.decide(field, field["value"], "confirmed")
    ok = export.decide(field, field["value"], "confirmed", as_written=True)
    assert ok["status"] == "confirmed" and ok["history"][-1]["as_written"] is True


def test_edit_to_bad_number_needs_as_written():
    f = F("사업자등록번호", "209-57=19212")
    with pytest.raises(ValueError):
        export.decide(f, "209-57", "edited")
    assert export.decide(f, "220-81-62517", "edited")["value"] == "220-81-62517"


# ── 이름·주소 검사에 걸린 값도 형식 오류와 똑같이 (결정 77)
STUCK = [F("후견인 성명", "김하늘 i", kind="name"), F("신청인 주소", "제주시연북로334105동805호")]


def test_confirm_all_leaves_stuck_name_and_address():
    fine = [F("성명", "김하늘", kind="name"), F("소재지", "제주시 연북로 334 105동 805호")]
    out = export.decide_all({"fields": [fine[0], *STUCK, fine[1]]})["fields"]
    assert [f["status"] for f in out] == ["confirmed", "review", "review", "confirmed"]
    assert out[1:3] == STUCK


@pytest.mark.parametrize("field,why", zip(STUCK, ["이름 뒤에 다른 글자가 붙음", "주소 숫자가 붙어 있음"]))
def test_stuck_value_needs_as_written(field, why):
    with pytest.raises(ValueError, match=f"{why}.*문서에 이렇게 적혀 있음"):
        export.decide(field, field["value"], "confirmed")
    ok = export.decide(field, field["value"], "confirmed", as_written=True)
    last = ok["history"][-1]
    assert (ok["status"], ok["value"], last["as_written"], last["problem"]) == ("confirmed", field["value"], True, why)


@pytest.mark.parametrize("field,good", zip(STUCK, ["김하늘", "제주시 연북로 334 105동 805호"]))
def test_edit_between_stuck_and_good_value(field, good):
    fixed = export.decide(field, good, "edited")            # 올바르게 고치면 경고 없음
    assert fixed["status"] == "edited" and "as_written" not in fixed["history"][-1]
    with pytest.raises(ValueError):
        export.decide({**field, "value": good}, field["value"], "edited")


def test_history_keeps_every_decision():
    f = export.decide(F("성명", "김하놀", kind="name"), "김하늘", "edited")
    f = export.decide(f, "김하늘", "confirmed")
    assert [(h["action"], h["before"], h["after"]) for h in f["history"]] == [("수정", "김하놀", "김하늘"), ("승인", "김하늘", "김하늘")]
    assert all(h["at"] for h in f["history"]) and f["read_value"] == "김하놀"


# ── 내보내기 표 = 파일 (결정 73)
def test_preview_rows_equal_file_and_are_masked(tmp_path):
    docs = [{"source": ["a.png"], "doc_name": "신청서", "fields": [F("주민등록번호", "840309-1472323", "auto")]}]
    path = export.export_files(docs, ["xlsx"], tmp_path / "결과")[0]
    assert [[str(c or "") for c in r] for r in export.export_sheets(docs)[0]["rows"]] == export.read_rows(path)
    assert "1472323" not in str(export.export_sheets(docs))


# ── 주소 띄어쓰기 (결정 71)
ADDR = {"label": "후견인 주소", "kind": "text"}
LINES = [{"text": "경기도수원시팔달구효원로112", "x0": 0, "y0": 0, "x1": 9, "y1": 9}]


def test_address_takes_qwen_spacing_when_only_spacing_differs():
    r = decide(ADDR, "경기도수원시팔달구효원로112", "경기도 수원시 팔달구 효원로 112", LINES, path="A")
    assert (r["value"], r["status"]) == ("경기도 수원시 팔달구 효원로 112", "auto")


@pytest.mark.parametrize("second", ["경기도 수원시 팔달구 효원로 112,", "경기도 수원시 팔달구 효원로 113"])
def test_address_keeps_first_value_when_anything_else_differs(second):
    assert decide(ADDR, "경기도수원시팔달구효원로112", second, LINES, path="A")["value"] == "경기도수원시팔달구효원로112"


def test_spacing_is_not_applied_to_other_fields():
    lines = [{**LINES[0], "text": "한빛 상사"}]
    assert decide({"label": "사업장명", "kind": "name"}, "한빛상사", "한빛 상사", lines, path="A")["value"] == "한빛상사"


# ── 양식 바꿔 다시 읽기 (결정 42·74)
def read_with(monkeypatch, anchors, form, aligned=True):
    from PIL import Image
    fm = {"id": "custom", "name": "갑", "words": ["갑신청서"], "anchors": anchors, "rules": [],
          "fields": {"성명": {"key": "성명", "label": "성명", "kind": "name", "box": {"page": 1, "x0": .1, "y0": .1, "x1": .5, "y1": .2}}}}
    img = Image.new("RGB", (100, 100))
    monkeypatch.setattr(rp, "custom_forms", lambda: {"갑": fm})
    monkeypatch.setattr(rp, "title_state", lambda *a: "same")      # 제목 규칙은 test_title_exact.py에서 본다
    monkeypatch.setattr(rp, "read_pages", lambda *a: ([img], [[{"text": "김하늘", "x0": 0, "y0": 0, "x1": 9, "y1": 9}]], ["ocr"]))
    monkeypatch.setattr(rp, "read_a_field", lambda *a: {"value": "김하늘", "status": "auto", "reason": "", "checks": {}, "candidates": []})
    monkeypatch.setattr(rp, "find_transform", lambda lines, anchors, *a: (1, 0, 0, 0) if aligned and anchors else None)
    monkeypatch.setattr(rp, "warp", lambda i, m: i)
    monkeypatch.setattr(rp, "to_page", lambda m, b: list(b))
    return rp.process_document(["a.png"], None, None, None, form=form)


ANCHOR = [{"text": "갑", "page": 1, "x": .1, "y": .1}]


def test_chosen_form_allows_auto_only_when_aligned(monkeypatch):
    r = read_with(monkeypatch, ANCHOR, "갑")
    assert (r["doc_name"], r["form_match"]["status"], r["fields"][0]["status"]) == ("갑", "chosen", "auto")
    assert read_with(monkeypatch, ANCHOR, "갑", aligned=False)["fields"][0]["status"] == "review"
    assert read_with(monkeypatch, [], "갑")["fields"][0]["status"] == "review"


def test_unknown_chosen_form_is_rejected(monkeypatch):
    with pytest.raises(ValueError, match="양식이 없어요"):
        read_with(monkeypatch, ANCHOR, "을")


# ── 서버: 묶음·취소·다시 읽기·고른 칸
@pytest.fixture
def api(tmp_path, monkeypatch):
    import web_api
    from service import DesktopService
    monkeypatch.setattr(web_api, "UPLOADS", tmp_path / "up")
    monkeypatch.setenv("BD_OUT", str(tmp_path / "out"))
    monkeypatch.setenv("BD_CUSTOM", str(tmp_path / "forms.json"))
    (tmp_path / "forms.json").write_text('{"갑": ["성명", "주소"]}', encoding="utf-8")
    seen = []

    class Engine:
        def get(self):
            return None, None, None

    def process(paths, *a, stop, form=None, **k):
        seen.append(([Path(p).name for p in paths], form))
        if hold.is_set():
            started.set()
            for _ in range(500):
                if stop():
                    raise rp.Cancelled()
                threading.Event().wait(0.01)
        return {"fields": [], "source": [str(p) for p in paths], "files": [str(p) for p in paths]}
    hold, started = threading.Event(), threading.Event()
    svc = DesktopService(tmp_path, engine=Engine(), process=process)
    monkeypatch.setattr(svc, "status", lambda: {"models_ok": True})
    a = web_api.Api(svc)
    a.seen, a.hold, a.started = seen, hold, started
    a.put = lambda name: a.save_upload("b", name, b"x")
    return a


def finish(api, jobs=1):
    for _ in range(500):
        if sum(e["type"] == "finished" for e in api.read_events()["events"]) >= jobs:
            return
        threading.Event().wait(0.01)
    raise AssertionError("작업이 끝나지 않음")


def test_page_groups_can_be_split(api):
    files = [api.put(n) for n in ("가_p1.png", "가_p2.png", "나_p1.png", "나_p2.png")]
    groups = api.preview_groups(files)
    assert [len(g) for g in groups] == [2, 2]
    api.read_start(files, separate=groups[0])
    finish(api)
    assert [s[0] for s in api.seen] == [["가_p1.png"], ["가_p2.png"], ["나_p1.png", "나_p2.png"]]


def test_cancel_current_only_keeps_reading_the_queue(api):
    files = [api.put(n) for n in ("a.png", "b.png")]
    api.hold.set()
    api.read_start(files)
    assert api.started.wait(5)
    api.hold.clear()
    api.cancel_current(files[0])
    finish(api)
    assert [e["files"] for e in api.read_events()["events"] if e["type"] == "skipped"] == [[files[0]]]
    assert [e["doc"]["files"] for e in api.read_events()["events"] if e["type"] == "done"] == [[files[1]]]


def test_reread_uses_chosen_form_and_same_result_file(api):
    accounts.prepare()
    api.read_start([api.put("a.png")])
    finish(api)
    doc = next(e["doc"] for e in api.read_events()["events"] if e["type"] == "done")
    doc["doc_name"], doc["fields"] = "을", [F("성명", "김하늘", kind="name")]
    Path(doc["json_path"]).write_text(json.dumps(doc), encoding="utf-8")
    doc["fields"] = [export.decide(doc["fields"][0], "김하늘", "confirmed")]
    api.reread(doc, "갑")
    finish(api, 2)
    docs = [e["doc"] for e in api.read_events()["events"] if e["type"] == "done"]
    assert api.seen[1][1] == "갑" and docs[0]["json_path"] == docs[1]["json_path"]
    h = docs[1]["history"][0]
    assert (h["before"], h["after"], h["fields"][0]["history"][0]["action"]) == ("을", "갑", "승인")
    with pytest.raises(ValueError):
        api.reread(doc, "없는 양식")


def test_unpicked_fields_are_remembered_per_registered_form(api):
    api.save_unpicked({"갑": ["주소"], "처음 보는 문서": ["성명"]})
    assert api.unpicked() == {"갑": ["주소"]}
    api.save_unpicked({"갑": []})
    assert api.unpicked() == {"갑": []}


def test_result_can_only_be_written_inside_the_result_folder(api, tmp_path):
    doc = {"json_path": str(tmp_path / "forms.json"), "files": [api.put("a.png")], "doc_name": "갑", "fields": []}
    for call in (lambda: api.save_doc(doc), lambda: api.reread(doc, "갑")):
        with pytest.raises(ValueError, match="결과 폴더"):
            call()
