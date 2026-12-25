"""양식 등록 제안과 새 양식 시험 기간(SPEC-020, 결정 54). 값은 모두 가짜."""
import json

import pytest

DOC = {"doc_name": "임대차 확인서", "new_type": True, "page_sizes": [[1000, 2000]],
       "page_words": [["임대차 확인서", "성명 김하늘", "주소 서울시 중구 세종대로 110", "위와 같이 확인합니다"]],
       "fields": [
           {"label": "성명", "kind": "name", "value": "김하늘", "status": "confirmed", "page": 1, "line_box": [100, 200, 300, 240]},
           {"label": "주소", "kind": "address", "value": "서울시 중구 세종대로 110", "status": "confirmed", "page": 1, "line_box": [100, 300, 700, 340]},
           {"label": "비고", "kind": "text", "value": "", "status": "confirmed", "page": 1, "line_box": None}]}


def test_propose_form_boxes_from_value_positions_and_words_without_values():
    from DB.forms import propose_form
    p = propose_form(DOC)
    assert p["name"] == "임대차 확인서"
    f = {x["label"]: x for x in p["fields"]}
    assert f["성명"]["box"] == {"page": 1, "x0": 0.1, "y0": 0.1, "x1": 0.3, "y1": 0.12}
    assert "box" not in f["비고"]                      # 값 자리가 없으면 상자 없이(관리자가 그림)
    assert p["words"] == ["임대차 확인서", "위와 같이 확인합니다"]     # 읽은 값이 든 줄은 빼고 저장(이미지·값 저장 안 함)


def test_propose_form_only_after_review_done():
    from DB.forms import propose_form
    with pytest.raises(ValueError, match="확인"):
        propose_form({**DOC, "fields": [{**DOC["fields"][0], "status": "review"}]})
    with pytest.raises(ValueError, match="양식 모름"):
        propose_form({**DOC, "new_type": False})


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_CUSTOM", str(tmp_path / "forms.json"))
    return tmp_path / "forms.json"


def test_new_form_trial_counts_five_clean_docs_and_resets_on_edit(store):
    from DB import storage
    storage.save_custom_type("임대차 확인서", ["성명"], words=["임대차 확인서"], trial=True)
    assert storage.custom_forms()["임대차 확인서"]["trial_left"] == 5
    docs = [store.with_name(f"{i}.png") for i in range(9)]
    for f in docs:
        f.write_text(f.name)
    for f in docs[:3]:
        storage.count_trial("임대차 확인서", [f], {}, True)
    assert storage.custom_forms()["임대차 확인서"]["trial_left"] == 2
    storage.count_trial("임대차 확인서", [docs[3]], {"성명": 1}, True)          # 고친 칸이 있으면 다음 5건을 다시 센다
    assert storage.custom_forms()["임대차 확인서"]["trial_left"] == 5
    for f in docs[4:]:
        storage.count_trial("임대차 확인서", [f], {}, True)
    assert storage.custom_forms()["임대차 확인서"]["trial_left"] == 0
    assert "trial_left" not in json.loads(store.read_text(encoding="utf-8"))["임대차 확인서"]


def test_trial_form_fields_never_auto():
    from Fuc.read_pipeline.read_pipeline import R_TRIAL, apply_trial
    out = [{"status": "auto", "reason": ""}, {"status": "review", "reason": "x"}]
    got = apply_trial({"trial_left": 3}, out)
    assert [(o["status"], o["reason"]) for o in got] == [("review", R_TRIAL), ("review", "x")]
    assert apply_trial({"trial_left": 0}, out) == out


def test_export_counts_trial_once_per_doc(store, tmp_path, monkeypatch):
    from DB import storage
    from service import DesktopService
    storage.save_custom_type("임대차 확인서", ["성명"], words=["임대차 확인서"], trial=True)
    (tmp_path / "a.pdf").write_text("원본")
    doc = {"source": ["a.pdf"], "files": [str(tmp_path / "a.pdf")], "doc_name": "임대차 확인서", "fields": [
        {"label": "성명", "kind": "name", "value": "김하늘", "read_value": "김하늘", "status": "confirmed", "reason": "", "page": 1}]}
    svc = DesktopService.__new__(DesktopService)
    svc.export([doc], ["csv"], tmp_path / "o")
    svc.export([doc], ["csv"], tmp_path / "o2")
    assert storage.custom_forms()["임대차 확인서"]["trial_left"] == 4


def test_service_save_with_proposal_starts_trial(store):
    from service import DesktopService
    import bridgedocs as bd
    svc = DesktopService.__new__(DesktopService)
    p = svc.propose_form(DOC)
    svc.save_custom_type(p["name"], [f["label"] for f in p["fields"]], {f["label"]: f["kind"] for f in p["fields"]},
                         boxes={f["label"]: f["box"] for f in p["fields"] if "box" in f}, words=p["words"], trial=True)
    fm = bd.custom_forms()["임대차 확인서"]
    assert fm["trial_left"] == 5 and fm["fields"]["성명"]["box"]["x0"] == 0.1 and "김하늘" not in " ".join(fm["words"])


def test_propose_form_words_drop_split_values_and_numbers():
    from DB.forms import propose_form
    doc = {**DOC, "page_words": [["임대차 확인서", "주소 서울시 중구", "세종대로 110", "연락처 010-9876-5432", "확인자 박서준", "위와 같이 확인합니다"]],
           "fields": [{**DOC["fields"][1], "value": "서울시 중구 세종대로 110"}, {**DOC["fields"][0], "value": "김하늘", "read_value": "박서준"}]}
    assert propose_form(doc)["words"] == ["임대차 확인서", "위와 같이 확인합니다"]


def test_export_does_not_count_source_doc_and_survives_broken_store(store, tmp_path):
    from DB import storage
    from service import DesktopService
    storage.save_custom_type("임대차 확인서", ["성명"], words=["임대차 확인서"], trial=True)
    svc = DesktopService.__new__(DesktopService)
    src = {"source": ["a.pdf"], "doc_name": "임대차 확인서", "new_type": True, "fields": [
        {"label": "성명", "kind": "name", "value": "김하늘", "status": "confirmed", "reason": "", "page": 1}]}
    svc.export([src], ["csv"], tmp_path / "o")
    assert storage.custom_forms()["임대차 확인서"]["trial_left"] == 5      # 양식을 만든 문서는 세지 않음
    store.write_text("{깨짐", encoding="utf-8")
    doc = {**src, "new_type": False}
    assert svc.export([doc], ["csv"], tmp_path / "o2")                  # 셀 수 없어도 내보내기는 성공
