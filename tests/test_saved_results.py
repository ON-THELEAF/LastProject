"""결과 암호화·7일 보관·다시 열기(FEAT-027·028·034, 결정 146). 값은 모두 가짜."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import web_api
from DB import accounts, audit, storage, vault
from DB.accounts import Account
from test_owner import read_doc, site  # noqa: F401
from test_split_reading import EUL, GAP, api, as_, until  # noqa: F401

BOSS = Account(1, "gap", "갑", "admin")      # 갑이 관리자인 경우


def ids(api, who):  # noqa: F811
    with as_(who):
        return [r["id"] for r in api.my_results()["rows"]]


def age(api, doc, days):  # noqa: F811
    """읽은 지 days일 지난 것으로 바꾼다."""
    path = doc["json_path"]
    old, _ = storage.read_result(Path(path))
    at = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    storage.save_result({**old, "read_at": at, "json_path": path})
    api.results[path] = api.results[path]._replace(read_at=at)
    api.touched.pop(path, None)


@pytest.fixture
def boss(site):  # noqa: F811
    accounts.prepare()
    accounts.add_account("gap", "갑", "admin", "12345678", first=True)
    accounts.add_account("eul", "을", "staff", "12345678", by=1)
    with accounts.connect(write=True) as db:
        db.execute("UPDATE accounts SET created_at = '2020-01-01T00:00:00'")      # 계정이 먼저 있고 그 뒤에 읽었다
    return site


# ── 잠그기 ──
def test_lock_hides_text_and_opens_again():
    data = vault.lock("김가짜 900101-1234567".encode())
    assert "김가짜".encode() not in data and b"900101" not in data
    assert vault.unlock(data).decode() == "김가짜 900101-1234567"


def test_broken_or_foreign_lock_is_refused():
    with pytest.raises(OSError):
        vault.unlock(b"not locked")
    data = bytearray(vault.lock(b"abc"))
    data[-1] ^= 1
    with pytest.raises(OSError):
        vault.unlock(bytes(data))


def test_result_file_has_no_readable_text(site):  # noqa: F811
    path = Path(site.gap["json_path"])
    assert path.suffix == ".bdr" and "a" != path.stem
    raw = path.read_bytes()
    assert b"fields" not in raw and b"a.png" not in raw
    assert storage.read_result(path)[0]["owner"] == 1


def test_nothing_is_written_when_locking_fails(site, monkeypatch):  # noqa: F811
    path = Path(site.gap["json_path"])
    before = path.read_bytes()

    def broken(data):
        raise OSError(5, "잠금 실패")
    monkeypatch.setattr(vault, "lock", broken)
    with as_(GAP), pytest.raises(ValueError, match="저장"):
        site.api.save_doc({**site.gap, "doc_name": "고친 이름"})
    assert path.read_bytes() == before and {p.suffix for p in path.parent.iterdir()} == {".bdr"}


def test_unreadable_result_is_not_overwritten(site):  # noqa: F811
    path = Path(site.gap["json_path"])
    path.write_bytes(b"broken")
    with as_(GAP), pytest.raises(ValueError, match="열 수 없"):
        site.api.save_doc(site.gap)
    assert path.read_bytes() == b"broken"


# ── 다시 열기 ──
def test_reopen_after_restart(boss):
    api2 = web_api.Api(boss.api.svc)
    assert ids(api2, GAP) == []
    api2.prepare_results()
    (mine,) = ids(api2, GAP)
    with as_(GAP, "새창"):
        doc = api2.open_result(mine)
        assert doc["fields"] == boss.gap["fields"] and doc["json_path"] == boss.gap["json_path"] and doc["files"] == []      # 원본은 지워졌다
        assert "owner" not in doc
        api2.save_doc({**doc, "doc_name": "이어서 고침"})
        assert api2.open_result(mine)["doc_name"] == "이어서 고침"
        assert api2.page_images(doc) == []


def test_account_made_after_the_result_is_not_its_owner(boss):
    """사무소.db를 새로 만들면 계정 번호가 1부터 다시 시작한다. 같은 번호를 받은 다른 사람이 앞사람의 결과를 열면 안 된다."""
    with accounts.connect(write=True) as db:
        db.execute("UPDATE accounts SET created_at = '2099-01-01T00:00:00' WHERE id = 2")
    api2 = web_api.Api(boss.api.svc)
    api2.prepare_results()
    assert ids(api2, EUL) == [] and len(ids(api2, GAP)) == 1
    with as_(BOSS):
        assert {r["owner"] for r in api2.all_results()["rows"]} == {"갑", "알 수 없음"}


def test_owner_and_read_day_cannot_be_changed_by_the_screen(site):  # noqa: F811
    path = Path(site.gap["json_path"])
    was = storage.read_result(path)[0]
    with as_(GAP):
        site.api.save_doc({**site.gap, "owner": 2, "read_at": "2099-01-01T00:00:00", "result_id": "x"})
    now = storage.read_result(path)[0]
    assert [now[k] for k in ("owner", "read_at", "result_id")] == [was[k] for k in ("owner", "read_at", "result_id")]


def test_staff_sees_and_opens_only_own(boss):
    (theirs,) = ids(boss.api, GAP)
    assert theirs not in ids(boss.api, EUL)
    for call in (boss.api.open_result, boss.api.delete_result):
        with as_(EUL), pytest.raises(ValueError, match="없어요"):
            call(theirs)
    assert Path(boss.gap["json_path"]).exists()


def test_admin_lists_and_deletes_but_never_opens(boss):
    with as_(BOSS):
        rows = {r["owner"]: r for r in boss.api.all_results()["rows"]}
        row = rows["을"]
        assert row["name"] == "b.png" and set(row) == {"id", "name", "form", "owner", "read_at", "expires", "mine"}      # 값은 없다
        assert row["form"] == "양식 모름"      # 등록되지 않은 이름에는 문서의 글자가 섞일 수 있다
        with pytest.raises(ValueError, match="없어요"):
            boss.api.open_result(row["id"])
        for name in ("save_doc", "masked_copy", "reread"):
            with pytest.raises(ValueError):
                getattr(boss.api, name)(boss.eul, **({"form": ""} if name == "reread" else {}))
        boss.api.delete_result(row["id"])
    assert not Path(boss.eul["json_path"]).exists() and ids(boss.api, EUL) == []
    log = audit.audit_list()[0]
    assert (log["login_id"], log["kind"], log["action"], log["result_id"]) == ("gap", "결과 값", "결과 삭제", row["id"])
    assert "을" in log["target"] and "b.png" not in json.dumps(log, ensure_ascii=False)
    with as_(EUL), pytest.raises(ValueError, match="이 계정으로 읽은"):      # 지운 결과가 저장으로 되살아나지 않는다
        boss.api.save_doc(boss.eul)
    assert not Path(boss.eul["json_path"]).exists()


def test_admin_check_uses_the_database_not_the_screen(boss):
    """권한을 잃은 관리자의 늦은 요청은 지우지 못한다."""
    (theirs,) = ids(boss.api, GAP)
    with as_(EUL._replace(role="admin")), pytest.raises(ValueError):
        boss.api.delete_result(theirs)
    assert Path(boss.gap["json_path"]).exists()


def test_owner_deletes_own_and_it_is_logged(boss):
    (mine,) = ids(boss.api, EUL)
    with as_(EUL):
        assert boss.api.delete_result(mine) == boss.eul["json_path"]      # 화면에 떠 있으면 거기서도 뺀다
    assert not Path(boss.eul["json_path"]).exists() and audit.audit_list()[0]["action"] == "결과 삭제"


def test_delete_without_a_log_is_undone(boss, monkeypatch):
    (mine,) = ids(boss.api, EUL)
    monkeypatch.setattr(audit, "record", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("기록 실패")))
    with as_(EUL), pytest.raises(RuntimeError):
        boss.api.delete_result(mine)
    assert Path(boss.eul["json_path"]).exists() and ids(boss.api, EUL) == [mine]


def test_last_window_to_open_is_the_one_that_saves(site):  # noqa: F811
    (mine,) = ids(site.api, GAP)
    with as_(GAP, "둘째"):
        doc = site.api.open_result(mine)
        site.api.save_doc(doc)
    with as_(GAP, "w1"), pytest.raises(ValueError, match="다른 창"):
        site.api.save_doc(site.gap)


# ── 7일 보관 ──
def test_deleted_seven_days_after_first_read(boss):
    age(boss.api, boss.gap, 7.01)
    age(boss.api, boss.eul, 6.5)
    assert ids(boss.api, GAP) == [] and not Path(boss.gap["json_path"]).exists()
    with as_(EUL):
        (row,) = boss.api.my_results()["rows"]
    assert row["soon"] and Path(boss.eul["json_path"]).exists()      # 확인이 남았어도 하루 전부터 알린다


def test_saving_does_not_extend_the_days(site):  # noqa: F811
    age(site.api, site.gap, 6.5)
    with as_(GAP):
        site.api.save_doc({**site.gap, "doc_name": "고침"})
        assert site.api.my_results()["rows"][0]["soon"]


def test_not_soon_before_the_last_day(site):  # noqa: F811
    age(site.api, site.gap, 5.9)
    with as_(GAP):
        assert not site.api.my_results()["rows"][0]["soon"]


def test_admin_list_does_not_say_soon(boss):
    age(boss.api, boss.eul, 6.5)
    with as_(BOSS):
        assert all("soon" not in r for r in boss.api.all_results()["rows"])


def test_result_on_screen_is_not_deleted_while_working(site):  # noqa: F811
    age(site.api, site.gap, 8)
    site.api.touched[site.gap["json_path"]] = web_api.time.monotonic()
    with as_(GAP):
        assert site.api.my_results()["rows"] == []      # 다시 열 수는 없다
        site.api.save_doc(site.gap)
    assert Path(site.gap["json_path"]).exists()


def test_keep_days_only_admin_and_logged(boss):
    from access import ACCESS
    assert ACCESS["set_keep_days"] == ACCESS["all_results"] == "admin"
    with as_(BOSS):
        for bad in (0, -1, 1.5, True, "7", 366):
            with pytest.raises(ValueError):
                boss.api.set_keep_days(bad)
        boss.api.set_keep_days(1)
        assert boss.api.all_results()["days"] == 1
    log = audit.audit_list()[0]
    assert (log["action"], log["before"], log["after"]) == ("보관 기간", "7일", "1일")


def test_broken_keep_days_file_deletes_nothing(boss):
    with as_(BOSS):
        boss.api.set_keep_days(30)
    storage.keep_path().write_text("{", encoding="utf-8")
    age(boss.api, boss.gap, 20)
    with as_(GAP), pytest.raises(ValueError, match="보관 기간"):
        boss.api.my_results()
    assert Path(boss.gap["json_path"]).exists()


# ── 옛 글자 파일 옮기기 ──
def old_file(out, name="옛 문서.json", **more):
    out.mkdir(parents=True, exist_ok=True)
    doc = {"source": ["옛 문서.png"], "files": ["C:/x/옛 문서.png"], "doc_name": "가짜", "fields": [{"key": "성명", "label": "성명", "kind": "name", "value": "김가짜", "status": "auto"}], **more}
    (out / name).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return doc


def test_old_plain_files_are_locked_then_removed(boss):
    out = Path(boss.gap["json_path"]).parent
    doc = old_file(out)
    (out / "다른 파일.json").write_text('{"a": 1}', encoding="utf-8")      # 결과가 아닌 파일은 두고
    (out / "깨짐.json").write_text('{', encoding="utf-8")
    api2 = web_api.Api(boss.api.svc)
    assert api2.prepare_results() == {"moved": 1, "failed": 0}
    assert sorted(p.name for p in out.glob("*.json")) == ["깨짐.json", "다른 파일.json"]
    with as_(BOSS):
        row = next(r for r in api2.all_results()["rows"] if r["name"] == "옛 문서.png")
        assert row["owner"] == "알 수 없음" and not row["mine"]
        with pytest.raises(ValueError):
            api2.open_result(row["id"])      # 주인을 모르는 결과는 아무도 열지 못한다
    path = next(Path(p) for p, r in api2.results.items() if r.id == row["id"])
    assert storage.read_result(path)[0]["fields"] == doc["fields"]
    assert api2.prepare_results() == {"moved": 0, "failed": 0}


def test_old_file_goes_to_the_person_in_the_log(boss):
    with audit.logged(EUL, "결과 값", "수정", "가짜", result_id="abc123"):
        pass
    old_file(Path(boss.gap["json_path"]).parent, result_id="abc123")
    api2 = web_api.Api(boss.api.svc)
    api2.prepare_results()
    with as_(EUL):
        assert api2.open_result("abc123")["fields"][0]["value"] == "김가짜"


def test_old_file_stays_when_the_lock_does_not_open(boss, monkeypatch):
    out = Path(boss.gap["json_path"]).parent
    old_file(out)
    count = len(list(out.glob("*.bdr")))
    real = vault.unlock
    monkeypatch.setattr(vault, "unlock", lambda d: real(d).replace("김가짜".encode(), "박가짜".encode()))
    api2 = web_api.Api(boss.api.svc)
    assert api2.prepare_results() == {"moved": 0, "failed": 1}
    assert (out / "옛 문서.json").exists() and len(list(out.glob("*.bdr"))) == count


def test_deleted_account_keeps_results_for_admin(boss):
    boss.api.forget_uploads(2, deleted=True)
    with as_(BOSS):
        accounts.delete_account(2, by=1)
        assert any(r["owner"] == "지운 계정" for r in boss.api.all_results()["rows"])
