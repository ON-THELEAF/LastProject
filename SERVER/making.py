"""문서 만들기 작업: 데이터와 양식으로 문서를 만들어 만든 사람에게만 주고, 저장하면 지운다(결정 149·150).
만든 파일은 서버 디스크에 두지 않고 메모리에만 둔다. Word로 바꿀 때만 잠깐 폴더에 쓰고 바로 지운다."""
import hashlib
import io
import logging
import shutil
import threading
import time
import uuid
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from DB import audit
from DB.accounts import Account
from Fuc.make_doc import make_doc, plan, to_pdf
from Fuc.redact.redact import pdf_images

log = logging.getLogger(__name__)
KINDS = ("docx", "pdf", "png")
KEEP_SECONDS = 60 * 60      # 저장하지 않은 파일을 들고 있는 시간
NO_JOB = "만든 문서가 없어요 — 다시 만들어 주세요"


@dataclass
class Job:
    owner: int
    total: int
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    state: str = "working"      # working · done · failed
    waiting: bool = False      # 앞사람의 Word 변환을 기다리는 중
    made: int = 0
    failed: list[dict] = field(default_factory=list)      # [{"n": 몇 번째 문서, "reason"}]
    error: str = ""
    name: str = ""
    data: bytes = b""
    stop: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None


def load(data: Path, template: Path, sheet: int, header: bool | None, off: list[int] | None) -> tuple[dict, bytes, list[str]]:
    """-> (짝지은 계획, 양식의 내용, 시트 이름들). 잘못된 값은 한국어 ValueError."""
    if type(sheet) is not int or not (header is None or type(header) is bool) or not (off is None or isinstance(off, list) and all(type(i) is int for i in off)):
        raise ValueError("고른 내용이 잘못됐어요 — 데이터 파일을 다시 넣어 주세요")
    if not data.is_file():
        raise ValueError("데이터 파일이 없어요 — 다시 넣어 주세요")
    try:
        form = template.read_bytes()
        slots = make_doc.template_slots(io.BytesIO(form))
    except (OSError, KeyError, zipfile.BadZipFile, UnicodeDecodeError) as err:
        raise ValueError(f"워드 양식을 읽을 수 없어요 — {template.name}. 다른 양식을 고르세요") from err
    sheets = make_doc.read_data(data)
    return plan.make_plan(sheets, slots, sheet, header, off), form, [s["name"] for s in sheets]


def stamp(form: bytes) -> str:
    return hashlib.sha256(form).hexdigest()[:16]


class Maker:
    def __init__(self, folder: Callable[[], Path]):
        self.folder = folder      # Word로 바꿀 때 잠깐 쓰는 폴더
        self.jobs: dict[int, Job] = {}      # 계정마다 하나
        self._lock = threading.Lock()
        self._word = threading.Lock()      # Word는 한 번에 한 사람

    def start(self, who: Account, made: dict, form: bytes, form_name: str, kind: str) -> str:
        job = Job(who.id, made["count"])
        with self._lock:
            old = self.jobs.get(who.id)
            if old and old.state == "working":
                raise ValueError("이미 만들고 있는 문서가 있어요 — 끝나거나 취소한 뒤 다시 해 주세요")
            self.jobs[who.id] = job
        job.thread = threading.Thread(target=self._run, args=(job, who, made, form, Path(form_name).stem, kind), daemon=True)
        job.thread.start()
        return job.id

    def find(self, owner: int, id: str) -> Job:
        job = self.jobs.get(owner)
        if not job or job.id != id:      # 남의 것과 없는 것을 같은 문구로
            raise ValueError(NO_JOB)
        return job

    def drop(self, owner: int, id: str | None = None) -> None:
        """취소하거나, 저장이 끝났거나, 로그아웃했다. id가 없으면 무엇이든."""
        with self._lock:
            job = self.jobs.get(owner)
            if job and id in (None, job.id):
                job.stop.set()
                del self.jobs[owner]

    def stop_all(self) -> None:
        """프로그램을 끝낸다: 켜 둔 Word가 남지 않게 잠깐 기다린다."""
        jobs = list(self.jobs.values())
        for job in jobs:
            self.drop(job.owner)
        for job in jobs:
            job.thread and job.thread.join(5)

    def _run(self, job: Job, who: Account, made: dict, form: bytes, stem: str, kind: str) -> None:
        try:
            files = list(self._files(job, made, form, kind))
            if job.stop.is_set():
                return
            count = job.total - len(job.failed)
            if not count:
                raise ValueError(f"한 장도 만들지 못했어요 — {job.failed[0]['reason']}")
            name, data = files[0] if len(files) == 1 else (f"{stem} {count}장.zip", _zipped(files))
            # 누가 언제 몇 장을 만들었는지만 적는다. 적지 못하면 파일도 주지 않는다
            with audit.logged(who, "문서 만들기", "문서 만들기", f"{count}장"):
                job.name, job.data = name, data
            job.state = "done"
            timer = threading.Timer(KEEP_SECONDS, self.drop, (job.owner, job.id))
            timer.daemon = True
            timer.start()
        except ValueError as err:
            job.state, job.error = "failed", str(err)
        except Exception as err:
            log.warning("문서 만들기 실패: %s", type(err).__name__)      # 값이 섞일 수 있어 내용은 적지 않는다
            job.state, job.error = "failed", "문서를 만들지 못했어요 — 다시 해 보세요"

    def _files(self, job: Job, made: dict, form: bytes, kind: str) -> Iterator[tuple[str, bytes]]:
        docs = ((n, make_doc.fill(form, plan.values(made, n - 1))) for n in range(1, job.total + 1))
        if kind == "docx":
            for n, data in docs:
                if job.stop.is_set():
                    return
                job.made = n
                yield f"문서{n}.docx", data
            return
        job.waiting = True
        while not self._word.acquire(timeout=0.3):
            if job.stop.is_set():
                return
        folder = self.folder() / job.id
        try:
            job.waiting = False
            folder.mkdir(parents=True)
            pairs = []
            for n, data in docs:
                pairs.append((folder / f"{n}.docx", folder / f"{n}.pdf"))
                pairs[-1][0].write_bytes(data)
            for i, error in to_pdf.convert(pairs, folder, job.stop.is_set):
                if error:
                    job.failed.append({"n": i + 1, "reason": error})
                else:
                    yield from _converted(i + 1, pairs[i][1], kind)
                    job.made += 1
                for p in pairs[i]:
                    _remove(p)
        finally:
            _remove(folder)
            self._word.release()


def _converted(n: int, pdf: Path, kind: str) -> Iterator[tuple[str, bytes]]:
    if kind == "pdf":
        yield f"문서{n}.pdf", pdf.read_bytes()
        return
    pages = pdf_images(pdf)
    for p, page in enumerate(pages, 1):
        out = io.BytesIO()
        page.save(out, "PNG")
        yield f"문서{n}.png" if len(pages) == 1 else f"문서{n}_{p}쪽.png", out.getvalue()


def _zipped(files: list[tuple[str, bytes]]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(name, data)
    return out.getvalue()


def _remove(path: Path) -> None:
    """방금 끝낸 Word가 파일을 놓을 때까지 조금 기다리며 지운다. 그래도 남으면 프로그램을 끄거나 켤 때 지워진다."""
    for wait in (0, 0.2, 0.5, 1):
        time.sleep(wait)
        try:
            shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
            return
        except OSError:
            continue
    log.warning("만들 때 쓴 파일을 지우지 못했어요. 프로그램을 끝낼 때 다시 지워요")
