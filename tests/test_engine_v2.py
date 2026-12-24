"""2-3 엔진 새 방식(결정 50~61). 공통 검사(형식 확대·OCR 후보)와 새 흐름의 단위 테스트."""
import pytest

from Fuc.hallucination_check.verify import decide, format_problem


def L(lines):
    return [{"text": t} for t in lines]


# ── 형식 검사 확대(결정 52): 확인 필요로만 보낸다 ──
@pytest.mark.parametrize("spec,value,bad", [
    ({"label": "계약일", "kind": "date"}, "2026년 3월 1일", False),
    ({"label": "계약일", "kind": "date"}, "2026. 02. 30.", True),        # 없는 날짜
    ({"label": "계약일", "kind": "date"}, "26.03.01", False),
    ({"label": "계약일", "kind": "date"}, "2026년 3월", True),            # 일까지 없음
    ({"label": "보증금", "kind": "amount"}, "금 일천만원정 (₩10,000,000)", False),
    ({"label": "보증금", "kind": "amount"}, "10,000,000원", False),
    ({"label": "보증금", "kind": "amount"}, "1O,000,000원", True),        # 영문 O 오독
    ({"label": "사업자등록번호", "kind": "number"}, "220-81-62517", False),  # 검증 숫자 맞음
    ({"label": "사업자등록번호", "kind": "number"}, "220-81-62518", True),
    ({"label": "법인등록번호", "kind": "number"}, "110111-0005078", False),
    ({"label": "법인등록번호", "kind": "number"}, "110111-0005079", True),
    ({"label": "전화번호", "kind": "number"}, "02=321-4567", True),
    ({"label": "성명", "kind": "name"}, "김하늘", False),
])
def test_format_problem(spec, value, bad):
    assert bool(format_problem(spec, value)) is bad


def test_format_check_off_without_common(monkeypatch):
    """BD_COMMON=0(옛 방식 그대로 측정)이면 확대한 검사는 끄고 12-02의 번호 모양 검사만 남는다."""
    monkeypatch.setenv("BD_COMMON", "0")
    assert format_problem({"label": "계약일", "kind": "date"}, "2026. 02. 30.") == ""
    assert format_problem({"label": "전화번호", "kind": "number"}, "02=321-4567")


def test_bad_date_sends_to_review_without_changing_value():
    spec = {"label": "계약일", "kind": "date"}
    r = decide(spec, "2026. 02. 30.", "2026. 02. 30.", L(["계약일 2026. 02. 30."]), path="A")
    assert r["status"] == "review" and "날짜" in r["reason"] and r["value"] == "2026-02-30"   # 기존 clean()의 표기 정리만, 날짜를 고치지 않음


# ── OCR 후보(FEAT-039): CTC prefix beam search ──
def test_ctc_candidates_sum_paths_and_rank():
    """'가'와 '각'이 헷갈린 줄: 같은 글로 접히는 경로 확률을 더해 순서대로 낸다."""
    import numpy as np
    from Fuc.path_a_ocr.ctc_beam import ctc_candidates
    chars = ["blank", "가", "각", " "]
    probs = np.array([[0.1, 0.5, 0.4, 0.0],     # 시점 1: 가 0.5 / 각 0.4
                      [0.9, 0.05, 0.05, 0.0]])   # 시점 2: 거의 blank
    c = ctc_candidates(probs, chars)
    assert [t for t, _ in c[:2]] == ["가", "각"]
    assert c[0][1] == pytest.approx(0.5 * 0.9 + 0.5 * 0.05 + 0.1 * 0.05, abs=1e-6)   # 가·blank + 가·가 + blank·가
    assert sum(p for _, p in c) <= 1.0


def test_ocr_gap():
    from Fuc.path_a_ocr.ctc_beam import ocr_gap
    assert ocr_gap([("연북로", 0.52), ("연복로", 0.40)]) == pytest.approx(0.12)
    assert ocr_gap([("김하늘", 0.97)]) == pytest.approx(0.97)
    assert ocr_gap([]) is None


def test_alternatives_swap_one_piece_at_a_time():
    from Fuc.path_a_ocr.ctc_beam import alternatives
    pieces = [[("서울시", 0.9), ("서울사", 0.05)], [("연북로", 0.5), ("연복로", 0.4)]]
    assert alternatives(pieces) == ["서울사 연북로", "서울시 연복로"]


@pytest.fixture(scope="module")
def ocr():
    import bridgedocs as bd
    return bd.make_ocr()


@pytest.mark.gpu
def test_line_candidates_top1_matches_ocr(tmp_path, cert_lines, ocr):
    """조각을 다시 인식해 받은 후보의 1등은 PaddleOCR가 읽은 글과 같다(순서도 1:1)."""
    import time
    from conftest import make_pdf
    import bridgedocs as bd
    from Fuc.path_a_ocr.ctc_beam import line_candidates
    img = bd.load_pages([make_pdf(cert_lines, tmp_path / "c.pdf")])[0]
    img.save(tmp_path / "p.png")
    items = bd.ocr_items(ocr, tmp_path / "p.png")
    crops = [img.crop((round(i["x0"]), round(i["y0"]), round(i["x1"]), round(i["y1"]))) for i in items]
    t = time.perf_counter()
    cands = line_candidates(ocr, crops)
    took = time.perf_counter() - t
    assert len(cands) == len(items)
    same = sum(c and c[0][0].replace(" ", "") == i["text"].replace(" ", "") for c, i in zip(cands, items))
    assert same >= len(items) - 1, [(i["text"], c[:2]) for c, i in zip(cands, items)]
    assert took < 2.0, f"{len(items)}조각 {took:.2f}초"


SPEC_ADDR = {"label": "주소", "kind": "text"}
BASE = {"value": "제주시 연북로 12", "status": "auto", "reason": "", "checks": {"second": True, "page": True}, "candidates": []}


def test_qwen_matches_second_candidate_goes_first():
    from Fuc.read_pipeline.read_pipeline import ocr_candidate_check
    pieces = [[("제주시", 0.99)], [("연북로", 0.6), ("연복로", 0.35)], [("12", 0.99)]]
    r = ocr_candidate_check(SPEC_ADDR, {**BASE, "checks": {"second": False, "page": True}}, pieces, "제주시 연복로 12")
    assert r["status"] == "review" and "Qwen 불일치" in r["reason"] and r["candidates"][0] == "제주시 연복로 12"
    assert r["value"] == "제주시 연북로 12"       # 값은 바꾸지 않는다


def test_small_gap_is_review_large_gap_stays_auto():
    from Fuc.read_pipeline.read_pipeline import ocr_candidate_check
    close = [[("제주시", 0.99)], [("연북로", 0.50), ("연복로", 0.45)], [("12", 0.99)]]
    far = [[("제주시", 0.99)], [("연북로", 0.95), ("연복로", 0.02)], [("12", 0.99)]]
    assert ocr_candidate_check(SPEC_ADDR, BASE, close, "제주시 연북로 12")["reason"].startswith("OCR 오독 의심(후보 차이)")
    r = ocr_candidate_check(SPEC_ADDR, BASE, far, "제주시 연북로 12")
    assert r["status"] == "auto" and r["checks"]["ocr_gap"] == pytest.approx(0.93)


@pytest.mark.gpu
def test_box_read_gives_candidates_per_piece(tmp_path, cert_lines, ocr):
    from conftest import make_pdf
    import bridgedocs as bd
    from Fuc.path_a_ocr.box_read import read_box_info
    from test_bundle2a import value_box
    pdf = make_pdf(cert_lines, tmp_path / "c.pdf")
    info = read_box_info(ocr, bd.load_pages([pdf])[0], value_box(pdf, "김하늘"), cands=True)
    assert info["cands"] and info["cands"][0][0][0].replace(" ", "") == "김하늘"


def test_merge_candidates_drops_label_marks():
    from Fuc.path_a_ocr.ctc_beam import merge_candidates
    m = merge_candidates([(":김하늘", 0.57), ("김하늘", 0.27), (": 김하늘", 0.12), ("김하놀", 0.02)], " :：·|")
    assert m[0][0] == "김하늘" and m[0][1] == pytest.approx(0.96) and m[1][0] == "김하놀"


# ── 새 방식(결정 50·51·60): 글자 조각 번호 + "번호, 잘라 낼 부분" 답 + 번호 검사 ──
def page_lines():
    """lines_xy 모양의 쪽 글자 줄 2개(조각 4개)."""
    P = lambda t, x: {"text": t, "x0": x, "y0": 0, "x1": x + 50, "y1": 10, "score": 0.99}
    return [[{"text": "성명 김하늘", "parts": [P("성명", 0), P("김하늘", 60)]},
             {"text": "주소 서울시 중구 세종대로 110", "parts": [P("주소", 0), P("서울시 중구 세종대로 110", 60)]}]]


def test_empty_pieces_get_no_number():
    from Fuc.read_pipeline.engine_v2 import pieces_of
    P = lambda t, x: {"text": t, "x0": x, "y0": 0, "x1": x + 9, "y1": 9}
    ps = pieces_of([[{"text": "a b", "parts": [P("a", 0), P(" ", 10), P("b", 20)]}]], ["pdf_text"])
    assert [(p["id"], p["text"]) for p in ps] == [("1-1", "a"), ("1-2", "b")]


def test_pieces_numbered_in_reading_order():
    from Fuc.read_pipeline.engine_v2 import pieces_of
    ps = pieces_of(page_lines(), ["ocr"])
    assert [(p["id"], p["text"], p["source"]) for p in ps] == [
        ("1-1", "성명", "ocr"), ("1-2", "김하늘", "ocr"), ("1-3", "주소", "ocr"), ("1-4", "서울시 중구 세종대로 110", "ocr")]


def test_numbered_list_one_line_per_text_line():
    from Fuc.read_pipeline.engine_v2 import numbered_list, pieces_of
    assert numbered_list(pieces_of(page_lines(), ["pdf_text"]), 0) == "[1-1] 성명  [1-2] 김하늘\n[1-3] 주소  [1-4] 서울시 중구 세종대로 110"


@pytest.mark.parametrize("answer,value,problem", [
    ([["1-2", "김하늘"]], "김하늘", ""),
    ([["1-4", "세종대로110"]], "세종대로 110", ""),             # 띄어쓰기 차이만 허용, 값은 조각의 원래 글자
    ([["1-4", "서울시 중구"], ["1-4", "세종대로 110"]], None, "번호 검사 실패"),   # 같은 번호 두 번
    ([["1-4", "세종대로 11O"]], None, "번호 검사 실패"),          # 비슷한 글자 맞추기는 하지 않는다
    ([["1-9", "김하늘"]], None, "번호 검사 실패"),                # 없는 번호
    ([["1-4", "세종대로"], ["1-2", "김하늘"]], None, "번호 검사 실패"),   # 읽기 순서와 거꾸로
    ([["1-2", "하늘"]], "하늘", ""),
    (None, "", ""),                                             # 못 찾음
])
def test_value_from_ids(answer, value, problem):
    from Fuc.read_pipeline.engine_v2 import pieces_of, value_from_ids
    r = value_from_ids(answer, pieces_of(page_lines(), ["ocr"]))
    assert r["problem"].startswith(problem) and (value is None or r["value"] == value)


def test_value_from_ids_ambiguous_repeat_is_review():
    from Fuc.read_pipeline.engine_v2 import pieces_of, value_from_ids
    P = {"text": "1 1", "x0": 0, "y0": 0, "x1": 9, "y1": 9, "score": 1}
    ps = pieces_of([[{"text": "1 1", "parts": [P]}]], ["ocr"])
    r = value_from_ids([["1-1", "1"]], ps)
    assert r["problem"] and "자리" in r["problem"] and r["ambiguous"]


def test_parse_ids_answer():
    from Fuc.read_pipeline.engine_v2 import parse_ids_answer
    ans = "항목: 성명: [1-2] 김하늘\n주소: 없음\n기타: [1-3]\n주소2: [1-4] 서울시 중구\n주소2: [1-5] 세종대로 110\n모름: [1-6] x\n설명 문장"
    got = parse_ids_answer(ans, ["성명", "주소", "기타", "주소2"])
    assert got == {"성명": [["1-2", "김하늘"]], "주소": None, "기타": "bad", "주소2": [["1-4", "서울시 중구"], ["1-5", "세종대로 110"]]}


def test_new_engine_flow_box_auto_ai_review(tmp_path, monkeypatch, cert_lines):
    """BD_ENGINE=new: 상자 칸은 옛 A경로 그대로(자동 확정 가능), 상자 없는 칸은 Qwen이 고른 조각 글자로 값을 만들고 늘 확인 필요."""
    import re
    from test_bundle2a import BOX, Calls, by_label, register, run
    from Fuc.read_pipeline import engine_v2
    monkeypatch.setenv("BD_ENGINE", "new")
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": BOX}, {"label": "과정명", "kind": "text"}])
    Calls(monkeypatch, {.1: "김하늘"}, zoom={.1: "김하늘"})
    asked = []

    def fake_ask(model, proc, img, prompt, max_new=64):
        asked.append(prompt)
        pid = re.search(r"\[(\d+-\d+)\] [^\[\n]*데이터 분석", prompt)[1]
        return ["과정명: [%s] 데이터분석 실무 과정" % pid, img.size]     # 띄어쓰기만 다르게 답해도 원래 글자로
    monkeypatch.setattr(engine_v2, "ask", fake_ask)
    monkeypatch.setattr(engine_v2, "zoom_raw", lambda *a, **k: "")
    r = run(tmp_path, cert_lines)
    f = by_label(r)
    assert r["engine"] == "new"
    assert f["성명"]["source_of_box"] == "상자" and f["성명"]["status"] == "auto"
    c = f["과정명"]
    assert c["source_of_box"] == "AI" and c["status"] == "review" and c["value"] == "데이터 분석 실무 과정"
    assert c["reason"].startswith("위치 출처 AI") and c["checks"]["ids"] is True and c["glyph_ids"]
    assert "값을 새로 쓰거나 고치지 마세요" in asked[0] and "과정명" in asked[0]


def test_old_engine_rows_also_have_source_of_box(tmp_path, monkeypatch, cert_lines):
    from test_bundle2a import BOX, Calls, by_label, register, run
    register(monkeypatch, tmp_path, [{"label": "성명", "kind": "name", "box": BOX}, {"label": "과정명", "kind": "text"}])
    Calls(monkeypatch, {.1: "김하늘"}, joint={"과정명": {"ans": "데이터 분석 실무 과정", "ans2": "데이터 분석 실무 과정"}}, zoom={.1: "김하늘"})
    f = by_label(run(tmp_path, cert_lines))
    assert (f["성명"]["source_of_box"], f["과정명"]["source_of_box"]) == ("상자", "AI")


def test_edge_overs_px_and_ratio(monkeypatch):
    from Fuc.path_a_ocr import box_read as br
    item = {"x0": 95, "x1": 130, "y0": 10, "y1": 40, "cx": 112, "cy": 25}   # 왼쪽 선(100)을 5px 넘음, 높이 30
    px, ratio = br.edge_overs([item], [item], (100, 0, 300, 60))
    assert px == 5 and ratio == pytest.approx(5 / 30)
    assert br.edge_hit(1.5, 0.05) is False and br.edge_hit(2.5, 0.05) is True      # 옛 2px
    monkeypatch.setenv("BD_EDGE", "ratio")
    assert br.edge_hit(2.5, 0.05) is False and br.edge_hit(1.0, 0.1) is True       # 글자 높이 대비


def test_value_from_ids_rejects_other_page_ids():
    from Fuc.read_pipeline.engine_v2 import pieces_of, value_from_ids
    ps = pieces_of(page_lines() + page_lines(), ["ocr", "ocr"])
    assert value_from_ids([["2-2", "김하늘"]], ps, page=0)["problem"].startswith("번호 검사 실패")
    assert value_from_ids([["1-2", "김하늘"]], ps, page=0)["value"] == "김하늘"


def test_line_candidates_mismatch_returns_empty(monkeypatch):
    import numpy as np
    from PIL import Image
    from Fuc.path_a_ocr import ctc_beam

    class Post:
        character = ["blank", "가"]
        def __call__(self, pred, **kw):
            return []

    class Rec:
        post_op = Post()
        def predict(self, imgs):
            self.post_op((np.full((1, 2, 2), 0.5),))     # 조각 2개를 넣었는데 확률 배열은 1개
            return []

    class Ocr:
        class paddlex_pipeline:
            class _pipeline:
                text_rec_model = Rec()
    crops = [Image.new("RGB", (8, 8)), Image.new("RGB", (8, 8))]
    assert ctc_beam.line_candidates(Ocr, crops) == []
    assert isinstance(Ocr.paddlex_pipeline._pipeline.text_rec_model.post_op, Post)      # 원래대로 돌려놓음


def test_ocr_candidate_keeps_earlier_reason():
    from Fuc.read_pipeline.read_pipeline import ocr_candidate_check
    pieces = [[("제주시", 0.99)], [("연북로", 0.6), ("연복로", 0.35)], [("12", 0.99)]]
    r0 = {**BASE, "status": "review", "reason": "번호 형식이 맞지 않음 — 확인하세요", "checks": {"second": False, "page": True}}
    r = ocr_candidate_check(SPEC_ADDR, r0, pieces, "제주시 연복로 12")
    assert r["reason"].startswith("번호 형식") and r["candidates"][0] == "제주시 연복로 12"


def test_field_named_hangmok_kept():
    from Fuc.read_pipeline.engine_v2 import parse_ids_answer
    assert parse_ids_answer("항목: [1-2] 김하늘", ["항목"]) == {"항목": [["1-2", "김하늘"]]}


def test_qwen_parts_recorded_for_measurement():
    from Fuc.read_pipeline.engine_v2 import decide_ai, pieces_of, value_from_ids
    got = value_from_ids([["1-2", "김하늘"]], pieces_of(page_lines(), ["ocr"]))
    bad = value_from_ids([["1-4", "세종대로 11O"]], pieces_of(page_lines(), ["ocr"]))
    assert got["parts"] == ["김하늘"] and bad["parts"] == ["세종대로 11O"]
    r = decide_ai({"label": "주소", "kind": "text"}, bad, None, False)
    assert r["checks"]["qwen_parts"] == ["세종대로 11O"] and r["status"] == "review"
