"""읽지 않은 쪽 알림(결정 91): 등록 양식은 칸이 있는 쪽까지만, 양식 모름은 칸 15개를 채울 때까지만 읽는다."""
import pytest
from PIL import Image

from Fuc.read_pipeline import read_pipeline as rp

LINE = [{"text": "김하늘", "x0": 0, "y0": 0, "x1": 9, "y1": 9}]


def form(*box_pages, anchors=()):
    """box_pages: 칸마다 상자의 쪽(None이면 AI 칸)."""
    box = {"x0": .1, "y0": .1, "x1": .5, "y1": .2}
    return {"fields": {f"칸{i}": {"key": f"칸{i}", "label": f"칸{i}", "kind": "name", **({"box": {"page": p, **box}} if p else {})}
                       for i, p in enumerate(box_pages)},
            "anchors": [{"text": "갑", "page": p, "x": .1, "y": .1} for p in anchors]}


@pytest.mark.parametrize("fm,pages,want", [
    (form(1), 1, []),                       # 같음
    (form(1), 3, [2, 3]),                   # 많음
    (form(1, 2), 1, []),                    # 적음(없는 쪽 칸은 결정 78이 알린다)
    (form(1, 2), 3, [3]),
    (form(1, anchors=(1, 2)), 2, []),       # 2쪽이 안내문뿐인 두 쪽 양식
    (form(None), 1, []),                    # AI 칸만 있는 양식은 1쪽만 읽는다
    (form(None), 2, [2]),
    (form(None, 2), 2, []),
])
def test_registered_form(fm, pages, want):
    assert rp.unread_pages(fm, [], pages) == want


def process(monkeypatch, forms, name, per_page, pages):
    """process_document를 모델 없이. per_page: 양식 모름일 때 쪽마다 AI가 찾은 칸 수."""
    asked = []
    monkeypatch.setattr(rp, "custom_forms", lambda: forms)
    monkeypatch.setattr(rp, "read_pages", lambda *a: ([Image.new("RGB", (100, 100))] * pages, [LINE] * pages, ["ocr"] * pages))
    monkeypatch.setattr(rp, "title_state", lambda *a: "same")      # 제목 규칙은 test_title_exact.py에서 본다
    monkeypatch.setattr(rp, "match_form", lambda *a: (name, []))
    monkeypatch.setattr(rp, "find_transform", lambda *a: (1, 0, 0, 0))
    monkeypatch.setattr(rp, "ask_doc_type", lambda *a: "모르는 문서")
    monkeypatch.setattr(rp, "with_ocr", lambda q, lines: q)

    def ask(*a, **k):
        asked.append(1)
        i = len(asked) - 1
        return ["{" + ", ".join(f'"항목{i}가{n}": "값"' for n in range(per_page[i])) + "}"]
    monkeypatch.setattr(rp, "ask", ask)
    monkeypatch.setattr(rp, "read_new_fields", lambda fm, first, page_of, *a: [
        {"key": k, "label": k, "status": "review", "page": page_of[k] + 1, "value": "값"} for k in first])
    monkeypatch.setattr(rp, "read_a_field", lambda *a: {"value": "김하늘", "status": "auto", "reason": "", "checks": {}, "candidates": []})
    return rp.process_document(["a.png"], None, None, None), len(asked)


def test_result_carries_unread_pages_and_statuses_do_not_change(monkeypatch):
    fm = {"id": "custom", "name": "갑", "words": [], "rules": [], **form(1)}
    r, _ = process(monkeypatch, {"갑": fm}, "갑", [], 3)
    assert (r["pages"], r["unread_pages"], r["fields"][0]["status"]) == (3, [2, 3], "auto")


def test_unknown_form_reads_every_page_until_fifteen_fields(monkeypatch):
    r, asked = process(monkeypatch, {}, None, [2, 0, 3], 3)
    assert (asked, r["unread_pages"]) == (3, [])
    r, asked = process(monkeypatch, {}, None, [9, 9, 9], 3)
    assert (asked, len(r["fields"]), r["unread_pages"]) == (2, 15, [3])
    r, asked = process(monkeypatch, {}, None, [9, 9], 2)          # 마지막 쪽에서 채움
    assert (asked, r["unread_pages"]) == (2, [])
