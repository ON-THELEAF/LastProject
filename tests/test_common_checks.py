"""공통 검사(결정 59·62~66): 형식 확대·OCR 후보·가장자리 기준. 엔진은 옛 방식(A/B 경로)."""
import pytest

from Fuc.hallucination_check.verify import decide, format_problem


def L(lines):
    return [{"text": t} for t in lines]


# ── 형식 검사 확대(결정 52·64): 확인 필요로만 보낸다 ──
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
    ({"label": "법인등록번호", "kind": "number"}, "110111-0005079", False),   # 검증 숫자는 사업자등록번호만(결정 64)
    ({"label": "주민등록번호", "kind": "number"}, "900101-1234560", False),
    ({"label": "법인등록번호", "kind": "number"}, "110111-000507", True),     # 자릿수는 본다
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


# ── 이름에 붙은 글자·주소의 붙은 숫자(결정 76): 자동 확정을 막고, [전체 확정]·[승인]에서도 경고한다(결정 77) ──
NAME, ADDR = {"label": "후견인 성명", "kind": "name"}, {"label": "신청인 주소", "kind": "text"}


@pytest.mark.parametrize("spec,value,word", [
    (NAME, "김하늘i", "이름"), (NAME, "김하늘 1", "이름"), (NAME, "김하늘.", "이름"),
    (ADDR, "제주시 연북로334105동 805호", "주소"), (ADDR, "제주시 연북로 33410 805호", "주소"),
    (ADDR, "제주시 연북로123번길45101", "주소"), (ADDR, "제주시 연북로 9804층", "주소"), (ADDR, "제주시 연북로 12, 9804 층", "주소"),
    (NAME, "김하늘", ""), (NAME, " 김하늘 ", ""), (NAME, "김 하늘", ""), (NAME, "주식회사 가나다", ""),
    (ADDR, "제주시 연북로 334 105동 805호", ""), (ADDR, "제주시 연북로123번길 45", ""), (ADDR, "제주시 연북로 980, 4층", ""),
    (ADDR, "제주시 연북로 1234", ""), (ADDR, "제주시 연북로 12 1105호", ""),
    ({"label": "비고", "kind": "text"}, "연북로334105동", ""),        # 주소 칸이 아님
    ({"label": "상호", "kind": "text"}, "가나다i", ""),               # 이름 종류가 아님
])
def test_stuck_letters_or_digits_block_auto(spec, value, word):
    from Fuc.export.export import value_problem
    r = decide(spec, value, value, L([value]), path="A")
    assert r["status"] == ("review" if word else "auto") and r["reason"].startswith(word)
    assert r["value"] == value.strip()                  # 값은 고치지 않는다
    assert value_problem(spec, value).startswith(word) and bool(value_problem(spec, value)) is bool(word)


def test_stuck_address_is_judged_after_qwen_spacing():
    """두 번째 판독의 띄어쓰기로 제대로 띄어진 주소는 자동 확정으로 남는다(결정 71 → 76)."""
    good = "제주시 연북로 334 105동 805호"
    r = decide(ADDR, "제주시연북로334105동805호", good, L(["제주시연북로334105동805호"]), path="A")
    assert (r["status"], r["value"]) == ("auto", good)


def test_stuck_check_keeps_earlier_reason():
    from Fuc.hallucination_check.verify import stuck_problem
    assert stuck_problem(NAME, "가나다(주)")        # 이 모양은 decide에서 페이지 대조에 먼저 걸린다
    r = decide(NAME, "김하늘i", "박바다", L(["김하늘i"]), path="A")
    assert r["reason"].startswith("두 번째 판독 값이 다름")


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


def test_small_gap_is_recorded_not_review():
    """OCR 후보 1·2등 확률 차이는 기록만, 확인 필요 사유가 아니다(결정 65)."""
    from Fuc.read_pipeline.read_pipeline import ocr_candidate_check
    close = [[("제주시", 0.99)], [("연북로", 0.50), ("연복로", 0.45)], [("12", 0.99)]]
    r = ocr_candidate_check(SPEC_ADDR, BASE, close, "제주시 연북로 12")
    assert r["status"] == "auto" and r["checks"]["ocr_gap"] == pytest.approx(0.05) and r["candidates"] == []


def test_edge_rule_is_glyph_height_ratio():
    """가장자리 걸림 = 글자 높이 × 0.069(결정 66). 150dpi 글자 높이 29px이면 2px가 기준."""
    from Fuc.path_a_ocr import box_read as br
    item = {"x0": 95, "x1": 130, "y0": 10, "y1": 40, "cx": 112, "cy": 25}   # 왼쪽 선(100)을 5px 넘음, 높이 30
    px, ratio = br.edge_overs([item], [item], (100, 0, 300, 60))
    assert px == 5 and ratio == pytest.approx(5 / 30)
    assert br.EDGE_RATIO == 0.069
    assert br.edge_hit(1.9 / 29) is False and br.edge_hit(2.1 / 29) is True
