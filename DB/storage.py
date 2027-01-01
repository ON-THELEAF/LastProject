"""저장·불러오기: 새 문서 종류 목록(JSON)·워드 양식 폴더 위치·결과 JSON 다시 저장  (bridgedocs.py에서 나눔)"""
import hashlib
import json
import logging
import os
import threading
from contextlib import AbstractContextManager, nullcontext, suppress
from pathlib import Path

from DB import vault

ROOT = Path(__file__).resolve().parents[1]   # 프로젝트 맨 위
log = logging.getLogger(__name__)
_lock = threading.Lock()      # 양식 파일은 읽고 고쳐 쓰므로 한 번에 하나만(여러 직원이 동시에 저장)


def custom_path():
    """사용자가 확정한 새 문서 종류(종류 이름 → 칸 이름들)를 저장하는 파일. 프로그램에서는 exe 옆."""
    return Path(os.environ.get("BD_CUSTOM") or ROOT / "새 문서 종류.json")


def _custom_raw(strict=False):
    """파일 그대로 {종류 이름: {"fields": [{"label", "kind", "box"?, "printed"?}], "words": [서식 인쇄 글자]}
    또는 옛 형식 [{"label", "kind"}]·[칸 이름]}.
    strict=True면 파일이 깨졌을 때 {} 대신 ValueError(저장하다 기존 종류를 지우지 않게)."""
    p = custom_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError) as err:
        if strict:
            raise ValueError(f"{p.name} 파일이 깨져 있어 저장하지 않았어요 — 파일을 고치거나 옮긴 뒤 다시 하세요 ({err})") from err
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, list) or (isinstance(v, dict) and isinstance(v.get("fields"), list))}


def _entry(v):
    """저장된 양식 하나 → (칸 목록, 서식 인쇄 글자, 인쇄 글자 위치, 제목). 옛 형식(칸 목록만)은 글자 없음."""
    return (list(v), [], [], "") if isinstance(v, list) else (
        list(v["fields"]), list(v.get("words") or []), list(v.get("anchors") or []), str(v.get("title") or ""))


def custom_types():
    """사용자 양식 {종류 이름: [칸 이름]} (화면이 쓰는 모양)."""
    return {k: [f["label"] if isinstance(f, dict) else str(f) for f in _entry(v)[0]] for k, v in _custom_raw().items()}


def custom_forms():
    """사용자 양식 {종류 이름: 양식}. 칸마다 종류(kind)가 있어 기본 양식과 같은 검사를 받는다.
    trial_left: 새 양식 시험 기간에 남은 건수(0이면 자동 확정 허용, SPEC-020)."""
    return {k: {**custom_form(k, *_entry(v)), "trial_left": v.get("trial_left", 0) if isinstance(v, dict) else 0}
            for k, v in _custom_raw().items()}


def save_custom_type(name, labels, kinds=None, boxes=None, words=None, printed=None, anchors=None, trial=False, title=""):
    """새 문서 종류와 사용자가 확정한 칸 이름들을 저장한다(다음에 같은 종류가 오면 이 칸들을 읽음).
    kinds: 칸 이름 → 칸 종류(date·amount·name 등). 없는 칸은 이름으로 짐작해 함께 저장한다.
    boxes: 칸 이름 → 칸 상자(valid_box 모양). 틀린 상자가 있으면 저장하지 않고 어느 칸인지 알린다.
    words: 빈 서식에 인쇄된 글자(양식 판별용). printed: 칸 이름 → 상자 안 인쇄 글자 목록(값에서 뺀다).
    anchors: [{"text", "page", "x", "y"}] 빈 서식 인쇄 글자의 가운데(쪽 비율) — 스캔 페이지를 서식 자리에 맞출 때 쓴다.
    title: 문서에 인쇄된 제목(결정 143). 비었으면 저장하지 않는다.
    trial: 한 번 읽은 문서로 등록한 양식(SPEC-020) — 처음 TRIAL_DOCS건은 자동 확정하지 않는다."""
    name = (name or "").strip()
    labels = [str(x).strip() for x in labels if str(x).strip()]
    if not name or not labels:
        raise ValueError("문서 종류 이름과 칸을 하나 이상 정하세요")
    squashed = ["".join(x.split()) for x in labels]
    twice = next((x for x, s in zip(labels, squashed) if squashed.count(s) > 1), None)
    if twice:       # 띄어쓰기만 달라도 같은 이름(결정 75)
        raise ValueError(f"'{twice}' 칸이 두 번 있어요 — 후견인 성명처럼 누구의 값인지 구분되는 이름을 쓰세요")
    bad = next((k for k, b in (boxes or {}).items() if not valid_box(b)), None)
    if bad:
        raise ValueError(f"'{bad}' 칸의 상자가 잘못됐어요 — 상자를 다시 그리세요")
    with _lock:
        current = _custom_raw(strict=True)
        if name in current:
            raise ValueError(f"이미 있는 양식 이름이에요: {name}")
        kinds = kinds or {}
        boxes = {k: valid_box(b) for k, b in (boxes or {}).items()}
        printed = printed or {}
        fields = [{"label": lab, "kind": field_kind(lab, kinds.get(lab)), **({"box": boxes[lab]} if lab in boxes else {}),
                   **({"printed": list(printed[lab])} if printed.get(lab) else {})} for lab in labels]
        words = [str(w) for w in words or [] if str(w).strip()]
        entry = {"fields": fields, "words": words, **({"anchors": list(anchors)} if anchors else {}), **({"title": title} if title else {}),
                 **({"trial_left": TRIAL_DOCS} if trial else {})}
        _write({**current, name: entry if words or anchors or trial else fields})
    return custom_types()


def _write(data, p=None):
    p = p or custom_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)      # 읽는 쪽이 반쯤 쓴 파일을 보지 않게


def put_back(path, data):
    """워드 양식이나 결과 파일을 바꾸기 전 내용으로 되돌린다. data가 None이면 없던 파일이라 지운다."""
    if data is None:
        path.unlink(missing_ok=True)
        return
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)      # 쓰다 만 파일이 양식으로 남지 않게
    os.replace(tmp, path)


def count_trial(name, paths, edits, done):
    """시험 기간 양식(SPEC-020)의 문서를 저장했을 때 센다(결정 92). 다 확인했고(done) 고친 칸이 없는 새 문서면 하나 줄이고(0이면 끝),
    고친 칸이 있으면 다시 TRIAL_DOCS건부터. paths: 원본 파일들, edits: {고친 칸 이름: 고친 횟수}.
    한 번 센 문서는 원본 파일의 해시로 알아본다(trial_docs). 그 문서를 나중에 더 고치면 시험 기간이 끝났어도 다시 시작한다.
    shortcut: 같은 종이를 다시 스캔하면 다른 문서로 센다, 다시 스캔한 것까지 막으려면 읽은 값을 비교한다."""
    with _lock:
        data = _custom_raw(strict=True)
        v = data.get(name)
        if not isinstance(v, dict) or not (v.get("trial_left") or v.get("trial_docs")):
            return
        try:
            files = [hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in paths]
        except OSError as err:      # 어느 문서인지 모르면 줄이지 않는다
            log.warning("원본 파일을 읽지 못해 시험 기간에 세지 않음 %s: %s", name, err)
            files = []
        seen = v.get("trial_docs", [])
        same = [d for d in seen if set(d["files"]) & set(files)]
        if not same and not v.get("trial_left"):
            return
        fixed = any(n > max((d["edits"].get(k, 0) for d in same), default=0) for k, n in edits.items())
        if not fixed and (same or not done or not files):
            return
        left = TRIAL_DOCS if fixed else v["trial_left"] - 1
        entry = {**{k: x for k, x in v.items() if k != "trial_left"}, "trial_docs": [*seen, {"files": files, "edits": edits}]}
        _write({**data, name: {**entry, "trial_left": left} if left > 0 else entry})


def _picks_path():
    return custom_path().with_name("고른 칸.json")


def unpicked():
    """양식마다 직원이 뺀 칸 이름 {양식 이름: [칸 이름]}(FEAT-025). 파일이 없거나 깨졌으면 {} = 모두 고른 상태."""
    try:
        data = json.loads(_picks_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_unpicked(off):
    """이번에 고른 양식들의 뺀 칸만 바꿔 저장한다. 등록 양식만 기억한다(칸 이름만, 값은 저장하지 않음)."""
    with _lock:
        known = _custom_raw()
        _write({**unpicked(), **{k: list(v) for k, v in off.items() if k in known}}, _picks_path())


def delete_custom_type(name):
    """확정해 둔 새 문서 종류를 지우고, 지운 항목을 돌려준다(다음부터는 처음 보는 종류로 읽음)."""
    with _lock:
        data = _custom_raw(strict=True)
        if name not in data:
            raise ValueError(f"'{name}' 문서 종류가 없어요")
        entry = data.pop(name)
        _write(data)
    return entry


def restore_custom_type(name, entry):
    """지운 문서 종류를 다시 넣는다. 그사이 바뀐 다른 종류는 그대로 둔다. 순서는 맨 뒤가 된다."""
    with _lock:
        _write({**_custom_raw(strict=True), name: entry})


def forms_dir():
    """사용자가 기본 양식 PDF를 넣는 폴더(BD_FORMS, 프로그램에서는 exe 옆 '양식'). 없으면 None."""
    return Path(os.environ["BD_FORMS"]) if os.environ.get("BD_FORMS") else None


KEEP_DAYS = 7


def keep_path() -> Path:
    return custom_path().with_name("보관 기간.json")


def keep_days() -> int:
    """결과를 보관하는 날 수(결정 13). 파일이 깨졌으면 ValueError: 짐작한 날 수로 결과를 지우지 않는다."""
    try:
        days = json.loads(keep_path().read_text(encoding="utf-8"))["days"]
    except FileNotFoundError:
        return KEEP_DAYS
    except (OSError, ValueError, KeyError, TypeError):
        days = None
    if type(days) is not int or days < 1:
        raise ValueError(f"보관 기간 파일을 읽을 수 없어요 — 관리자에게 {keep_path().name} 파일을 지워 달라고 하세요(7일로 돌아가요)")
    return days


def save_keep_days(days: int) -> None:
    _write({"days": days}, keep_path())


def read_result(path: Path) -> tuple[dict | None, bytes | None]:
    """잠근 결과 → (문서, 파일 내용). 파일이 없으면 (None, None), 풀었는데 결과가 아니면 (None, 파일 내용). 열지 못하면 ValueError."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None, None
    except OSError as err:      # 앞의 기록을 모른 채 덮어쓰지 않는다
        raise ValueError(f"저장된 결과를 읽을 수 없음 — {path.parent} ({err.strerror})") from err
    try:
        doc = parse_result(vault.unlock(data))
    except OSError as err:      # 덮어쓰면 되찾을 길이 없다
        raise ValueError("저장된 결과를 열 수 없음 — 파일이 깨졌거나 다른 PC·다른 Windows 계정에서 만든 결과예요") from err
    return doc, data


def parse_result(data: bytes) -> dict | None:
    """풀어 놓은 결과 글자 → 문서. 결과가 아니면 None."""
    try:
        doc = json.loads(data)
    except ValueError:
        return None
    return doc if isinstance(doc, dict) and isinstance(doc.get("fields"), list) else None


def save_result(doc: dict, change: AbstractContextManager | None = None, old: bytes | None = None) -> None:
    """읽은 문서(사용자가 확정·고친 값 포함)를 잠가서 결과 파일(json_path)에 저장한다. 결과를 쓰는 곳은 여기뿐이다.
    잠그지 못하면 저장하지 않고 ValueError(글자 그대로 저장하지 않는다).
    change: 변경 기록과 함께 저장할 때, 파일을 바꿔 끼우는 동안만 연다(web_api._change). old: 그때 되돌릴 파일 내용."""
    path = doc.get("json_path")
    if not path:
        return
    p = Path(path)
    tmp = p.with_suffix(".tmp")
    try:
        tmp.write_bytes(vault.lock(json.dumps({k: v for k, v in doc.items() if k != "json_path"}, ensure_ascii=False).encode("utf-8")))
        with change or nullcontext([]) as undo:
            tmp.replace(p)
            undo.append(lambda: put_back(p, old))
    except OSError as err:      # 파일 이름에는 사람 이름이 들어갈 수 있어 폴더만 알린다
        raise ValueError(f"확인한 내용을 저장할 수 없음 — {p.parent} ({err.strerror})") from err
    finally:
        with suppress(OSError):
            tmp.unlink(missing_ok=True)      # 저장하지 못한 값이 임시 파일로 남지 않게


# 함수 안에서만 쓰는 다른 기능의 이름: 맨 아래에서 불러온다(서로 부르는 기능끼리 순환해도 됨)
from DB.forms import KINDS, TRIAL_DOCS, custom_form, field_kind, guess_kind, valid_box  # noqa: E402,F401
