"""영어 문서는 측정을 통과하기 전까지 모든 칸을 확인 필요로 둔다(결정 22·81)."""
import pytest
from PIL import Image

from Fuc.read_pipeline import read_pipeline as rp

KO = "재직 증명서 성명 김하늘 부서 총무과 위 사람은 재직 중임을 증명합니다"
EN = "Certificate of Employment Name Kim Haneul Department General Affairs"
WHY = "영어 문서(아직 측정하지 않음) — 확인하세요"


def read(monkeypatch, *pages, form=None, trial=0):
    box = {"page": 1, "x0": .1, "y0": .1, "x1": .5, "y1": .2}
    fm = {"id": "custom", "name": "갑", "words": [], "anchors": [{"text": "갑", "page": 1, "x": .1, "y": .1}], "rules": [], "trial_left": trial,
          "fields": {k: {"key": k, "label": k, "kind": "text", "box": box} for k in ("성명", "부서")}}
    read_field = {"성명": {"value": "김하늘", "status": "auto", "reason": "", "checks": {}, "candidates": []},
                  "부서": {"value": "총무과", "status": "review", "reason": "앞선 사유", "checks": {}, "candidates": ["총무부"]}}
    lines = [[{"text": t, "x0": 0, "y0": 0, "x1": 9, "y1": 9}] if t else [] for t in pages]
    img = Image.new("RGB", (100, 100))
    monkeypatch.setattr(rp, "custom_forms", lambda: {"갑": fm})
    monkeypatch.setattr(rp, "title_state", lambda *a: "same")      # 제목 규칙은 test_title_exact.py에서 본다
    monkeypatch.setattr(rp, "match_form", lambda *a: ("갑", [("갑", 1.0)]))
    monkeypatch.setattr(rp, "read_pages", lambda *a: ([img] * len(pages), lines, ["ocr"] * len(pages)))
    monkeypatch.setattr(rp, "read_a_field", lambda sp, *a: read_field[sp["key"]])
    monkeypatch.setattr(rp, "align_page", lambda fm, img, *a: (img, None, False))
    r = rp.process_document(["a.png"], None, None, None, form=form)
    assert [f["value"] for f in r["fields"]] == ["김하늘", "총무과"]                        # 값은 바꾸지 않는다
    assert (r["fields"][1]["reason"], r["fields"][1]["candidates"]) == ("앞선 사유", ["총무부"])   # 이미 확인 필요인 칸은 그대로
    return r


@pytest.mark.parametrize("pages", [[EN], [KO, EN], [EN, KO], [EN, ""], ["Kim 1234-5678 2026.12.26 (*)"]])
def test_english_document_is_all_review(monkeypatch, pages):
    r = read(monkeypatch, *pages)
    assert (r["fields"][0]["status"], r["fields"][0]["reason"]) == ("review", WHY)
    assert r["summary"] == {"auto": 0, "review": 2}


@pytest.mark.parametrize("pages", [[KO], [KO, KO], [KO + " A4 210mm"], [KO, ""], ["", ""], ["1234-5678 (2026.12.26)"], ["가나 AB"]])
def test_korean_document_is_unchanged(monkeypatch, pages):
    r = read(monkeypatch, *pages)
    assert (r["fields"][0]["status"], r["fields"][0]["reason"]) == ("auto", "")
    assert r["summary"] == {"auto": 1, "review": 1}


def test_chosen_form_and_trial_form(monkeypatch):
    assert read(monkeypatch, EN, form="갑")["fields"][0]["reason"] == WHY
    assert read(monkeypatch, KO, form="갑")["fields"][0]["status"] == "auto"
    assert read(monkeypatch, EN, trial=3)["fields"][0]["reason"] == rp.R_TRIAL       # 앞선 사유(시험 기간)는 그대로
