"""2026-12-31 승인한 엔진 변경 세 가지: 제목이 똑같이 읽힌 문서만 자동 확정, 관계 칸, 주소의 마침표. 모두 자동 확정을 줄이기만 한다."""
import pytest
from PIL import Image

from Fuc.export import export
from Fuc.hallucination_check.verify import R_ADDR_DOT, R_RELATION, decide, stuck_problem
from Fuc.read_pipeline import read_pipeline as rp

BOX = {"page": 1, "x0": .1, "y0": .1, "x1": .5, "y1": .2}


def anchors(*texts):
    return [{"text": t, "page": 1, "x": .5, "y": .05 + i / 100} for i, t in enumerate(texts)]


def form(name, *texts):
    return {"id": "custom", "name": name, "words": list(texts), "anchors": anchors(*texts), "rules": [],
            "fields": {k: {"key": k, "label": k, "kind": "text", "box": BOX} for k in ("성명", "주소")}}


def lines(*texts):
    return [[{"text": t, "x0": 0, "y0": i * 20, "x1": 100, "y1": i * 20 + 10} for i, t in enumerate(texts)]]


def read(monkeypatch, fm, texts, form=None, rows=None):
    """등록 양식 fm으로 읽은 결과. rows: 칸마다 엔진이 낸 (상태, 사유)."""
    rows = iter(rows or [("auto", "")] * 2)

    def a_field(*a):
        status, reason = next(rows)
        return {"value": "값", "status": status, "reason": reason, "checks": {}, "candidates": []}
    monkeypatch.setattr(rp, "custom_forms", lambda: {fm["name"]: fm})
    monkeypatch.setattr(rp, "match_form", lambda *a: (fm["name"], []))
    monkeypatch.setattr(rp, "read_pages", lambda *a: ([Image.new("RGB", (100, 100))], lines(*texts), ["ocr"]))
    monkeypatch.setattr(rp, "read_a_field", a_field)
    monkeypatch.setattr(rp, "find_transform", lambda *a: [[1, 0, 0], [0, 1, 0]])
    monkeypatch.setattr(rp, "warp", lambda i, m: i)
    monkeypatch.setattr(rp, "to_page", lambda m, b: list(b))
    return rp.process_document(["a.png"], None, None, None, form=form)


BROKER = form("일반중개계약서", "일반중개계약서", "중개의뢰인")


def state(r):
    return r["form_match"]["title"], [(f["status"], f["reason"]) for f in r["fields"]]


@pytest.mark.parametrize("fm,texts", [
    (BROKER, ["일반중개계약서", "중개의뢰인"]),
    (BROKER, ["일반 중개 계약서", "중개의뢰인"]),                                # 띄어쓰기는 글자가 아니다
    (BROKER, ["일반중개", "계약서"]),                                         # 두 줄로 나뉘어 읽힌 제목
    (form("사망진단서", "사망진단서", "(시체검안서)"), ["사망진단서(시체검안서)"]),        # 옆에 인쇄된 글자가 한 줄로 이어짐
    (form("영수증", "교습비등 영수증 원부", "교습비등 영수증"), ["교습비등영수증원부 교습비등영수증"]),
])
def test_exact_title_keeps_auto(monkeypatch, fm, texts):
    assert state(read(monkeypatch, fm, texts)) == ("same", [("auto", "")] * 2)


@pytest.mark.parametrize("texts", [["전속중개계약서", "중개의뢰인"], ["일반중개계약셔"], ["신일반중개계약서"], ["일반중개계약서해지신청"]])
def test_title_different_by_even_one_letter_sends_every_field_to_review(monkeypatch, texts):
    title, fields = state(read(monkeypatch, BROKER, texts))
    assert title == "different" and fields == [("review", "양식 제목이 조금 달라요")] * 2


def test_title_reason_comes_first_and_keeps_the_reason_already_there(monkeypatch):
    r = read(monkeypatch, BROKER, ["전속중개계약서"], rows=[("review", "빈칸으로 보여요"), ("auto", "")])
    assert [f["reason"] for f in r["fields"]] == ["양식 제목이 조금 달라요 · 빈칸으로 보여요", "양식 제목이 조금 달라요"]
    assert r["summary"] == {"auto": 0, "review": 2}


def test_form_chosen_by_staff_follows_the_same_rule(monkeypatch):
    assert state(read(monkeypatch, BROKER, ["전속중개계약서"], form="일반중개계약서"))[0] == "different"


def test_form_whose_title_is_unknown_is_never_auto(monkeypatch):
    fm = form("우리 지점 서식", "고객 확인", "지점장")
    assert state(read(monkeypatch, fm, ["고객 확인", "지점장"])) == ("unknown", [("review", "양식 제목을 확인할 수 없어요")] * 2)


# ── [전체 확정]은 양식이 맞는지 고른 뒤에만
@pytest.mark.parametrize("title,ok,allowed", [("same", False, True), ("different", False, False), ("unknown", False, False), ("different", True, True), (None, False, True)])
def test_confirm_all_needs_the_form_to_be_checked(title, ok, allowed):
    f = {"key": "성명", "label": "성명", "kind": "text", "value": "값", "status": "review", "reason": ""}
    doc = {"form_match": {"status": "matched", **({"title": title} if title else {})}, "fields": [f], **({"form_ok": True} if ok else {})}
    if allowed:
        assert export.decide_all(doc)["fields"][0]["status"] == "confirmed"
    else:
        with pytest.raises(ValueError, match="이 양식이 맞는지"):
            export.decide_all(doc)


# ── 관계 칸
def spec(label):
    return {"key": label, "label": label, "kind": "text"}


def judged(label, value):
    """상자 칸을 두 번 똑같이 읽었고 쪽 글자에도 있을 때의 판정."""
    return decide(spec(label), value, value, [{"text": value}], path="A")


@pytest.mark.parametrize("label", ["관계", "신청인과의 관계", "보호의무자2 환자와의 관계"])
@pytest.mark.parametrize("value", ["손차", "자인", "환자"])
def test_unknown_relation_word_needs_review_and_keeps_the_value(label, value):
    r = judged(label, value)
    assert (r["value"], r["status"], r["reason"]) == (value, "review", R_RELATION)


@pytest.mark.parametrize("value", ["배우자", "부", "모", "자녀", "손자", "형제 자매", "며느리", "사위", "지인", "본인"])
def test_known_relation_word_stays_auto(value):
    assert judged("신청인과의 관계", value)["status"] == "auto"


def test_other_labels_are_not_relation_fields():
    assert judged("이해관계인", "손차")["status"] == "auto"


# ── 주소의 마침표
@pytest.mark.parametrize("value", ["세종특별자치시 한누리대로 74-6. 110동 117호", "경기도 용인시 동백중앙로 848 ."])
@pytest.mark.parametrize("label", ["중개사 주소", "사업장 소재지", "거소"])
def test_dot_in_address_needs_review_and_keeps_the_value(label, value):
    r = judged(label, value)
    assert (r["value"], r["status"], r["reason"]) == (value, "review", R_ADDR_DOT)


@pytest.mark.parametrize("label", ["전자우편주소", "이메일 주소", "신청인 전자 우편 주소", "홈페이지 주소"])
def test_dot_in_mail_or_web_address_is_normal(label):
    assert stuck_problem(spec(label), "hana@example.com") == ""


def test_address_without_a_dot_stays_auto():
    assert judged("주소", "서울특별시 송파구 올림픽로 868-14, 107동 117호")["status"] == "auto"
