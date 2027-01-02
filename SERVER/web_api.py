"""웹 화면(Front/src/) ↔ DesktopService. 화면은 POST /api/<이름> 에 JSON을 보내고 {"ok": 값} 또는 {"error": 한국어 문구}를 받는다.

브라우저는 파일 경로를 모르므로 파일은 /api/upload 로 내용을 보내 이 PC의 작업 폴더에 둔 뒤 그 경로를 쓴다.
내보낸 엑셀은 내용(bytes)만 돌려주고 브라우저가 저장한다(결정 89).
화면은 access.ACCESS 표에 있는 이름만 부를 수 있다(새 공개 메서드는 표에도 적는다). 화면이 보낸 경로는 _uploaded·_check_result_path로 확인한 뒤에만 연다(결정 96).
"""
import base64
import hashlib
import html
import logging
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import uuid
import zipfile
from datetime import date, datetime, timedelta
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, NamedTuple

import numpy as np
from PySide6.QtCore import Qt

from Fuc.redact.redact import check_mask, copy_name, mask_value
from Fuc.view.view import image_payload
from DB import accounts, audit, result_log, storage
from access import caller
import checking
import doc_checks
import making

log = logging.getLogger(__name__)
# resolve: LOCALAPPDATA가 링크로 옮겨진 PC에서 엔진이 돌려주는 실제 경로와 글자가 같게
UPLOADS = (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "BridgeDocs" / "uploads").resolve()
INBOX_KEEP_SECONDS = 24 * 60 * 60
RETRY_SECONDS = (0.2, 0.5, 1, 2, 5)      # 지우지 못한 원본을 다시 지울 때까지 쉬는 시간


def docx_paragraphs(path: Path) -> list[str]:
    """워드 문서 본문의 문단 글자들(표 안 문단 포함, 순서대로). 문서 관리 미리보기용.
    shortcut: 문단 글자만 보여 준다(표·그림 모양은 없음). 모양까지 필요하면 Word로 PDF를 만들어 그린다."""
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    paras = re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)
    texts = ["".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", p)) for p in paras]
    return [html.unescape(t) for t in texts if t.strip()]


def _plain(path) -> Path:
    """'..'을 푼 절대 경로. resolve()와 달리 디스크나 네트워크(\\\\다른PC\\…)를 건드리지 않고 글자로만 푼다."""
    return Path(os.path.abspath(path))


def _is_day(text) -> bool:
    """YYYY-MM-DD이고 달력에 있는 날짜인지. 기록의 시각과 글자로 견주므로 다른 모양(20260101)은 받지 않는다."""
    try:
        return date.fromisoformat(text).isoformat() == text
    except (TypeError, ValueError):
        return False


REREAD = "양식 바꿔 다시 읽기"
DELETED = "결과 삭제"
IN_USE_SECONDS = accounts.SESSION_SECONDS      # 이 안에 읽거나 연 결과는 화면에 떠 있는 것으로 보고 저절로 지우지 않는다
OWN = ("result_id", "owner", "read_at", "checks")      # 결과 파일에 서버가 적는 것. 화면에는 보내지 않고, 화면이 보낸 것도 쓰지 않는다
NO_RESULT = "저장된 결과가 없어요 — 목록을 새로 고쳐 주세요"
AUDIT_KINDS = ("양식", "계정", "결과 값", "문서 만들기", "문서 검증")
AUDIT_PAGE = 100
DROPPED = {"type": "dropped"}      # 되돌린 읽기의 소식. 화면은 모르는 종류를 넘긴다


@dataclass
class Inbox:
    """창 하나의 읽기 소식함."""
    events: list[dict] = field(default_factory=list)
    base: int = 0       # events 맨 앞의 번호. 화면이 받은 소식은 지우고 이 번호만 올린다
    polled: float = field(default_factory=time.monotonic)      # 화면이 마지막으로 물은 때


class News(dict):
    """소식 하나. of: 어느 작업의 소식인지(화면에는 보내지 않는다)."""
    of: object = None


class Result(NamedTuple):
    """읽은 결과의 주인과 읽은 때."""
    owner: int | None      # 계정 번호. 로그인이 생기기 전의 결과는 None
    id: str
    read_at: str

    def marks(self) -> dict:
        return {"result_id": self.id, "owner": self.owner, "read_at": self.read_at}


def _form_text(fields: list[dict]) -> str:
    """변경 기록에 적을 양식의 칸. 서식의 인쇄 글자(words·printed)는 적지 않는다."""
    return f"칸 {len(fields)}개, 상자 {sum(f.get('box') is not None for f in fields)}개: {', '.join(f['label'].strip() for f in fields)}"


def _me() -> tuple[int, str]:
    who = caller.get()
    return who.account.id, who.window


class Api:
    def __init__(self, svc):
        self.svc = svc
        self.inbox: dict[tuple[int, str], Inbox] = {}      # (계정, 창)마다 읽기 작업 소식
        self.queue: list = []                 # 끝나지 않은 읽기 작업(ReadJob). 맨 앞만 읽고 뒤는 기다린다
        self.results: dict[str, Result] = {}      # 결과의 json_path마다. 켤 때 결과 파일에서 다시 채운다(prepare_results)
        self.touched: dict[str, float] = {}       # 결과마다 마지막으로 읽거나 열거나 저장한 때
        self.holder: dict[str, tuple[int, str]] = {}      # 다시 연 결과마다 마지막으로 연 (계정, 창). 그 창만 저장한다
        self.unreadable = self.plain = 0      # 켤 때 열지 못한 결과 파일 수, 잠그지 못해 그대로 둔 옛 글자 파일 수
        self._turn = threading.Condition()    # inbox·queue·results·shelf·_ocr_busy는 이것을 잡고 바꾼다
        self._ocr_busy = False                # 읽기가 아닌 일(가린 사본·빈 서식)이 OCR을 쓰는 중
        self.shelf: dict[int, int] = {}       # 계정마다 지금 올린 파일을 두는 자리의 번호. 지울 때 올려, 다시 로그인해 올린 것과 섞이지 않게 한다
        self.blank: dict[int, list] = {}      # 계정마다 마지막으로 올린 빈 서식의 쪽 이미지(상자 제안용, 메모리에만)
        self._forms = threading.Lock()        # 양식은 한 번에 하나만 바꾼다: 기록에 적은 이름과 칸이 실제로 바뀐 것과 같게
        self._saving = threading.Lock()       # 있던 결과 JSON은 한 번에 하나만 읽고 고쳐 쓴다. DB 쓰기보다 먼저 잡는다
        self.maker = making.Maker(lambda: UPLOADS / "만들기")      # 계정 폴더(숫자)와 겹치지 않는다
        # 켤 때마다 지난번 올린 파일을 지운다: 다시 연 결과는 값과 상태만 보이고 쪽 그림은 없다(결정 146)
        shutil.rmtree(UPLOADS, ignore_errors=True)

    # ── 파일 받기 ──
    def save_upload(self, batch: str, name: str, data: bytes) -> str:
        batch = "".join(c for c in batch if c.isalnum())[:40] or uuid.uuid4().hex
        name = Path(name).name.strip() or "file"         # 경로 글자를 빼서 작업 폴더 밖에 못 쓰게
        with self._turn:
            folder = self._shelf(_me()[0]) / batch
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / name
        try:
            with open(target, "xb") as f:
                f.write(data)
        except FileExistsError:         # 이름이 같은 다른 파일: 앞 문서를 덮어쓰지 않게 폴더를 따로 쓴다
            return self.save_upload(uuid.uuid4().hex, name, data)
        return str(target)

    def _shelf(self, account_id: int) -> Path:
        return UPLOADS / str(account_id) / str(self.shelf.get(account_id, 0))

    def forget_uploads(self, account_id: int, deleted: bool = False) -> None:
        """이 계정으로 로그인한 창이 하나도 없으면 읽기를 모두 취소하고 올린 원본과 소식을 지운다. 서버만 부른다(화면이 부르는 표에 없음).
        deleted: 계정을 지웠다. 결과는 보관 기간까지 남고 관리자가 지울 수 있다.
        읽기가 멈춘 뒤에 지우며 기다리지 않고 돌아온다."""
        # 한 번에: 세션이 없는 것을 본 뒤 다시 로그인해 올린 파일과 맡긴 읽기는 건드리지 않는다
        with self._turn:
            if not deleted and accounts.has_session(account_id):
                return
            self.blank.pop(account_id, None)
            self.maker.drop(account_id)
            jobs = [j for j in self.queue if j.owner[0] == account_id]
            boxes = [b for k, b in self.inbox.items() if k[0] == account_id]
            folder = self._shelf(account_id)
            # 화면은 401을 받은 업로드를 다시 로그인한 뒤 같은 묶음과 이름으로 다시 보낸다: 지울 자리에 새것이 들어오지 않게
            self.shelf[account_id] = self.shelf.get(account_id, 0) + 1

        def run() -> None:
            with self._turn:
                self._cancel(jobs)
                self._turn.wait_for(lambda: not any(j in self.queue for j in jobs))
                busy = {j.owner for j in self.queue}
                self.inbox = {k: b for k, b in self.inbox.items() if k in busy or not any(b is x for x in boxes)}
            for wait in (0, *RETRY_SECONDS):      # 막 시작했다가 되돌린 읽기가 원본을 열고 있으면 Windows는 지우지 못한다
                time.sleep(wait)
                shutil.rmtree(folder, ignore_errors=True)
                if not folder.exists():
                    return
            log.warning("계정 %s이 올린 파일을 모두 지우지 못했어요. 프로그램을 끝낼 때 다시 지워요", account_id)      # 이름에 사람 이름이 있을 수 있어 적지 않는다
        threading.Thread(target=run, daemon=True).start()

    # ── 상태 ──
    def status(self) -> dict:
        return self.svc.status()

    # ── 문서 읽기 ──
    def preview_groups(self, files: list[str]) -> list[list[str]]:
        """쪽 번호(_p1, _p2)로 한 문서가 되는 파일 묶음. 읽기 전에 화면이 보여 주고 확인받는다(SPEC-006)."""
        self._uploaded(files)
        return [[str(f) for f in g["files"]] for g in self.svc.preview_groups(files)["groups"]]

    def read_start(self, files: list[str], separate: list[str] = ()) -> int:
        """separate: 직원이 묶음을 푼 파일들. 이 파일들은 하나씩 따로 읽는다."""
        self._uploaded(files)
        ok, bad = self.svc._check_read(files)       # 읽을 파일이 없거나 모델이 없으면 ValueError
        job = self.svc._make_job(ok, self.svc.default_out_dir(), False)
        job.groups = [h for g in job.groups for h in ([[f] for f in g] if str(g[0]) in separate else [g])]
        job.rejected = [(Path(f).name, r) for f, r in bad]
        job.save = lambda target, r: self._save_new(job.owner[0], target, r)
        return self._run(job)

    def _save_new(self, owner: int, target: Path, r: dict) -> dict:
        if r.get("error"):      # 읽지 못한 문서는 남기지 않는다
            return r
        result = Result(owner, secrets.token_hex(), datetime.now().isoformat(timespec="seconds"))
        storage.save_result({**r, **result.marks(), "json_path": str(target)})
        with self._turn:      # 소식보다 먼저: 화면이 받자마자 저장해도 주인을 안다
            self.results[str(target)] = result
            self.touched[str(target)] = time.monotonic()
        return r

    def reread(self, doc: dict, form: str) -> int:
        """확인 화면에서 양식을 바꿔 다시 읽는다(결정 42). form="": 양식 없음(AI로 읽기). 결과는 같은 JSON에 덮어쓴다."""
        if form and form not in self.svc.custom_types():
            raise ValueError(f"'{form}' 양식이 없어요")
        result, who = self._check_result_path(doc), caller.get().account
        paths = self._uploaded(doc["files"])
        # _check_read는 모두 없으면 서버의 폴더 경로가 든 문구로 거절한다: 그 앞에서 본다
        ok, bad = self.svc._check_read(doc["files"]) if all(p.is_file() for p in paths) else ([], paths)
        if bad:
            raise ValueError("원본 파일이 없어 다시 읽을 수 없어요 — 파일을 다시 넣어 주세요")
        job = self.svc._make_job(ok, self.svc.default_out_dir(), False, form)
        job.groups, job.target = [ok], doc["json_path"]
        with self._saving:
            old, _ = storage.read_result(Path(job.target))
        if old is None or result_log.stamp(old, doc, who)[1]:      # 아직 저장하지 않은 확정·수정: 먼저 저장해 기록에 남긴다
            self.save_doc(doc)
            old = old or doc
        entry = {"at": datetime.now().isoformat(timespec="seconds"), "by": who.name, "action": REREAD,
                 "before": (old or {}).get("doc_name") or doc["doc_name"], "after": form or "양식 없음"}
        name = result_log.form_name(old or doc)
        # 읽기 스레드에는 부른 사람이 없어 여기서 정해 둔다. 취소하거나 실패한 읽기는 기록하지 않게 저장할 때 적는다
        job.save = lambda target, r: self._save_reread(job, target, r, entry, result, lambda: self._change(
            who, "결과 값", REREAD, name, name, entry["after"], result_id=result.id))
        return self._run(job)

    def _save_reread(self, job, target: Path, r: dict, entry: dict, result: Result, change) -> dict:
        """다시 읽은 결과를 기록과 함께 저장한다. 못 하면 ValueError이고 앞의 결과가 그대로 남는다."""
        if r.get("error"):
            return r
        job.answered.wait()      # 맡겼다고 답하기 전에 저장하면, 그사이 로그인이 끝난 화면에는 옛 값이 남고 파일만 바뀐다
        if job.dropped:
            raise ValueError("로그인이 끝나 저장하지 않았어요")
        try:
            with self._saving:
                old, data = storage.read_result(target)
                # 다시 읽으면 칸이 새로 만들어지므로, 지금까지 확정·수정한 기록은 문서 기록에 옮겨 둔다(FEAT-037)
                entry = {**entry, "fields": [{"label": f.get("label"), "history": f["history"]} for f in (old or {}).get("fields", []) if f.get("history")]}
                r = {**r, "history": [*(old or {}).get("history", []), entry]}
                storage.save_result({**r, **result.marks(), "json_path": str(target)}, change(), data)
        except sqlite3.Error as err:
            log.error("다시 읽은 결과의 변경 기록을 저장하지 못했어요(%s)", type(err).__name__)
            raise ValueError(f"{accounts.db_path().name} 파일을 읽거나 쓰지 못했어요 — 잠시 뒤 다시 해 보세요") from err
        return r

    def form_names(self) -> list[str]:
        return list(self.svc.custom_types())

    def _run(self, job) -> int:
        job.owner, job.left, job.started = _me(), len(job.groups), False      # left: 아직 끝나지 않은 문서 수, started: 차례가 왔는지
        job.tag, job.dropped = object(), False      # 소식에 작업을 직접 달면 끝난 작업이 메모리에서 풀리지 않는다
        job.answered = threading.Event()      # 맡긴 요청에 답할 차례가 됐는지(settle). 서버를 거치지 않고 부르면 기다릴 답이 없다
        if (jobs := caller.get().jobs) is None:
            job.answered.set()
        end = {"type": "finished", "ok": 0, "fail": 0}

        def add(e: dict, docs: int = 0) -> None:
            with self._turn:
                news = News(DROPPED if job.dropped else e)
                news.of = job.tag
                self.inbox[job.owner].events.append(news)
                job.left -= docs
                if docs:        # 기다리는 창에 앞의 문서 수를 다시 알린다
                    self._turn.notify_all()

        def done(d: dict) -> None:
            add({"type": "done", "doc": d}, 1)
        job.progress.connect(lambda t: add({"type": "progress", "text": t}), Qt.DirectConnection)
        job.doc_done.connect(done, Qt.DirectConnection)
        job.doc_failed.connect(lambda n, r: add({"type": "failed", "name": n, "reason": r, "files": [str(p) for p in job.current]}, 1 if job.current else 0), Qt.DirectConnection)
        job.skipped.connect(lambda fs: add({"type": "skipped", "files": fs}, 1), Qt.DirectConnection)
        job.finished.connect(lambda a, b: end.update(ok=a, fail=b), Qt.DirectConnection)

        def run():
            try:
                self._wait_turn(job, add)
                job.run()
            finally:        # 예외로 끝나도 뒤의 작업과 저장이 막힌 채로 남지 않게
                with self._turn:        # 한 번에: 화면이 finished를 받았으면 줄에서도 이미 빠져 있다
                    self.queue.remove(job)
                    add(end)
                    self._turn.notify_all()
                for s in (job.progress, job.doc_done, job.doc_failed, job.skipped, job.finished):
                    s.disconnect()      # 연결이 남으면 끝난 작업과 문서 값(다시 읽기의 변경 기록)이 메모리에서 풀리지 않는다
        with self._turn:
            keep = {j.owner for j in self.queue}
            old = time.monotonic() - INBOX_KEEP_SECONDS
            self.inbox = {k: b for k, b in self.inbox.items() if k in keep or b.polled > old}
            self.inbox.setdefault(job.owner, Inbox())
            threading.Thread(target=run, daemon=True).start()
            self.queue.append(job)      # 스레드가 시작된 뒤에: 시작하지 못한 작업이 줄을 막지 않게(스레드는 _turn을 기다린다)
        if jobs is not None:
            jobs.append(job)
        return len(job.groups) + len(job.rejected)

    def take_back(self, jobs: list) -> None:
        """맡겼다고 답하지 못한 읽기를 되돌린다. 서버만 부른다. 화면은 모르는 작업이므로, 그 소식이 다음 읽기를 끝난 것으로 보이게 하지 않는다.
        소식을 빼면 화면이 받은 번호와 어긋나므로 자리는 남긴다."""
        tags = [j.tag for j in jobs]
        with self._turn:
            for job in jobs:
                job.dropped = True
                box = self.inbox.get(job.owner)
                if box:
                    box.events = [News(DROPPED) if getattr(e, "of", None) in tags else e for e in box.events]
            self._cancel(jobs)

    @staticmethod
    def settle(jobs: list) -> None:
        """이 요청이 맡긴 읽기를 되돌릴지 정해졌다: 다시 읽은 결과를 저장해도 된다. 서버만 부른다."""
        for job in jobs:
            job.answered.set()

    def _wait_turn(self, job, add) -> None:
        """줄의 맨 앞이 될 때까지 기다린다. 취소된 작업은 모델을 쓰지 않으므로 기다리지 않는다."""
        said = 0
        with self._turn:
            while not job.cancelled and (self._ocr_busy or self.queue[0] is not job):
                ahead = sum(j.left for j in self.queue[:self.queue.index(job)])
                # 창의 맨 앞 작업만 알린다: 같은 창이 읽는 중이면 그 진행 문구를 덮지 않게
                if ahead and ahead != said and next(j for j in self.queue if j.owner == job.owner) is job:
                    add({"type": "progress", "text": f"앞에 문서 {ahead}건이 있어요", "ahead": ahead})
                    said = ahead
                self._turn.wait()
            job.started = True

    @property
    def rereading(self) -> set[str]:
        """양식을 바꿔 다시 읽는 중인 결과 JSON."""
        with self._turn:
            return {j.target for j in self.queue if j.target}

    def read_events(self, since: int = 0) -> dict:
        """이 창의 소식. since 앞의 것은 화면이 받은 것으로 보고 지운다. gone: 이어받을 수 없음(소식함이 없거나 번호가 맞지 않음)."""
        with self._turn:
            box = self.inbox.get(_me())
            if box is None:
                return {"events": [], "next": 0, "gone": True}
            box.polled = time.monotonic()
            end = box.base + len(box.events)
            if not box.base <= since <= end:
                return {"events": [], "next": end, "gone": True}
            del box.events[:since - box.base]
            box.base = since
            return {"events": list(box.events), "next": end, "gone": False}

    def cancel_all(self) -> None:
        """이 창이 맡긴 읽기를 모두 취소한다."""
        me = _me()
        with self._turn:
            self._cancel([j for j in self.queue if j.owner == me])

    def _stop_everyone(self) -> None:
        """프로그램을 닫을 때: 부른 사람 없이 모두의 읽기와 문서 만들기를 멈춘다."""
        with self._turn:
            self._cancel(self.queue)
        self.maker.stop_all()

    def _cancel(self, jobs: list) -> None:
        for job in jobs:
            job.cancel()
        self._turn.notify_all()     # 줄에서 기다리던 작업은 바로 끝난다

    def cancel_current(self, path: str) -> None:
        """이 창이 맡긴 문서(첫 파일 경로) 하나만 취소한다. 대기 문서는 계속 읽는다(SPEC-013)."""
        me = _me()
        with self._turn:
            for job in self.queue:
                if job.owner != me:
                    continue
                if job.started:
                    job.skip.add(path)
                    continue
                # 차례가 오지 않은 작업: 앞사람을 기다리지 않고 바로 뺀다
                gone = [g for g in job.groups if str(g[0]) == path]
                job.groups = [g for g in job.groups if g not in gone]
                for g in gone:
                    job.skipped.emit([str(p) for p in g])
                if not job.groups:
                    self._cancel([job])

    def page_images(self, doc: dict) -> list[dict]:
        if doc.get("files"):
            self._uploaded(doc["files"])
        return self.svc.page_images(doc, 1240)      # A4 150dpi 너비: 값 자리를 확대해도 읽히게

    def decide(self, field: dict, value: str, status: str, as_written: bool = False) -> dict:
        return self.svc.decide(field, value, status, as_written)

    def value_problem(self, field: dict, value: str) -> str:
        return self.svc.value_problem(field, value)

    def decide_all(self, doc: dict) -> dict:
        return self.svc.decide_all(doc)

    def parse_value(self, kind: str, value: str) -> dict:
        clean, err = self.svc.parse_value(kind, value)
        return {"value": clean, "error": err}

    def unpicked(self) -> dict:
        return self.svc.unpicked()

    def save_unpicked(self, off: dict) -> None:
        self.svc.save_unpicked(off)

    def _check_result_path(self, doc: dict) -> Result:
        """화면이 보낸 저장 자리가 결과 폴더의 JSON이고 이 직원이 읽은 결과일 때만 쓴다(다른 파일이나 남의 결과를 망가뜨리지 않게)."""
        p = _plain(doc["json_path"])
        if p.parent != _plain(self.svc.default_out_dir()) or p.suffix != ".bdr":
            raise ValueError("결과 폴더 밖에는 저장할 수 없어요")
        result = self.results.get(doc["json_path"])
        if result is None or result.owner != _me()[0]:      # 없는 것과 남의 것을 같은 문구로: 남의 결과가 있는지 알리지 않는다
            raise ValueError("이 계정으로 읽은 문서가 아니에요 — 문서를 다시 넣어 읽어 주세요")
        if self.holder.get(doc["json_path"], _me()) != _me():      # 두 창이 번갈아 저장해 서로의 확인을 덮어쓰지 않게
            raise ValueError("다른 창에서 다시 연 문서예요 — 그 창에서 이어서 확인하세요")
        self.touched[doc["json_path"]] = time.monotonic()
        return result

    def save_doc(self, doc: dict) -> None:
        """누가·언제는 서버가 적는다(FEAT-037). 값이나 상태가 바뀌지 않은 저장은 기록하지 않는다."""
        who = caller.get().account
        self._check_result_path(doc)
        if doc["files"]:      # 다시 연 결과는 원본이 없다
            self._uploaded(doc["files"])        # 남의 원본 경로가 내 결과에 적혀 남지 않게
        with self._saving:
            result = self._check_result_path(doc)      # 기다리는 사이에 지운 결과를 되살리지 않게 다시 본다
            old, data = storage.read_result(Path(doc["json_path"]))
            doc, changes = result_log.stamp(old, doc, who)
            change = self._change(who, "결과 값", *result_log.summary(old or doc, changes), result_id=result.id) if changes else None
            checks = {"checks": old["checks"]} if old and "checks" in old else {}      # 검증 결과는 서버가 적은 것만
            self.svc.save_doc({**{k: v for k, v in doc.items() if k not in OWN}, **checks, **result.marks()}, change, data)

    # ── 저장된 결과(FEAT-027·028·034, 결정 146). 여는 것은 읽은 사람만, 관리자는 목록과 삭제만 ──
    def prepare_results(self) -> dict:
        """프로그램을 켤 때 한 번(계정 파일을 준비한 뒤): 저장된 결과의 주인을 읽고, 옛 글자 파일을 잠그고, 기간이 지난 것을 지운다."""
        out = Path(self.svc.default_out_dir())
        self.unreadable = self.plain = moved = 0
        since = accounts.created()
        for path in out.glob("*.bdr"):
            try:
                doc, _ = storage.read_result(path)
                owner, read_at = doc["owner"], datetime.fromisoformat(doc["read_at"]).isoformat()
                # 계정 파일을 새로 만들면 번호가 1부터 다시 시작한다: 읽은 뒤에 생긴 계정은 같은 번호라도 주인이 아니다
                self.results[str(path)] = Result(owner if since.get(owner, "9") <= read_at else None, doc["result_id"], read_at)
            except (ValueError, KeyError, TypeError):
                self.unreadable += 1
        for path in out.glob("*.json"):
            try:
                moved += self._lock_old(path)
            except (OSError, ValueError, sqlite3.Error) as err:      # 파일 이름에 사람 이름이 있을 수 있어 적지 않는다
                self.plain += 1
                log.error("옛 결과 파일을 잠그지 못해 그대로 두었어요(%s)", type(err).__name__)
        try:
            self._sweep()
        except ValueError as err:
            log.error("%s", err)
        return {"moved": moved, "failed": self.plain}

    def _lock_old(self, old: Path) -> bool:
        """옛 글자 파일 하나를 잠근 파일로 옮긴다. 다시 열어 같은지 본 뒤에만 옛 파일을 지운다. 결과가 아닌 파일이면 그대로 두고 False.
        지금까지 다시 열 방법이 없었으므로 보관 기간은 옮긴 날부터 센다."""
        data = old.read_bytes()
        doc = storage.parse_result(data)
        if doc is None or "source" not in doc:
            return False
        digest = hashlib.sha256(data).hexdigest()      # 도중에 꺼졌다가 다시 옮겨도 같은 자리
        path = old.with_name(f"{digest}.bdr")
        ident = doc.get("result_id")
        if not isinstance(ident, str) or any(r.id == ident for p, r in self.results.items() if p != str(path)):
            ident = digest
        result = self.results.get(str(path)) or Result(audit.first_account(ident), ident, datetime.now().isoformat(timespec="seconds"))
        locked = {**doc, **result.marks()}
        if not path.exists():
            storage.save_result({**locked, "json_path": str(path)})
        if storage.read_result(path)[0] != locked:
            if str(path) not in self.results:
                path.unlink()
            raise ValueError("잠근 파일이 옛 파일과 달라요")
        self.results[str(path)] = result
        old.unlink()
        return True

    @staticmethod
    def _expires(result: Result, days: int) -> datetime:
        return datetime.fromisoformat(result.read_at) + timedelta(days=days)

    def _sweep(self) -> int:
        """처음 읽은 날부터 보관 기간이 지난 결과를 지운다. 화면에 떠 있을 수 있는 것은 다음에 지운다. -> 보관하는 날 수"""
        days = storage.keep_days()
        with self._saving:
            busy = self.rereading
            for path, result in list(self.results.items()):
                used = time.monotonic() - self.touched.get(path, -IN_USE_SECONDS) < IN_USE_SECONDS
                if used or path in busy or datetime.now() < self._expires(result, days):
                    continue
                try:
                    Path(path).unlink(missing_ok=True)
                    self._forget(path)
                except OSError as err:
                    log.warning("보관 기간이 지난 결과를 지우지 못했어요(%s). 다음에 다시 지워요", type(err).__name__)
        return days

    def _forget(self, path: str) -> None:
        for known in (self.results, self.touched, self.holder):
            known.pop(path, None)

    def _rows(self, results: list[tuple[str, Result]], days: int) -> Iterator[tuple[dict, dict, Result]]:
        """새것부터 (줄, 문서, 주인). 기간이 지난 것은 뺀다. 열지 못한 문서는 빈 것으로.
        shortcut: 볼 때마다 결과 파일을 모두 연다(7일치 수백 개까지), 느려지면 이름과 남은 칸 수를 기억해 둔다."""
        for path, result in sorted(results, key=lambda x: x[1].read_at, reverse=True):
            end = self._expires(result, days)
            if datetime.now() >= end:
                continue
            try:
                doc = storage.read_result(Path(path))[0] or {}
            except ValueError:
                doc = {}
            name = ", ".join(Path(s).name for s in doc.get("source") or []) or "열 수 없는 결과"
            yield {"id": result.id, "name": name, "read_at": result.read_at, "expires": end.isoformat(timespec="seconds")}, doc, result

    def my_results(self) -> dict:
        """내가 읽은 결과. soon: 하루 안에 지워진다, left: 확인 필요 칸 수."""
        days, me = self._sweep(), _me()[0]
        rows = [{**row, "form": doc.get("doc_name") or "", "left": self.svc.review_left([doc]) if doc else 0,
                 "soon": datetime.fromisoformat(row["expires"]) - datetime.now() <= timedelta(days=1)}
                for row, doc, _ in self._rows([x for x in list(self.results.items()) if x[1].owner == me], days)]
        return {"rows": rows, "days": days}

    def all_results(self) -> dict:
        """사무소의 모든 결과(관리자만). 읽은 값은 보내지 않는다. unreadable·plain: 켤 때 열지 못한 파일과 잠그지 못한 옛 파일 수."""
        days, me = self._sweep(), _me()[0]
        names = {a.id: a.name for a in accounts.list_accounts()}
        rows = [{**row, "form": result_log.form_name(doc), "mine": r.owner == me,
                 "owner": "알 수 없음" if r.owner is None else names.get(r.owner, "지운 계정")} for row, doc, r in self._rows(list(self.results.items()), days)]
        return {"rows": rows, "days": days, "unreadable": self.unreadable, "plain": self.plain}

    def _find(self, id: str) -> tuple[str, Result] | tuple[None, None]:
        return next(((p, r) for p, r in list(self.results.items()) if r.id == id), (None, None))

    def open_result(self, id: str) -> dict:
        """내가 읽은 결과를 다시 연다. 관리자도 남의 것은 열 수 없다. 마지막으로 연 창만 저장할 수 있다."""
        days = self._sweep()
        with self._saving:
            path, result = self._find(id)
            if not result or result.owner != _me()[0] or datetime.now() >= self._expires(result, days):      # 없는 것과 남의 것을 같은 문구로
                raise ValueError(NO_RESULT)
            if path in self.rereading:
                raise ValueError("양식을 바꿔 다시 읽는 중인 문서예요 — 끝난 뒤 열어 주세요")
            doc = storage.read_result(Path(path))[0]
            if doc is None:
                raise ValueError(NO_RESULT)
            self.holder[path], self.touched[path] = _me(), time.monotonic()
        files = doc.get("files") or []
        try:
            there = all(p.is_file() for p in self._uploaded(files))
        except ValueError:
            there = False
        return {**{k: v for k, v in doc.items() if k not in OWN}, "files": files if there else [], "json_path": path}

    def delete_result(self, id: str) -> str:
        """내 결과를 지우거나, 관리자가 누구의 결과든 지운다. 누가 지웠는지 기록한다. -> 지운 json_path(화면에서도 빼게)"""
        who = caller.get().account
        with self._saving:
            path, result = self._find(id)
            if not result or (result.owner != who.id and who.role != "admin"):
                raise ValueError(NO_RESULT)
            if path in self.rereading:
                raise ValueError("양식을 바꿔 다시 읽는 중인 문서예요 — 끝난 뒤 지워 주세요")
            file = Path(path)
            data = file.read_bytes() if file.exists() else None
            try:
                form = result_log.form_name(storage.read_result(file)[0] or {})
            except ValueError:
                form = result_log.UNKNOWN
            mine = result.owner == who.id
            owner = who.name if mine else next((a.name for a in accounts.list_accounts() if a.id == result.owner), "지운 계정이나 알 수 없는 사람")
            with self._change(who, "결과 값", DELETED, f"{form} — {owner} 님이 읽은 결과", result_id=id, admin=not mine) as undo:
                file.unlink(missing_ok=True)
                if data is not None:
                    undo.append(lambda: storage.put_back(file, data))
            self._forget(path)
            return path

    def set_keep_days(self, days: int) -> None:
        """보관 기간(결정 13). 줄이면 기간이 지난 결과가 바로 지워진다."""
        if type(days) is not int or not 1 <= days <= 365:
            raise ValueError("보관 기간은 1일부터 365일까지 정할 수 있어요")
        with self._saving:
            path = storage.keep_path()
            old = path.read_bytes() if path.exists() else None
            try:
                before = f"{storage.keep_days()}일"
            except ValueError:
                before = "알 수 없음"
            with self._change(caller.get().account, "결과 값", "보관 기간", "저장된 결과", before, f"{days}일", admin=True) as undo:
                storage.save_keep_days(days)
                undo.append(lambda: storage.put_back(path, old))

    # ── 양식 등록(FEAT-038·SPEC-020). 등록·삭제는 관리자만(access.ACCESS) ──
    @staticmethod
    def _uploaded(files: list[str]) -> list[Path]:
        """화면이 보낸 경로 중 이 직원이 올린 파일만 연다(이 PC의 다른 파일이나 남의 파일을 열거나 지우지 못하게)."""
        paths = [_plain(f) for f in files]
        if not paths:
            raise ValueError("원본 파일이 없어요 — 파일을 다시 넣어 주세요")
        if not all(p.is_relative_to(_plain(UPLOADS / str(_me()[0]))) for p in paths):
            raise ValueError("올린 파일만 쓸 수 있어요")
        return paths

    @contextmanager
    def _ocr_alone(self, after: str):
        """OCR을 읽기 작업과 같이 쓰지 않는다: 읽는 중이면 기다리지 않고 거절한다."""
        with self._turn:
            if self.queue or self._ocr_busy:
                raise ValueError(f"문서를 읽는 중이에요 — {after}")
            self._ocr_busy = True
        try:
            yield
        finally:
            with self._turn:
                self._ocr_busy = False
                self._turn.notify_all()

    def blank_form(self, files: list[str]) -> dict:
        """올린 빈 서식 → {"pages": 쪽 이미지, "anchors": 인쇄 글자 위치}. 올린 파일은 읽자마자 지운다(성공·실패 모두)."""
        paths = self._uploaded(files)
        try:
            with self._ocr_alone("끝난 뒤 서식을 다시 넣어 주세요"):
                pages, anchors = self.svc.blank_form(paths)
        finally:
            for p in paths:
                p.unlink(missing_ok=True)
        self.blank[_me()[0]] = pages
        return {"pages": [image_payload(pg, 1240) for pg in pages], "anchors": anchors}

    def suggest_boxes(self, doc: dict | None = None) -> dict:
        """AI가 먼저 그리는 칸 상자(2026-12-30) → {"fields": [{"label", "kind", "box"}]}. doc이 없으면 방금 올린 빈 서식에서."""
        if doc:
            self._check_result_path(doc)
            pages = self.svc.load_pages(self._uploaded(doc["files"]))
        elif not (pages := self.blank.get(_me()[0])):
            raise ValueError("빈 서식을 다시 올려 주세요")
        with self._ocr_alone("끝난 뒤 다시 눌러 주세요"):
            return {"fields": self.svc.suggest_boxes(pages)}

    def propose_form(self, doc: dict) -> dict:
        return self.svc.propose_form(doc)

    def form_texts(self, fields: list[dict], anchors: list[dict], name: str = "") -> dict:
        return self.svc.form_texts(fields, anchors, name=name)

    def form_list(self) -> list[dict]:
        return self.svc.form_list()

    def _form_change(self, action: str, target: str, before: str = "", after: str = ""):
        """양식을 바꾸는 _change. _forms를 잡고 부른다."""
        return self._change(caller.get().account, "양식", action, target, before, after, admin=True)

    @contextmanager
    def _change(self, *row, **more):
        """기록(audit.logged에 줄 것)을 넣고 파일을 바꾼 뒤 기록을 저장한다. 안에서는 바꾼 뒤 되돌리는 함수를 받은 목록에 넣는다: 기록을 저장하지 못하면 부른다.
        그 파일의 잠금(_forms·_saving)을 잡고 부른다: 되돌리기가 그사이의 다른 저장을 덮어쓰지 않게.
        shortcut: 바꾼 뒤 저장하기 전에 PC가 꺼지면 기록 없이 파일만 바뀐다, 막으려면 양식과 결과도 DB에 둔다."""
        undo = []
        try:
            with audit.logged(*row, **more):
                yield undo
        except BaseException:
            for put_back in undo:
                put_back()
            raise

    def delete_form(self, name: str) -> None:
        with self._forms:
            form = storage.custom_forms().get(name)      # 없으면 아래에서 거절한다
            with self._form_change("읽기 양식 삭제", name, before=_form_text(list(form["fields"].values())) if form else "") as undo:
                entry = self.svc.delete_custom_type(name)
                undo.append(lambda: storage.restore_custom_type(name, entry))

    def register_form(self, name: str, fields: list[dict], anchors: list[dict], remove: list[str] = (), title: str = "") -> dict:
        name = (name or "").strip()
        with self._forms, self._form_change("읽기 양식 등록", name, after=_form_text(fields)) as undo:
            types = self.svc.register_form(name, fields, anchors, remove, title)
            undo.append(lambda: storage.delete_custom_type(name))
            return types

    # ── 계정 관리(FEAT-035). 관리자만(access.ACCESS) ──
    def accounts(self) -> list[dict]:
        return [a._asdict() for a in accounts.list_accounts()]

    def add_account(self, login_id: str, name: str, role: str, password: str) -> None:
        accounts.add_account(login_id, name, role, password, by=_me()[0])

    def set_role(self, id: int, role: str) -> None:
        accounts.set_role(id, role, by=_me()[0])

    def reset_password(self, id: int, password: str) -> None:
        if id == _me()[0]:      # 자리를 비운 관리자의 화면에서 지금 비밀번호를 모르고도 바꾸는 길이 되지 않게
            raise ValueError("내 비밀번호는 위쪽의 [비밀번호 바꾸기]에서 바꾸세요")
        accounts.reset_password(id, password, by=_me()[0])

    def delete_account(self, id: int) -> None:
        accounts.delete_account(id, by=_me()[0])
        try:
            self.forget_uploads(id, deleted=True)
        except Exception as err:      # 계정은 이미 지워졌다. 오류 문구에는 파일 이름이 있을 수 있어 종류만 적는다
            log.error("지운 계정 %s의 읽기와 파일을 정리하지 못했어요(%s). 파일은 프로그램을 끝낼 때 다시 지워요", id, type(err).__name__)

    # ── 변경 기록(FEAT-037). 관리자는 모든 줄, 직원은 자기가 바꾼 결과 값 줄만. 전·후 값은 누구든 자기가 바꾼 줄만 ──
    def audit_list(self, kind: str = "", account: str = "", start: str = "", end: str = "", before_id: int = 0) -> dict:
        """새것부터 100줄. 빈 글자는 거르지 않는다는 뜻. before_id: 화면에 있는 마지막 줄의 번호(이어 보기), more: 뒤에 더 있는지,
        people: 고를 수 있는 사용자, total: 조건에 맞는 줄 수, 줄의 values: 전·후 값을 볼 수 있는지, doc: 문서를 가르는 번호."""
        if kind and kind not in AUDIT_KINDS or not isinstance(account, str):
            raise ValueError("종류나 사용자를 다시 고르세요")
        if not all(day == "" or _is_day(day) for day in (start, end)):
            raise ValueError("날짜를 다시 고르세요")
        if start and end and start > end:
            raise ValueError("시작 날짜가 끝 날짜보다 늦어요")
        if type(before_id) is not int or not 0 <= before_id < 2**63:
            raise ValueError("어디까지 봤는지 알 수 없어요 — 화면을 새로 고쳐 주세요")
        who = caller.get().account
        only = 0
        if who.role != "admin":      # 화면이 무엇을 보내든 직원에게는 자기 결과 값 줄만
            kind, account, only = "결과 값", "", who.id
        rows = audit.audit_list(kind, account, start, end, before_id, AUDIT_PAGE + 1, only)
        shown = [{**r, "values": self._may_see(r, who), "doc": (r["result_id"] or "")[:6]} for r in rows[:AUDIT_PAGE]]
        people = audit.people() if not only else [{"login_id": who.login_id, "name": who.name}]
        return {"rows": shown, "more": len(rows) > AUDIT_PAGE, "people": people, "total": audit.audit_count(kind, account, start, end, only)}

    @staticmethod
    def _may_see(row: dict, who) -> bool:
        return row["kind"] == "결과 값" and row["account_id"] == who.id and row["action"] not in (REREAD, DELETED) and bool(row["result_id"])

    def audit_values(self, id: int) -> dict:
        """기록 한 줄의 칸별 전·후 값을 결과 파일에서 읽는다(기록에는 값이 없다). 주민·외국인등록번호 뒷자리는 가린다."""
        row = audit.audit_row(id) if type(id) is int and 0 < id < 2**63 else None
        if not row or not self._may_see(row, caller.get().account):      # 없는 것과 남의 것을 같은 문구로
            raise ValueError("이 기록의 값은 볼 수 없어요")
        path, _ = self._find(row["result_id"])
        if path:
            try:
                doc, _ = storage.read_result(Path(path))
            except ValueError:
                doc = None
            if doc:
                hide = lambda label, v: mask_value({"label": label or "", "value": v or ""}, {"rrn": True})
                changes = [{**c, "before": hide(c["label"], c["before"]), "after": hide(c["label"], c["after"]), "was": c} for c in result_log.changes_at(doc, row["at"])]
                # hidden: 가린 자리만 바뀌어 전·후가 똑같아 보이는 칸
                return {"found": True, "changes": [{"label": c["label"], "before": c["before"], "after": c["after"],
                                                    "hidden": c["before"] == c["after"] and c["was"]["before"] != c["was"]["after"]} for c in changes]}
        return {"found": False, "changes": []}

    # ── 내보내기 ──
    def export_sheets(self, docs: list[dict], shape: str, mask: dict | None = None) -> list[dict]:
        """엑셀에 저장될 시트들 그대로(머리줄 포함, 가릴 값은 가림). 내보내기 화면의 표(결정 73·88)."""
        return self.svc.export_sheets(docs, shape, check_mask(mask))

    def export_file(self, docs: list[dict], shape: str, force: bool, seen: list[dict], mask: dict | None = None) -> bytes:
        """저장할 엑셀 파일의 내용(결정 89). 파일은 직원의 브라우저가 저장하고 서버 디스크에는 남기지 않는다.
        seen: 화면이 보여 준 표(export_sheets의 답). 지금 만든 표와 다르면 저장하지 않는다(결정 73)."""
        mask = check_mask(mask)
        if not docs:
            raise ValueError("내보낼 문서가 없어요 — 먼저 문서를 읽으세요")
        if any(d.get("json_path") in self.rereading for d in docs):
            raise ValueError("양식을 바꿔 다시 읽는 중인 문서가 있어요 — 끝난 뒤 저장하세요")
        left = self.svc.review_left(docs)
        if left and not force:
            raise ValueError(f"남은 확인 {left}칸 — 다 끝내야 내보낼 수 있어요")
        sheets = self.svc.export_sheets(docs, shape, mask)
        if sheets != seen:
            raise ValueError("화면의 표와 달라 저장하지 않았어요 — 내보내기 화면을 다시 열어 주세요")
        return self.svc.xlsx_bytes(sheets)

    def masked_copy(self, doc: dict, mask: dict | None = None) -> dict:
        """문서 하나의 가린 사본(SPEC-019, 결정 95) → {"name", "pdf": base64, "count": 칠한 곳 수, "pages": 그 PDF를 그린 쪽 그림}.
        화면은 받은 pdf를 그대로 저장한다. 서버 디스크에는 남기지 않는다."""
        mask = check_mask(mask)
        if not any(mask.values()):
            raise ValueError("가릴 것을 하나 이상 고르세요")
        self._check_result_path(doc)
        paths = self._uploaded(doc["files"])
        if not all(p.is_file() for p in paths):
            raise ValueError("원본 파일이 없어 사본을 만들 수 없어요 — 문서를 다시 넣어 읽어 주세요")
        with self._ocr_alone("끝난 뒤 사본을 다시 만들어 주세요"):
            pdf, count, pages = self.svc.masked_copy(paths, mask)
        return {"name": copy_name(doc["source"][0]), "pdf": base64.b64encode(pdf).decode(), "count": count,
                "pages": [image_payload(pg, 1240) for pg in pages]}

    def exported(self, docs: list[dict]) -> None:
        """브라우저가 저장을 끝냈다고 알림: 이때 시험 기간을 센다(취소·실패하면 부르지 않음)."""
        for d in docs:
            self._check_result_path(d)       # 이 직원이 읽은 결과만 센다
            if d["files"]:
                self._uploaded(d["files"])
        self.svc.count_trials(docs)

    # ── 문서 만들기(결정 149·150) ──
    def _make_plan(self, path: str, template: str, sheet: int, header: bool | None, off: list[int] | None) -> tuple[dict, bytes, list[str]]:
        return making.load(self._uploaded([path])[0], self.svc.template_path(template), sheet, header, off)

    def make_preview(self, path: str, template: str, sheet: int = 0, header: bool | None = None, off: list[int] | None = None) -> dict:
        """만들기 전에 보일 것: 시트·열·빈칸의 짝, 첫 문서의 글자, 알릴 것. word: 이 PC에서 PDF·PNG로 바꿀 수 있는지, stamp: 만들 때 그대로 보낸다."""
        plan, form, sheets = self._make_plan(path, template, sheet, header, off)
        shown = {k: plan[k] for k in ("header", "columns", "count", "map", "notes", "problem")}
        return {**shown, "sheets": sheets, "sheet": sheet, "paragraphs": making.make_doc.preview(form, [m["value"] for m in plan["map"]]),
                "word": making.to_pdf.has_word(), "stamp": making.stamp(form)}

    def make_start(self, path: str, template: str, kind: str, stamp: str, sheet: int = 0, header: bool | None = None, off: list[int] | None = None,
                   force: bool = False) -> str:
        """만들기를 시작하고 작업 번호를 준다. stamp: make_preview가 준 것. 그사이 양식이 바뀌었으면 만들지 않는다.
        force: 가려진 번호나 확인 필요가 남은 것을 사용자가 알고도 만든다."""
        if kind not in making.KINDS:
            raise ValueError("저장할 형식을 고르세요")
        if kind != "docx" and not making.to_pdf.has_word():
            raise ValueError("이 PC에 Word가 없어 DOCX로만 만들 수 있어요")
        plan, form, _ = self._make_plan(path, template, sheet, header, off)
        if making.stamp(form) != stamp:
            raise ValueError("미리 본 뒤에 양식이 바뀌었어요 — 첫 문서를 다시 확인하세요")
        if plan["problem"]:
            raise ValueError(plan["problem"])
        asks = [n["text"] for n in plan["notes"] if n["ask"]]
        if asks and force is not True:
            raise ValueError(f"확인할 값이 있어요 — {asks[0]}")
        return self.maker.start(caller.get().account, plan, form, Path(template).name, kind)

    def make_status(self, id: str) -> dict:
        job = self.maker.find(_me()[0], id)
        return {k: getattr(job, k) for k in ("state", "waiting", "made", "total", "failed", "error", "name")}

    def make_file(self, id: str) -> bytes:
        job = self.maker.find(_me()[0], id)
        if job.state != "done":
            raise ValueError("아직 다 만들지 못했어요")
        return job.data

    def make_drop(self, id: str) -> None:
        """저장을 끝냈거나 취소했다: 만든 파일을 서버에서 지운다."""
        self.maker.drop(_me()[0], id)

    # ── 문서 검증(결정 155~158). 켜졌고 인터넷이 될 때만. 밖으로 보내는 일은 checking에만 있다 ──
    def check_status(self) -> dict:
        return checking.status()

    def _check_doc(self, path: str) -> tuple[dict, bytes, Result]:
        """저장된 내 결과. 보낼 값은 화면이 아니라 여기서 고른다. _saving을 잡고 부른다."""
        result = self._check_result_path({"json_path": path})
        if path in self.rereading:
            raise ValueError("양식을 바꿔 다시 읽는 중인 문서예요 — 끝난 뒤 검증하세요")
        doc, data = storage.read_result(Path(path))
        if doc is None:
            raise ValueError(NO_RESULT)
        return doc, data, result

    def _keep_checks(self, path: str, change) -> dict:
        """change(문서) → 새 검증 결과를 결과 파일에 함께 잠가 둔다(결정 158). 보관 기간이 지나면 같이 지워진다."""
        with self._saving:
            doc, data, _ = self._check_doc(path)
            doc = {**doc, "checks": change(doc)}
            storage.save_result({**doc, "json_path": path}, old=data)
        return checking.view(doc)

    def check_doc(self, path: str) -> dict:
        """검증 화면에 보일 것: 보낼 값 미리 보기, 공식 사이트, 견줄 줄, 밖으로 보내지 않는 검사."""
        checking.ready()
        with self._saving:
            doc = self._check_doc(path)[0]
        try:
            files = self._uploaded(doc.get("files") or [])
            files = files if all(p.is_file() for p in files) else []
        except ValueError:
            files = []
        pdfs = [p for p in files if p.suffix.lower() == ".pdf"]
        local = [doc_checks.rrn_birth(doc["fields"]), doc_checks.date_order(doc["fields"], doc.get("doc_name")),
                 *[doc_checks.signature(p.read_bytes()) for p in pdfs or files[:1]], *([] if files else [doc_checks.signature(b"")]),
                 doc_checks.qr([np.asarray(page.convert("RGB")) for page in self.svc.load_pages(files)] if files else [])]
        return {**checking.view(doc), "local": local}

    def check_ask(self, path: str, id: str, values: list) -> dict:
        """국세청 조회. values: 화면이 보여 준 보낼 값. 지금 결과의 값과 다르면 보내지 않는다. 기록을 먼저 남기고, 못 남기면 보내지 않는다."""
        checking.ready()
        who, key = caller.get().account, checking.settings()["key"]
        with self._saving:
            doc, _, result = self._check_doc(path)
        item = next((x for x in checking.nts_plan(doc) if x["id"] == id), None)
        if item is None or item["problem"]:
            raise ValueError(item["problem"] if item else "조회할 사업자등록번호가 없어요")
        if item["values"] != values:
            raise ValueError("미리 본 뒤에 값이 바뀌었어요 — 보낼 값을 다시 확인하세요")
        if not key:
            raise ValueError("국세청 인증키가 없어요 — 관리자에게 넣어 달라고 하세요")
        with audit.logged(who, "문서 검증", "국세청 진위확인" if item["kind"] == "validate" else "국세청 상태조회", result_log.form_name(doc), after="국세청", result_id=result.id):
            pass
        answer = checking.ask_nts(item, key, who.name)

        def add(doc: dict) -> dict:
            checks = doc.get("checks") or {}
            return {**checks, "nts": {**(checks.get("nts") or {}), id: answer}}
        return self._keep_checks(path, add)

    def check_open(self, path: str, site: str) -> None:
        """공식 조회 화면을 이 PC의 기본 브라우저로 연다."""
        checking.ready()
        with self._saving:
            doc, _, result = self._check_doc(path)
        problem = next((n["problem"] for n in checking.site_numbers(doc, site) if n["problem"]), "")
        if problem:
            raise ValueError(problem)
        with audit.logged(caller.get().account, "문서 검증", "공식 조회 화면 열기", result_log.form_name(doc), after=checking.site(site)["name"], result_id=result.id):
            checking.open_site(site)

    def check_mark(self, path: str, site: str, marks: dict) -> dict:
        """공식 화면과 견준 줄마다 [같음]/[다름]. 고른 것만 보내면 앞의 것에 더한다."""
        checking.ready()
        checking.site(site)
        return self._keep_checks(path, lambda doc: checking.add_marks(doc, site, marks, caller.get().account.name))

    def check_settings(self) -> dict:
        """관리자 화면에 보일 것. 인증키는 있는지만 알린다."""
        found = checking.settings()
        return {**found, "key": bool(found["key"])}

    def _set_check(self, action: str, **new) -> None:
        with self._saving:
            path = checking.settings_path()
            old = path.read_bytes() if path.exists() else None
            with self._change(caller.get().account, "문서 검증", action, "문서 검증 설정", admin=True) as undo:
                now = checking.settings()
                undo.append(lambda: storage.put_back(path, old))
                checking.save_settings(**{"on": now["on"], "key": now["key"], **new})

    def set_check(self, on: bool) -> None:
        self._set_check("켜기" if on is True else "끄기", on=on is True)

    def set_check_key(self, key: str) -> None:
        """빈 글자면 지운다."""
        key = checking.clean_key(key)
        self._set_check("인증키 저장" if key else "인증키 삭제", key=key)

    # ── 문서 관리(양식) ──
    def list_templates(self) -> list[dict]:
        out = []
        for t in self.svc.list_templates():
            p = Path(t["path"])
            try:
                slots, paras = self.svc.template_slots(p), docx_paragraphs(p)
                ok = True
            except (ValueError, OSError, KeyError, zipfile.BadZipFile, UnicodeDecodeError):
                slots, paras, ok = [], [], False
            out.append({"id": t["id"], "name": t["name"], "path": str(p), "slots": slots, "paragraphs": paras, "ok": ok,
                        "modified": p.stat().st_mtime})
        return out

    def add_template(self, path: str) -> dict:
        up = self._uploaded([path])[0]
        with self._forms:
            target = self.svc.new_template_path(up)
            with self._form_change("워드 양식 추가", target.name) as undo:
                added = self.svc.add_template(up)
                undo.append(lambda: storage.put_back(target, None))
                return added

    def remove_template(self, id: str) -> None:
        with self._forms:
            path = self.svc.template_path(id)
            if path.exists():      # 이미 없으면 바뀐 것이 없어 기록하지 않는다
                old = path.read_bytes()
                with self._form_change("워드 양식 삭제", path.name) as undo:
                    self.svc.remove_template(id)
                    undo.append(lambda: storage.put_back(path, old))

