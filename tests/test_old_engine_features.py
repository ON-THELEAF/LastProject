"""옛 방식(A/B 경로) 확정(결정 62) 뒤에도 남겨야 하는 네 기능을 실제 process_document·masked_copy로 돌려 확인한다.
모델은 가짜(test_bundle2a.Calls), 문서는 글자가 든 PDF(값은 모두 가짜)."""
import pypdfium2 as pdfium

from test_bundle2a import BOX, Calls, by_label, register, run
import Fuc.read_pipeline.read_pipeline as rp


def test_old_engine_rows_have_source_of_box(tmp_path, monkeypatch, cert_lines):
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": BOX}, {"label": "과정명", "kind": "text"}])
    Calls(monkeypatch, {.1: "김하늘"}, joint={"과정명": {"ans": "데이터 분석 실무 과정", "ans2": "데이터 분석 실무 과정"}}, zoom={.1: "김하늘"})
    f = by_label(run(tmp_path, cert_lines))
    assert (f["성명"]["source_of_box"], f["과정명"]["source_of_box"]) == ("상자", "AI")
    assert f["성명"]["status"] == "auto" and f["과정명"]["status"] == "review"


def test_ai_field_passing_all_checks_has_reason_location_ai(tmp_path, monkeypatch, cert_lines):
    """사유 이름은 기능명세서 FEAT-022·INTERFACE와 같다: "위치 출처 AI"."""
    register(monkeypatch, tmp_path, [{"label": "과정명", "kind": "text"}])
    Calls(monkeypatch, {}, joint={"과정명": {"ans": "데이터 분석 실무 과정", "ans2": "데이터 분석 실무 과정"}})
    f = by_label(run(tmp_path, cert_lines))["과정명"]
    assert f["reason"] == "위치 출처 AI — 확인하세요" and f["checks"] == {"second": True, "page": True}


def test_trial_form_keeps_box_fields_in_review(tmp_path, monkeypatch, cert_lines):
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": BOX}])
    p = tmp_path / "forms.json"
    import json
    data = json.loads(p.read_text(encoding="utf-8"))
    p.write_text(json.dumps({"수료증": {"fields": data["수료증"], "trial_left": 3}}, ensure_ascii=False), encoding="utf-8")
    Calls(monkeypatch, {.1: "김하늘"}, zoom={.1: "김하늘"})
    f = by_label(run(tmp_path, cert_lines))["성명"]
    assert f["status"] == "review" and f["reason"] == rp.R_TRIAL


def test_unknown_form_proposal_box_is_value_span_not_whole_line(tmp_path, monkeypatch, cert_lines):
    """양식 모름 문서(B경로)의 칸 상자는 라벨을 뺀 값 글자 자리만큼만(줄 전체 아님)."""
    from DB.forms import propose_form
    (tmp_path / "forms.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("BD_CUSTOM", str(tmp_path / "forms.json"))
    Calls(monkeypatch, {})
    monkeypatch.setattr(rp, "ask", lambda *a, **k: ['{"성명": "김하늘"}'] if "JSON" in a[3] else ["수료증"])
    doc = run(tmp_path, cert_lines)
    line = next(L for L in rp.read_pages(doc["files"], None)[1][0] if "김하늘" in L["text"])
    box = by_label(doc)["성명"]["line_box"]
    assert box[0] > line["x0"] + 5 and box[2] <= line["x1"] + 3        # '성명:' 라벨은 빠짐
    doc["fields"] = [{**x, "status": "confirmed"} for x in doc["fields"]]
    b = {x["label"]: x for x in propose_form(doc)["fields"]}["성명"]["box"]
    w = doc["page_sizes"][0][0]
    assert abs(b["x0"] - box[0] / w) < 0.001


def test_masked_copy_paints_rrn_on_old_engine(tmp_path):
    from conftest import make_pdf
    from Fuc.redact.redact import DEFAULT_MASK, masked_copy
    src = make_pdf(["주민등록표 등본", "성명: 김하늘", "주민등록번호: 900101-1234567"], tmp_path / "a.pdf")
    out, n = masked_copy([src], tmp_path / "masked.pdf", DEFAULT_MASK, None)
    assert n == 1 and len(pdfium.PdfDocument(out)) == 1
    pdf = pdfium.PdfDocument(out)
    assert pdf[0].get_textpage().get_text_range().strip() == ""      # 그림만 담은 PDF(글자 없음)


def test_value_box_whole_line_when_value_repeats():
    """값 글자가 줄에 두 번 이상 나오면 어느 자리인지 모르므로 줄 전체(확인 화면에서 엉뚱한 자리를 보지 않게)."""
    P = lambda t, x: {"text": t, "x0": x, "y0": 0, "x1": x + 10 * len(t), "y1": 20}
    line = {"text": "제1호 … 1", "x0": 0, "y0": 0, "x1": 110, "y1": 20, "parts": [P("제1호", 0), P("…", 50), P("1", 100)]}
    assert rp.value_box(line, "1") == [0, 0, 110, 20]
    one = {"text": "성명 김하늘", "x0": 0, "y0": 0, "x1": 90, "y1": 20, "parts": [P("성명", 0), P("김하늘", 60)]}
    assert rp.value_box(one, "김하늘") == [60, 0, 90, 20]
