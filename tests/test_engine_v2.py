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
