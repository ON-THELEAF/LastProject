"""결과 값 기록(FEAT-037): 화면이 보낸 문서를 디스크의 결과 JSON과 맞춰 보고 누가·언제를 서버가 적는다. 전·후 값은 결과 JSON에만 남긴다."""
from datetime import datetime, timedelta
from typing import NamedTuple

from DB.accounts import Account
from DB.storage import custom_forms
from Fuc.export.export import ACTIONS

UNKNOWN = "양식 모름"


class Change(NamedTuple):
    action: str
    labels: list[str]      # DB에 적어도 되는 칸 이름


def form_name(doc: dict) -> str:
    """DB에 적어도 되는 양식 이름. AI가 붙였거나 화면이 보낸 이름에는 개인정보가 섞일 수 있어 등록된 이름만 적는다."""
    return doc["doc_name"] if not doc.get("new_type") and doc.get("doc_name") in custom_forms() else UNKNOWN


def summary(doc: dict, changes: list[Change]) -> tuple[str, str]:
    """저장 한 번에 한 줄: (한 일, 대상). doc: 바꾸기 전의 결과."""
    labels = list(dict.fromkeys(label for c in changes for label in c.labels))
    return ", ".join(c.action for c in changes), f"{form_name(doc)} — {len(labels)}칸: {', '.join(labels)}"


def stamp(old: dict | None, new: dict, who: Account) -> tuple[dict, list[Change]]:
    """old: 디스크의 결과 JSON(없거나 깨졌으면 None), new: 화면이 보낸 문서 → (저장할 문서, 바뀐 것).
    앞의 기록은 디스크의 것을 쓰고, 그보다 뒤에 붙은 것만 새 기록으로 본다. 값과 상태는 화면이 보낸 그대로 둔다."""
    at = datetime.now().isoformat(timespec="seconds")
    form = custom_forms().get(form_name(old or new), {}).get("fields", {})
    was_fields = (old or {}).get("fields", [])
    before = {k: (i, f) for i, (k, f) in enumerate(zip(_keys(was_fields), was_fields), 1)}
    keys = _keys(new["fields"])
    fields, found = [], {}

    def note(action, was, place):
        label = was.get("label")
        found.setdefault(action, []).append(label if label in form else f"{place}번째 칸")
    for i, f in enumerate(new["fields"], 1):
        # 결과 파일이 없으면 처음 읽은 값부터 본다. 파일은 있는데 칸이 없으면 그 칸은 새로 생긴 것이다
        missing = {"label": f.get("label"), "value": ""} if old else {**f, "value": f.get("read_value", f.get("value")), "history": []}
        place, was = before.get(keys[i - 1], (i, missing))
        past = was.get("history") or []
        added = [{"at": at, "by": who.name, **e} for e in _added(was, f, len(past))]
        fields.append({**{k: v for k, v in f.items() if k != "history"}, **({"history": [*past, *added]} if past or added else {})})
        for e in added:
            note(e["action"], was, place)
    # 기록이 있는 칸을 빼면 그 기록을 문서 기록으로 옮긴다(기록이 없는 칸은 잃을 것이 없다)
    gone = []
    for k, (i, f) in before.items():
        if f.get("history") and k not in keys:
            gone.append({"label": f.get("label"), "history": f["history"]})
            note("칸 빼기", f, i)
    past = [*((old or {}).get("history") or []), *([{"at": at, "by": who.name, "action": "칸 빼기", "fields": gone}] if gone else [])]
    doc = {k: v for k, v in new.items() if k != "history"}
    return ({**doc, **({"history": past} if past else {}), "fields": fields},
            [Change(action, list(dict.fromkeys(labels))) for action, labels in found.items()])


def _keys(fields: list[dict]) -> list[tuple]:
    """칸마다 (key, 같은 key 중 몇 번째). 같은 key가 둘이면 앞의 기록이 가려져 사라지지 않게."""
    seen = []
    for f in fields:
        k = str(f.get("key"))
        seen.append((k, sum(x[0] == k for x in seen)))
    return seen


def _added(was: dict, f: dict, known: int) -> list[dict]:
    """칸 하나의 새 기록. 전 값은 디스크의 값부터 이어 가고, 화면이 적지 않은 변경은 더한다."""
    history = f.get("history")
    sent = [e for e in history if isinstance(e, dict)][known:] if isinstance(history, list) else []
    value = was.get("value")
    if (sent[-1].get("after") if sent else value) != f.get("value") or (not sent and was.get("status") != f.get("status")):
        sent.append({"after": f.get("value")})
    out = []
    for e in sent:
        action = e.get("action") if e.get("action") in (*ACTIONS.values(), "전체 확정") else ACTIONS.get(f.get("status"), "수정")
        if e.get("after") not in (value, was.get("read_value", was.get("value"))):      # 승인은 보이는 값이나 처음 읽은 값으로만 한다
            action = "수정"
        out.append({"action": action, "before": value, "after": e.get("after"), **{k: e[k] for k in ("as_written", "problem") if k in e}})
        value = e.get("after")
    return out


def changes_at(doc: dict, at: str, near: int = 5) -> list[dict]:
    """결과 JSON에서 변경 기록 한 줄(시각 at)에 해당하는 칸들의 [{"label", "before", "after"}].
    칸의 시각은 기록의 시각보다 조금 앞선다: at 이하에서 가장 늦은 저장(near초 안)만 고른다."""
    found = [(e.get("at") or "", f.get("label"), e) for f in doc.get("fields", []) for e in f.get("history") or []]
    edge = (datetime.fromisoformat(at) - timedelta(seconds=near)).isoformat(timespec="seconds")
    times = [t for t, _, _ in found if edge <= t <= at]
    return [{"label": label, "before": e.get("before"), "after": e.get("after")} for t, label, e in found if times and t == max(times)]
