"""결과 값을 누가 바꿨는지(FEAT-037): 값은 결과 JSON에만, DB에는 누가·언제·무엇만. 값은 모두 가짜이고 파일은 tmp_path에만 만든다."""
import copy
import json
import sqlite3
import threading
from pathlib import Path

import pytest

import web_api
from conftest import ME
from DB import accounts, audit, storage
from DB.accounts import Account
from Fuc.export import export
from test_audit import block, commit_fails  # noqa: F401
from test_browser_save import docs, field, left, site  # noqa: F401
from test_login_web import ask
from test_split_reading import GAP, api, as_, read, until  # noqa: F401

LABELS = ["성명", "주소", "직업", "과정명", "기관명", "제출처", "용도", "관계", "비고", "학교", "학과", "전공"]
FORM = "열두 칸 양식"


@pytest.fixture
def who():
    return Account(7, "kim", "김직원", "staff")


@pytest.fixture
def old():
    """디스크의 결과: 성명은 전에 한 번 고쳤다(누가를 적기 전의 기록)."""
    storage.save_custom_type("시험 양식", ["성명", "주소"])
    name = export.decide(field("성명", "김하놀", "review"), "김하늘", "edited")
    return {"doc_name": "시험 양식", "new_type": False, "fields": [name, field("주소", "가짜시 1", "review")]}


def stamp(*args):
    from DB.result_log import stamp
    before = copy.deepcopy(args)
    out = stamp(*args)
    assert args == before      # 받은 문서를 바꾸지 않는다
    return out


def edit(doc, label, /, **new):
    return {**doc, "fields": [{**f, **new} if f["label"] == label else f for f in doc["fields"]]}


def decided(doc, label, value, status="confirmed"):
    return {**doc, "fields": [export.decide(f, value, status) if f["label"] == label else f for f in doc["fields"]]}


def history(doc, label):
    return next(f for f in doc["fields"] if f["label"] == label).get("history", [])


def saved(doc):
    return json.loads(Path(doc["json_path"]).read_text(encoding="utf-8"))


def value_rows():
    return [r for r in audit.audit_list(kind="결과 값")]


# ── 기록 맞추기 ──
def test_new_entries_get_the_real_name(old, who):
    sent = decided(old, "주소", "가짜시 2", "edited")
    history(sent, "주소")[-1].update(by="다른 사람", at="1999-01-01T00:00:00", 몰래="x")
    doc, changes = stamp(old, sent, who)
    (entry,) = history(doc, "주소")
    assert entry["by"] == "김직원" and entry["at"] > "2020" and set(entry) == {"at", "by", "action", "before", "after"}
    assert (entry["action"], entry["before"], entry["after"]) == ("수정", "가짜시 1", "가짜시 2")
    assert [tuple(c) for c in changes] == [("수정", ["주소"])]
    assert history(doc, "성명") == history(old, "성명")      # 누가가 없는 옛 기록에 지어내지 않는다


def test_removed_or_edited_history_is_restored(old, who):
    old["history"] = [{"action": "양식 바꿔 다시 읽기", "by": "김직원"}]
    for sent in ([], None, "x", [{**history(old, "성명")[0], "after": "박거짓", "by": "박거짓"}]):
        doc, changes = stamp(old, {**edit(old, "성명", history=sent), "history": []}, who)
        assert doc == old and changes == []


def test_changed_value_without_entry_gets_one(old, who):
    doc, changes = stamp(old, edit(edit(old, "주소", value="가짜시 9"), "성명", status="confirmed"), who)
    assert [(e["action"], e["before"], e["after"], e["by"]) for e in (history(doc, "주소")[-1], history(doc, "성명")[-1])] == [
        ("수정", "가짜시 1", "가짜시 9", "김직원"), ("승인", "김하늘", "김하늘", "김직원")]
    assert sorted(map(tuple, changes)) == [("수정", ["주소"]), ("승인", ["성명"])]


def test_false_before_and_after_are_corrected(old, who):
    """전 값은 디스크의 값부터 잇고, 마지막 기록은 저장하는 값에서 끝난다. 값을 바꾸고 승인이라고 적어도 수정이다."""
    sent = edit(old, "주소", value="가짜시 3", status="confirmed", history=[{"action": "승인", "before": "거짓", "after": "가짜시 2"}])
    doc, changes = stamp(old, sent, who)
    assert [(e["action"], e["before"], e["after"]) for e in history(doc, "주소")] == [("수정", "가짜시 1", "가짜시 2"), ("수정", "가짜시 2", "가짜시 3")]
    assert [tuple(c) for c in changes] == [("수정", ["주소"])]


def test_going_back_to_the_read_value_stays_an_approval(old, who):
    doc, changes = stamp(old, decided(old, "성명", "김하놀"), who)
    assert history(doc, "성명")[-1]["action"] == "승인" and changes[0].action == "승인"


def test_field_that_is_not_in_the_result_is_written(old, who):
    """칸을 지웠다가 다른 값으로 다시 넣어도 기록이 남는다."""
    gone = {**old, "fields": old["fields"][1:]}
    doc, changes = stamp(gone, old | {"fields": [field("성명", "박거짓"), old["fields"][1]]}, who)
    assert history(doc, "성명")[-1]["after"] == "박거짓" and changes[0].labels == ["성명"]


def test_missing_result_file_keeps_the_values(old, who):
    doc, changes = stamp(None, old, who)
    assert [f["value"] for f in doc["fields"]] == ["김하늘", "가짜시 1"] and history(doc, "성명")[0]["by"] == "김직원"
    assert [tuple(c) for c in changes] == [("수정", ["성명"])]


# ── 저장 ──
@pytest.fixture
def twelve(docs):  # noqa: F811
    storage.save_custom_type(FORM, LABELS)
    doc = {**docs[0], "doc_name": FORM, "fields": [field(n, f"가짜값{i}", "review") for i, n in enumerate(LABELS)]}
    Path(doc["json_path"]).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return doc


def confirm(doc):
    return {**doc, "fields": [export.decide(f, f["value"], "confirmed", action="전체 확정") for f in doc["fields"]]}


def test_decide_all_is_one_row(site, twelve):  # noqa: F811
    assert ask(site, "save_doc", doc=confirm(twelve))[1] == {"ok": None}
    (row,) = value_rows()
    assert (row["login_id"], row["action"], row["before"], row["after"], row["result_id"]) == ("admin", "전체 확정", "", "", "x")
    assert row["target"] == f"{FORM} — 12칸: {', '.join(LABELS)}"
    assert saved(twelve)["result_id"] == "x" and {history(saved(twelve), n)[0]["by"] for n in LABELS} == {"김관리"}


def test_values_and_file_name_are_not_in_the_db(site, twelve):  # noqa: F811
    path = Path(twelve["json_path"]).with_name("홍가짜 위임장.json")
    site.api.results[str(path)] = web_api.Result(1, "난수")
    path.write_text(json.dumps(twelve, ensure_ascii=False), encoding="utf-8")
    sent = edit(edit(twelve, "성명", value="박새값", label="몰래 넣은 값"), "주소", value="x", key="다른 값", label="다른 값")
    assert ask(site, "save_doc", doc={**sent, "json_path": str(path), "doc_name": "문서에 적힌 값"})[1] == {"ok": None}
    assert ask(site, "save_doc", doc={**confirm(sent), "json_path": str(path), "doc_name": "문서에 적힌 값"})[1] == {"ok": None}
    assert [r["target"] for r in value_rows()] == ["양식 모름 — 12칸: " + ", ".join(f"{i}번째 칸" for i in range(1, 13)), f"{FORM} — 2칸: 성명, 2번째 칸"]
    data = b"".join(p.read_bytes() for p in site.root.glob("사무소.db*"))
    assert not [t for t in ("홍가짜", "가짜값", "박새값", "몰래", "다른 값", "문서에 적힌 값") if t.encode() in data]


def test_unknown_form_uses_numbers_not_labels(site, twelve):  # noqa: F811
    doc = {**twelve, "new_type": True}      # 이름이 등록 양식과 같아도 AI가 붙인 이름이다
    Path(doc["json_path"]).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    ask(site, "save_doc", doc=decided(doc, "직업", "새 값", "edited"))
    assert [(r["action"], r["target"]) for r in value_rows()] == [("수정", "양식 모름 — 1칸: 3번째 칸")]


def test_saving_without_change_adds_nothing(site, twelve):  # noqa: F811
    picked = {**twelve, "fields": twelve["fields"][:3]}
    assert ask(site, "save_doc", doc=picked)[1] == {"ok": None}
    assert value_rows() == [] and [f["label"] for f in saved(twelve)["fields"]] == LABELS[:3]
    done = decided(picked, "성명", "김하늘", "edited")
    for _ in range(2):      # 다시 로그인한 화면은 같은 저장을 한 번 더 보낸다
        assert ask(site, "save_doc", doc=done)[1] == {"ok": None}
    assert len(value_rows()) == 1 and len(history(saved(twelve), "성명")) == 1


def test_unsaved_record_puts_the_old_result_back(site, twelve, commit_fails):  # noqa: F811
    path = Path(twelve["json_path"])
    before, seen = path.read_bytes(), []
    commit_fails(lambda: seen.append(path.read_bytes()))
    assert "다시 해 보세요" in ask(site, "save_doc", doc=decided(twelve, "성명", "김하늘", "edited"))[1]["error"]
    assert "김하늘".encode() in seen[0]      # 파일을 바꾼 뒤에 실패했다
    assert path.read_bytes() == before and not list(site.out.glob("*.tmp"))


def test_putting_back_does_not_undo_another_save(site, twelve, commit_fails):  # noqa: F811
    """기록을 저장하지 못해 되돌리는 사이에 온 다른 저장은 기다렸다가 저장된다."""
    other = threading.Thread(target=lambda: ask(site, "save_doc", doc={**twelve, "fields": twelve["fields"][:3]}))
    commit_fails(lambda: (other.start(), other.join(0.3)))
    assert "error" in ask(site, "save_doc", doc=confirm(twelve))[1]
    other.join(10)
    assert [(f["label"], f["status"]) for f in saved(twelve)["fields"]] == [(n, "review") for n in LABELS[:3]]


def test_save_after_a_failed_one_writes_both(site, twelve):  # noqa: F811
    path, first = Path(twelve["json_path"]), decided(twelve, "성명", "김하늘", "edited")
    before = path.read_bytes()
    block(accounts.db_path())
    assert "다시 해 보세요" in ask(site, "save_doc", doc=first)[1]["error"]
    assert path.read_bytes() == before and not list(site.out.glob("*.tmp"))
    con = sqlite3.connect(accounts.db_path())
    con.execute("DROP TRIGGER no_insert")
    con.close()
    assert ask(site, "save_doc", doc=decided(first, "주소", "가짜값1"))[1] == {"ok": None}
    (row,) = value_rows()
    assert (row["action"], row["target"]) == ("수정, 승인", f"{FORM} — 2칸: 성명, 주소")
    assert saved(twelve)["fields"][0]["value"] == "김하늘"


def test_failed_write_leaves_no_row(site, twelve, monkeypatch):  # noqa: F811
    def locked(*a):
        raise PermissionError(13, "잠김", "비밀 이름.json")
    before = Path(twelve["json_path"]).read_bytes()
    monkeypatch.setattr(Path, "replace", locked)
    said = ask(site, "save_doc", doc=confirm(twelve))[1]["error"]
    assert "저장할 수 없음" in said and "a.json" not in said and "비밀" not in said
    assert value_rows() == [] and Path(twelve["json_path"]).read_bytes() == before and not list(site.out.glob("*.tmp"))


def test_failed_save_does_not_change_the_trial_count(site, docs):  # noqa: F811
    paper = Path(docs[0]["files"][0])
    paper.parent.mkdir(parents=True)
    paper.write_bytes(b"x")
    done = confirm(docs[0])
    block(accounts.db_path())
    assert "error" in ask(site, "save_doc", doc=done)[1] and left() == 5
    for _ in range(2):
        ask(site, "exported", docs=[done])
    assert left() == 4


# ── 양식 바꿔 다시 읽기 ──
@pytest.fixture
def one(api):  # noqa: F811
    """갑이 읽고 성명을 고친 문서."""
    accounts.prepare()
    storage.save_custom_type("갑", ["성명"])
    storage.save_custom_type("을", ["성명"])
    api.step.release()
    with as_(GAP):
        read(api, "a.png")
        until(lambda: not api.queue)
        doc = next(e["doc"] for e in api.read_events()["events"] if e["type"] == "done")
        doc = {**doc, "doc_name": "을", "fields": [field("성명", "김하놀", "review")]}
        Path(doc["json_path"]).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        doc = decided(doc, "성명", "김하늘", "edited")
        api.save_doc(doc)
    return doc


def reread(api, doc, form="갑"):  # noqa: F811
    api.step.release()
    with as_(GAP):
        api.reread(doc, form)
        until(lambda: not api.queue)
        return [e for e in api.read_events()["events"] if e["type"] in ("done", "failed")][-1]


def test_reread_is_written_with_the_asker(api, one):  # noqa: F811
    lie = {**edit(one, "성명", history=[]), "history": [{"action": "거짓"}]}
    event = reread(api, lie)
    (entry,) = saved(one)["history"]
    assert (entry["by"], entry["action"], entry["before"], entry["after"]) == ("갑", "양식 바꿔 다시 읽기", "을", "갑")
    assert [(h["by"], h["after"]) for h in entry["fields"][0]["history"]] == [("갑", "김하늘")]
    assert event["doc"]["history"] == [entry]
    row, ident = value_rows()[0], api.results[one["json_path"]].id
    assert (row["account_id"], row["action"], row["target"], row["before"], row["after"], row["result_id"]) == (1, "양식 바꿔 다시 읽기", "을", "을", "갑", ident)
    assert saved(one)["result_id"] == ident
    reread(api, event["doc"] | {"doc_name": "갑"}, "")
    assert [h["after"] for h in saved(one)["history"]] == ["갑", "양식 없음"]


@pytest.mark.parametrize("when", ["넣을 때", "저장할 때"])
def test_reread_that_cannot_be_recorded_keeps_the_old_result(api, one, commit_fails, when):  # noqa: F811
    before = Path(one["json_path"]).read_bytes()
    block(accounts.db_path()) if when == "넣을 때" else commit_fails()
    event = reread(api, one)
    assert event["type"] == "failed" and "다시 해 보세요" in event["reason"]
    assert Path(one["json_path"]).read_bytes() == before


def test_reread_of_an_unknown_form_hides_the_name_the_ai_gave(api, one):  # noqa: F811
    """AI가 붙인 문서 이름에는 사람 이름이 섞일 수 있다. 결과 JSON에만 남는다."""
    doc = {**one, "doc_name": "홍가짜 위임장", "new_type": True}
    Path(doc["json_path"]).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    assert reread(api, doc)["type"] == "done"
    row = value_rows()[0]
    assert (row["action"], row["target"], row["before"], row["after"]) == ("양식 바꿔 다시 읽기", "양식 모름", "양식 모름", "갑")
    assert "홍가짜".encode() not in b"".join(p.read_bytes() for p in accounts.db_path().parent.glob("사무소.db*"))
    assert saved(doc)["history"][-1]["before"] == "홍가짜 위임장"


def test_cancelled_reread_leaves_no_row(api, one):  # noqa: F811
    before = value_rows()
    with as_(GAP):
        api.reread(one, "갑")
        api.cancel_all()
        until(lambda: not api.queue)
    assert value_rows() == before and "history" not in saved(one)


# ── 기록이 있는 칸을 뺀 요청 ──
def removed_entry(doc):
    return next(h for h in doc["history"] if h["action"] == "칸 빼기")


@pytest.mark.parametrize("how", ["칸을 뺌", "이름을 바꿈", "모두 뺌"])
def test_history_of_a_removed_field_is_kept(old, who, how):
    fields = {"칸을 뺌": old["fields"][1:], "이름을 바꿈": [{**old["fields"][0], "key": "딴것", "history": []}, old["fields"][1]], "모두 뺌": []}[how]
    doc, changes = stamp(old, {**old, "fields": fields}, who)
    entry = removed_entry(doc)
    assert entry["by"] == "김직원" and entry["fields"] == [{"label": "성명", "history": history(old, "성명")}]
    assert ("칸 빼기", ["성명"]) in [tuple(c) for c in changes]
    again, changes = stamp(doc, {**doc, "fields": fields}, who)
    assert again["history"] == doc["history"] and "칸 빼기" not in [c.action for c in changes]      # 다시 저장해도 또 적지 않는다


def test_removing_a_field_without_history_adds_nothing(old, who):
    """칸 고르기: 기록이 없는 칸은 빼도 잃을 것이 없다."""
    doc, changes = stamp(old, {**old, "fields": old["fields"][:1]}, who)
    assert "history" not in doc and changes == []


def test_reread_keeps_history_of_fields_left_out_of_the_request(api, one):  # noqa: F811
    reread(api, {**one, "fields": []})
    assert [(h["by"], h["after"]) for h in removed_entry(saved(one))["fields"][0]["history"]] == [("갑", "김하늘")]
    assert [h["action"] for h in saved(one)["history"]] == ["칸 빼기", "양식 바꿔 다시 읽기"]


def test_saving_while_rereading_does_not_lose_history(api, one):  # noqa: F811
    with as_(GAP):
        api.reread(one, "갑")
        api.save_doc(decided(one, "성명", "김하는", "edited"))
        api.step.release()
        until(lambda: not api.queue)
    (entry,) = saved(one)["history"]
    assert [h["after"] for h in entry["fields"][0]["history"]] == ["김하늘", "김하는"]


def test_two_fields_with_one_key_keep_their_history(old, who):
    """같은 key를 두 번 보낸 뒤 하나만 보내도 앞의 기록이 남는다."""
    one = {**old, "fields": [field("주소", "1", "review")]}
    twin, _ = stamp(one, {**one, "fields": [export.decide(one["fields"][0], "2", "edited"), one["fields"][0]]}, who)
    doc, changes = stamp(twin, one, who)
    assert "2" in [h["after"] for f in [*doc["fields"], *doc.get("history", [])] for h in f.get("history", [])] and changes
