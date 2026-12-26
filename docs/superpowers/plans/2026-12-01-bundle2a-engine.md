# 작업 묶음 2-A: 읽기 엔진 (A/B 경로 · 두 번째 판독 · 기본 양식 삭제) Implementation Plan

> 2026-12-21: 이 계획의 A/B 경로·DOCX 예외는 결정 50·53(결정 기록.md)으로 바뀌었다. 이미 끝난 작업의 기록으로 둔다. 새 엔진 계획은 2-2 설계 뒤 따로 작성한다.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 등록 양식의 칸은 칸 상자가 있으면 A경로(PaddleOCR로 상자 자리 읽기), 없으면 B경로(Qwen)로 읽고, 모든 칸이 "두 번째 판독 일치 + 페이지 글자 대조" 두 조건으로만 자동 확정되게 한다. 기본 양식 6종은 지운다.

**Architecture:** `process_document`가 양식의 칸마다 경로를 정한다(`box` 있음 → A, 없음 → B). 판정은 새 함수 `verify.decide` 하나로 모은다(옛 `compute_checks`의 양식별 규칙은 쓰지 않음). 결과의 칸마다 `path: "A"|"B"`와 `checks`(두 검사 결과)를 남긴다. 화면(2-B)은 이 결과 모양만 본다.

**Tech Stack:** Python 3, PaddleOCR(PP-OCRv5, 기존 `make_ocr`), Qwen3-VL-4B(기존 `ask`·`zoom_raw`), pymupdf, pytest.

**Spec:** `졸작 구조도_기능명세서.md` FEAT-007, FEAT-008, FEAT-022, FEAT-023, FEAT-024(데이터), FEAT-038(데이터) · `2단계 대조.md` 2·4·5절

**범위 밖(2-B 계획에서):** 서버 API·대기열, Astryx 화면(홈·읽기·칸 고르기·확인·내보내기), 칸 고르기 기억(FEAT-025), 칸 상자 그리기 화면(FEAT-038 화면). 로그인·SQLite·암호화는 5-1 기반 묶음.

## Global Constraints

- 자동 확정 조건은 "두 번째 판독 일치"와 "페이지 글자 대조" 두 가지뿐이다 (FEAT-022).
- 칸 종류 name·person·number·date, 또는 칸 이름에 '기관'·'발급'이 든 칸은 두 번째 판독을 그 자리를 잘라 확대한 이미지로 한다 (FEAT-022).
- A경로는 PaddleOCR로만 읽는다. 두 번째 판독은 같은 칸 상자를 2~3배 확대해 PaddleOCR로 다시 읽은 값 (2026-12-02 사용자 결정).
- 통과 기준: 자동 확정인데 틀린 칸 0, A경로 문서 1건 평균 12초 이하 (2026-12-02 사용자 결정).
- DOCX는 두 번째 판독 없이 페이지(문서) 글자 대조만 통과하면 자동 확정 (FEAT-022).
- B경로 칸은 두 검사를 다 거치되 상태는 항상 `review` (FEAT-022, FEAT-023).
- 칸 상자: `{"page": int(1부터), "x0","y0","x1","y1": float 0~1 비율}`, `x0<x1`, `y0<y1` (FEAT-038).
- 칸 종류 10종: name, person, date, amount, number, text, flag, owners, grade, choice (FEAT-024).
- 모델은 `models\`에서만 읽는다(`offline.ensure_offline()`), 외부 다운로드 없음.
- 측정 기준: 같은 합성 30건에서 "자동 확정인데 틀린 칸" 0 유지 (기획서 272행).

## Review Focus

1. 칸 상자가 쪽 밖(비율 >1, 음수, 뒤집힘)이거나 `page`가 문서 쪽 수보다 큼 → 그 칸은 B경로로 읽고 사유를 남긴다(죽지 않음). Task 1·4 테스트.
2. 상자 자리가 비어 있음(OCR 결과 없음) → 값 "" + `review`, 사유 "칸 상자 자리에서 글자를 못 찾음". Task 2 테스트.
3. 두 번째 판독 중 예외(모델 오류·메모리) → 그 칸만 `review`, 사유 "두 번째 판독 실패". Task 3 테스트.
4. 사용자 양식 파일에 옛 형식(칸 이름 문자열 목록, box 없음)이 남아 있음 → 그대로 읽히고 모든 칸 B경로. Task 1 테스트.
5. 등록 양식이 하나도 없는 설치(기본 양식 삭제 후 첫 실행) → 모든 문서가 처음 보는 양식(B경로)으로 읽힘, 오류 없음. Task 5 테스트.

---

### Task 1: 양식 칸에 칸 상자(box) 저장·검사

**Files:**
- Modify: `DB/forms.py` (`custom_form`), `DB/storage.py` (`save_custom_type`, `_custom_raw`)
- Test: `tests/test_bundle2a.py`

**Interfaces:**
- Produces: `forms.valid_box(box) -> dict | None` (맞으면 정리된 box, 틀리면 None) · `custom_form(name, fields)`의 칸 설정에 `"box"` 키(유효할 때만) · `storage.save_custom_type(name, labels, kinds=None, boxes=None)` — `boxes: {label: box}`

- [ ] **Step 1: 실패하는 테스트**

```python
from DB.forms import custom_form, valid_box

def test_valid_box_accepts_ratios():
    assert valid_box({"page": 1, "x0": .1, "y0": .2, "x1": .5, "y1": .3}) == {"page": 1, "x0": .1, "y0": .2, "x1": .5, "y1": .3}

@pytest.mark.parametrize("bad", [None, {}, {"page": 0, "x0": 0, "y0": 0, "x1": .5, "y1": .5},
    {"page": 1, "x0": .6, "y0": 0, "x1": .5, "y1": .5}, {"page": 1, "x0": 0, "y0": 0, "x1": 1.2, "y1": .5},
    {"page": 1, "x0": "a", "y0": 0, "x1": .5, "y1": .5}])
def test_valid_box_rejects_bad(bad):
    assert valid_box(bad) is None

def test_custom_form_keeps_box_and_old_format():
    fm = custom_form("수료증", [{"label": "성명", "kind": "name", "box": {"page": 1, "x0": .1, "y0": .1, "x1": .4, "y1": .15}},
                              {"label": "과정명", "box": {"page": 1, "x0": .9, "y0": 0, "x1": .1, "y1": .1}}, "수료일"])
    assert fm["fields"]["성명"]["box"]["page"] == 1
    assert "box" not in fm["fields"]["과정명"]      # 뒤집힌 상자는 버림 → B경로
    assert fm["fields"]["수료일"]["kind"] == "date"
```

- [ ] **Step 2:** `pytest tests/test_bundle2a.py -k box -v` → FAIL (`valid_box` 없음)
- [ ] **Step 3:** `valid_box`를 `DB/forms.py`에 구현(`page` int ≥1, 네 비율 float 0~1, x0<x1, y0<y1). `custom_form`이 dict 칸의 `box`를 `valid_box`로 걸러 넣는다. `save_custom_type`에 `boxes` 인자를 추가해 칸 dict에 `box`를 함께 저장(기존 임시 파일 → 교체 방식 유지).
- [ ] **Step 4:** 같은 명령 → PASS, `pytest tests -q` 전체 통과
- [ ] **Step 5:** `git commit -m "feat: 양식 칸에 칸 상자(쪽·비율 위치) 저장"`

### Task 2: A경로 — 칸 상자 자리를 PaddleOCR로 읽기

**Files:**
- Create: `Fuc/path_a_ocr/box_read.py`
- Test: `tests/test_bundle2a.py`

**Interfaces:**
- Consumes: `valid_box` 결과 box, 기존 `ocr_items(ocr, img)`(path_a_ocr)
- Produces: `box_pixels(box, size: tuple[int,int]) -> tuple[int,int,int,int]` · `read_box(ocr, img: PIL.Image, box, scale: float = 1) -> str` (상자를 잘라 `scale`배 확대 후 OCR, 줄을 위→아래, 왼→오른 순으로 공백 이어 붙임, 없으면 ""). A경로는 Qwen을 쓰지 않는다: 첫 값 `scale=1`, 두 번째 판독 `scale=2.5`.

- [ ] **Step 1: 실패하는 테스트** — `box_pixels({"page":1,"x0":.1,"y0":.2,"x1":.5,"y1":.3}, (1000, 2000)) == (100, 400, 500, 600)`; `make_pdf(cert_lines)`를 `render`로 쪽 이미지로 만든 뒤 "성명: 김하늘" 줄 위치 상자로 `read_box(make_ocr(), img, box)`와 `read_box(..., scale=2.5)` 둘 다에 "김하늘"이 들어 있음(`@pytest.mark.gpu` — 모델 필요 테스트 표시); 빈 여백 상자 → `""`.
- [ ] **Step 2:** `pytest tests/test_bundle2a.py -k box_read -v` → FAIL
- [ ] **Step 3:** `box_pixels`는 반올림 정수. `read_box`는 상자를 8px 여유로 잘라 `ocr_items`에 넣고 줄을 `y`, `x` 순으로 이어 붙인다.
- [ ] **Step 4:** PASS
- [ ] **Step 5:** `git commit -m "feat: A경로 칸 상자 자리 OCR 읽기"`

### Task 3: 판정 한 곳으로 — 두 조건 + DOCX 예외 + B경로는 항상 확인

**Files:**
- Create: `Fuc/hallucination_check/verify.py`
- Test: `tests/test_bundle2a.py`

**Interfaces:**
- Consumes: 기존 `clean`, `norm`(scoring), `occurrences`(hallucination_check), `format_ok`
- Produces: `zoom_second(spec) -> bool` (확대 재판독 대상인지) · `decide(spec, first: str, second: str | None, lines: list, *, path: str, is_docx: bool, second_failed: bool = False) -> dict` → `{"value", "status": "auto"|"review", "reason", "checks": {"second": bool|None, "page": bool}, "candidates": list[str]}`

- [ ] **Step 1: 실패하는 테스트** (값은 `cert_lines` 기준)

```python
NAME = {"label": "성명", "kind": "name"}
def L(lines): return [{"text": t, "x0": 0, "x1": 300, "y0": i*20, "y1": i*20+18, "cy": i*20+9, "parts": []} for i, t in enumerate(lines)]

def test_auto_only_when_both_checks_pass(cert_lines):
    r = decide(NAME, "김하늘", "김하늘", L(cert_lines), path="A", is_docx=False)
    assert r["status"] == "auto" and r["checks"] == {"second": True, "page": True}

def test_second_read_mismatch_is_review(cert_lines):
    r = decide(NAME, "김하늘", "김하놀", L(cert_lines), path="A", is_docx=False)
    assert r["status"] == "review" and "두 번째 판독" in r["reason"] and set(r["candidates"]) == {"김하늘", "김하놀"}

def test_value_not_on_page_is_review(cert_lines):
    assert decide(NAME, "박서준", "박서준", L(cert_lines), path="A", is_docx=False)["checks"]["page"] is False

def test_docx_needs_only_page_check(cert_lines):
    assert decide(NAME, "김하늘", None, L(cert_lines), path="A", is_docx=True)["status"] == "auto"

def test_b_path_is_always_review_but_checked(cert_lines):
    r = decide(NAME, "김하늘", "김하늘", L(cert_lines), path="B", is_docx=False)
    assert r["status"] == "review" and r["checks"] == {"second": True, "page": True}

def test_second_read_failure_is_review(cert_lines):
    r = decide(NAME, "김하늘", None, L(cert_lines), path="A", is_docx=False, second_failed=True)
    assert r["status"] == "review" and r["reason"] == "두 번째 판독 실패 — 확인하세요"

def test_empty_first_value_is_review(cert_lines):
    assert decide(NAME, "", "", L(cert_lines), path="A", is_docx=False)["status"] == "review"

@pytest.mark.parametrize("spec, want", [({"label": "성명", "kind": "name"}, True), ({"label": "수료일", "kind": "date"}, True),
    ({"label": "발급기관", "kind": "text"}, True), ({"label": "과정명", "kind": "text"}, False)])
def test_zoom_second_targets(spec, want):
    assert zoom_second(spec) is want
```

- [ ] **Step 2:** `pytest tests/test_bundle2a.py -k "decide or auto_only or second or page or docx or b_path or zoom_second" -v` → FAIL
- [ ] **Step 3:** 구현. 비교는 `norm(kind, clean(kind, x, spec))` 끼리. 페이지 대조는 `occurrences(kind, value, lines)`에 위치가 하나라도 있으면 True. 사유 문구: "두 번째 판독 값이 다름 — 확인하세요" / "페이지 글자에서 값을 못 찾음 — 확인하세요" / "처음 보는 칸(B경로) — 확인하세요" / "두 번째 판독 실패 — 확인하세요" / "값을 읽지 못함 — 확인하세요". `candidates`는 review일 때 첫 값·두 번째 값(형식이 맞을 때)을 중복 없이.
- [ ] **Step 4:** PASS
- [ ] **Step 5:** `git commit -m "feat: 자동 확정 판정을 두 조건으로 모음(verify.decide)"`

### Task 4: process_document — 칸마다 A/B 경로, 두 번째 판독, `path` 기록

**Files:**
- Modify: `Fuc/read_pipeline/read_pipeline.py` (`process_document`, `read_fields`, `custom_fields`), `Fuc/bridgedocs.py`(다시 내보내는 이름)
- Test: `tests/test_bundle2a.py`

**Interfaces:**
- Consumes: Task 1 `box`, Task 2 `read_box`, Task 3 `decide`·`zoom_second`, 기존 `zoom_raw(model, proc, img, part)`, `zoom_box(lines, name)`, `ask`, `ask_text`, `joint_answers`
- Produces: `process_document(paths, model, proc, ocr, deskew=False, stop=None) -> dict` (`mode`·`want` 인자 삭제). 각 칸: `{"key","label","kind","value","status","reason","candidates","page","line_box","path","checks"}` (`compare` 삭제)

경로 규칙 (2026-12-02 사용자 결정: A경로는 PaddleOCR만):
- A(상자 있음, 쪽 이미지 있음): 첫 값 = `read_box(scale=1)`. 두 번째 = `read_box(scale=2.5)` — 같은 상자를 확대해 PaddleOCR로 한 번 더. Qwen(`ask`·`zoom_raw`)은 부르지 않는다. 등록 양식의 칸이 모두 A이면 그 문서는 Qwen을 한 번도 부르지 않는다.
- 문서 종류 판별: 등록 양식 판별을 Qwen 없이 먼저 한다 — 양식의 칸 이름(label)이 쪽 글자에 절반 이상 있으면 그 양식. 못 정하면 그때만 `type_question`으로 Qwen에게 묻는다.
- A 상자의 `page`가 문서 쪽 수보다 크면 → B로 읽고 `reason` 앞에 "칸 상자 쪽이 문서에 없음" 붙임.
- DOCX: 상자를 쓸 쪽 이미지가 없으므로 모든 칸이 지금처럼 글자로 읽고(`path`는 상자 유무 그대로 표시), 두 번째 판독 없음.
- B(상자 없음, 처음 보는 양식 포함): 첫 값 = 지금 방식(`joint_answers` / `custom_fields`). 두 번째 = `zoom_second(spec)`이고 `zoom_box(lines, 값)`로 자리를 찾으면 확대 재판독, 아니면 OCR 힌트 없이 쪽 전체로 `ask`.

- [ ] **Step 1: 실패하는 테스트** — 모델 없이 돌도록 `monkeypatch`로 `read_box`·`ask`·`zoom_raw`·`joint_answers`를 가짜로 바꾼다.
  - `test_fields_record_path`: 상자 있는 칸 "성명"은 `path=="A"`, 없는 칸 "과정명"은 `path=="B"`, B칸 상태는 `review`.
  - `test_box_page_beyond_document_falls_back_to_b`: `box.page=3`, 1쪽 PDF → 그 칸 `path=="B"`, 사유에 "칸 상자 쪽이 문서에 없음".
  - `test_second_read_exception_marks_only_that_field`: 가짜 `read_box`가 한 칸의 `scale=2.5` 호출에서 `RuntimeError` → 그 칸만 `review`·"두 번째 판독 실패", 다른 A칸은 `auto`.
  - `test_a_path_never_calls_qwen`: 모든 칸에 상자가 있는 양식 + 칸 이름이 쪽 글자에 있는 문서 → 가짜 `ask`·`ask_text`·`zoom_raw`·`joint_answers`가 한 번도 불리지 않음, A칸의 두 번째 판독은 `read_box(..., scale=2.5)`로 불림.
  - `test_process_document_has_no_want_or_mode`: `inspect.signature(process_document).parameters`에 `want`·`mode` 없음.
- [ ] **Step 2:** `pytest tests/test_bundle2a.py -k "path or falls_back or exception or no_want" -v` → FAIL
- [ ] **Step 3:** 구현. `read_fields`는 칸을 A/B로 나눠 읽고 칸마다 `decide`를 부른다. `compute_checks` 호출은 지운다. `test_bundle1.py`의 `mode` 기본값 테스트는 "`mode` 인자 없음"으로 바꾼다(쪽마다 두 번 묻기는 B경로 안에서 유지).
- [ ] **Step 4:** `pytest tests -q` → 전부 PASS
- [ ] **Step 5:** `git commit -m "feat: 칸마다 A/B 경로로 읽고 두 번째 판독, 칸에 경로 기록"`

### Task 5: 기본 양식 6종 삭제 + 쓰지 않게 된 코드 정리

**Files:**
- Delete: `DB/기본 양식.json`
- Modify: `DB/forms.py`(`_builtin`·`builtin_forms`·`label_words`·`all_builtin_specs`·`label_order` 삭제), `Fuc/read_pipeline/read_pipeline.py`(`_FORMS`·`DOC_FIELDS`·`COMPUTED`·`FIELD_LABEL`·`DOC_TYPE_WORDS`·`ANSWER_WORDS`·`detect_doc_type`·`DOC_TYPE_LABEL`·`main_run`·`lang_field` 호출 삭제), `Fuc/hallucination_check/hallucination_check.py`(`VOCAB`·`SPECS`·`cross_pairs`·`arbitrate`·`score_ok`·`decoy_text`·`compute_checks`와 그것만 쓰는 함수 삭제), `Fuc/view/view.py`(`VIEW_HTML`·`render_view` 삭제), `Fuc/bridgedocs.py`, `SERVER/*.py`의 해당 import
- Test: `tests/test_bundle2a.py`, `tests/test_engine_baseline.py`

**Interfaces:**
- Produces: 문서 종류 판별 = 등록 사용자 양식 이름 목록으로 AI에게 묻기(`type_question`)만. 등록 양식이 없으면 바로 처음 보는 양식(B경로).

- [ ] **Step 1: 실패하는 테스트** — `test_no_builtin_forms`: `Path("DB/기본 양식.json").exists() is False` 이고 `import bridgedocs` 성공. `test_no_registered_forms_reads_as_new_type`: `BD_CUSTOM`을 빈 임시 파일로, 가짜 모델로 `process_document` → `doc_type=="custom"`, 모든 칸 `path=="B"`, 오류 키 없음.
- [ ] **Step 2:** FAIL 확인
- [ ] **Step 3:** 삭제. `README.md`·`Fuc/README.md`에서 명령줄 실행(`main_run`, 결과보기.html) 설명을 지운다. 지운 이름을 `grep -rn`으로 찾아 남은 호출이 0개가 될 때까지 정리. 기본 양식에만 의존하던 baseline 테스트는 지우고, 지운 이유를 커밋 메시지에 적는다.
- [ ] **Step 4:** `pytest tests -q` 전부 PASS, `python -c "import sys; sys.path[:0]=['Fuc','SERVER','.']; import bridgedocs, web_api"` 오류 없음
- [ ] **Step 5:** `git commit -m "refactor: 기본 양식 6종과 그 규칙 코드 삭제"`

### Task 6: 30건 측정을 저장소에 두고 다시 재기

**Files:**
- Create: `tests/bench/make_docs.py`(수료증 5·매매계약서 5 × PDF·PNG·DOCX + 정답 JSON, 개인정보 없는 합성), `tests/bench/forms.json`(두 양식을 사용자 양식으로, 합성 문서의 칸 위치로 칸 상자 지정), `tests/bench/run.py`
- 출력: `tests/bench/out/`(git 제외, `.gitignore`에 추가)

**Interfaces:**
- Consumes: `process_document`(Task 4), `BD_CUSTOM=tests/bench/forms.json`
- Produces: `python tests/bench/run.py` → 형식별 표(칸 수, 맞게 읽음, **자동 확정인데 틀림**, 확인 필요 중 "두 번째 판독 때문" / "페이지 대조 때문" 따로, A/B 칸 수, A경로 문서·B경로 문서 1건 평균 초)

- [ ] **Step 1:** 묶음 1에서 쓴 같은 30건 생성기(`make_acc.py`)와 정답을 옮긴다. 정답의 발급기관은 직함 뺀 기관 이름(묶음 1 규칙).
- [ ] **Step 2:** `python tests/bench/run.py` 실행(GPU, 약 10분)
- [ ] **Step 3: 통과 기준 (둘 다)** — ① "자동 확정인데 틀림" 합계 0(기준을 바꾸지 않음) ② A경로 문서 1건 평균 12초 이하. 자동 확정인데 틀린 칸이 있으면 먼저 "첫 값·두 번째 값·페이지 글자가 모두 같은 OCR 오독"인지 확인한다. 하나라도 못 맞추면 원인과 해결 선택지를 보여 주고 멈춘다.
- [ ] **Step 4:** 결과 표를 `2단계 대조.md` 8절(2-A 결과)로 붙인다(파일은 저장소 밖이라 커밋 대상 아님)
- [ ] **Step 5:** `git commit -m "test: 합성 30건 측정 스크립트를 저장소에 추가"`

---

## 다음 계획(2-B, 2-A 끝난 뒤 따로 작성)

서버 API(읽기 시작·진행·취소, 결과 칸 고르기 저장, 확인 저장, 내보내기) + Astryx 화면 5개(홈 파일 놓는 곳 → 읽기 진행 → 칸 고르기 → 확인 → 내보내기) + 양식별 고른 칸 기억(FEAT-025).

2-B에 꼭 넣을 것(2026-12-02 사용자 결정, 220장 측정 뒤):
- **판별된 양식 보여 주기·바꾸기:** 확인 화면 위에 "판별된 양식"(결과의 `doc_name`, `form_match.status`=matched/unknown, `form_match.scores` 상위 3개)을 보여 준다. 직원이 다른 등록 양식을 고르면 그 양식으로 다시 읽는다(서버: 양식 이름을 받아 `process_document`가 판별을 건너뛰고 그 양식으로 읽는 길이 필요 — 엔진에 `form=` 인자 추가). 양식 모름(unknown)이면 "등록 양식과 맞지 않아 B경로로 읽음, 모든 칸 확인 필요"를 표시.
- **양식 등록 화면이 함께 저장할 것:** 빈 서식(또는 견본)의 인쇄 글자 전체 → `words`(양식 판별용), 칸 상자마다 상자 안 인쇄 글자 → `printed`(값에서 뺌). 빈 서식 이미지를 PaddleOCR로 읽은 글자마다 가운데 위치(쪽 비율) → `anchors`(스캔 페이지를 서식 자리에 맞출 때 씀, 2026-12-02). 저장 함수는 `save_custom_type(..., words=, printed=, anchors=)`로 이미 받는다.
- **칸 상자 그리기 안내(2026-12-02):** 상자 그리기 화면에 "글자보다 조금 넉넉하게(위아래·좌우로 글자 높이의 절반쯤 여유) 그리세요. 칸 선에 딱 붙이면 글자가 가장자리에 걸려 확인 필요가 늘어납니다"를 보여 준다. 이름 칸의 '가장자리 걸림'은 2-A에서 고치지 않고, 2-B에서 사람이 그린 상자로 다시 잰다.
- **위치 출처·사유 표시(2026-12-21):** 확인 화면에 칸마다 위치 출처(상자/AI)와 사유 분류(FEAT-022)를 보여 준다. OCR 후보는 확인 필요 칸에서만 고를 후보로 보여 주되 값을 자동으로 바꾸지 않는다(FEAT-039). 사유 분류는 "OCR 오독 의심(Qwen 불일치) / 위치 출처 AI / 형식 검사 / 정렬 실패 / 가장자리·확신도 / 두 번째 판독 다름 / 페이지 글자에서 못 찾음"(결정 62~65).
- **한 번 읽은 양식 등록(SPEC-020):** 양식 모름 문서 확인 후 상자를 미리 그려 제안, 관리자가 PPT 도형처럼 옮기고·크기 바꾸고·추가·삭제 후 저장. 문서 이미지는 저장하지 않는다.
- **개인정보 가리기 화면(FEAT-040):** 내보내기 옵션(주민·외국인 뒷자리 기본 켜짐), 가린 사본 만들기 버튼.
- **파일 넣는 곳:** DOCX는 거절하고 'Word에서 PDF로 저장한 뒤 넣어 주세요' 안내.
- **순서(2026-12-25 결정 68):** 2-B 구현을 먼저 하고, 실제 스캔 측정은 발표 전까지 한다(지금 인쇄할 수 없음). 그 전까지는 화면 촬영 사진과 거친 스캔 흉내로 참고 측정만 한다.
- **실제 스캔 측정(발표 전까지):** 사용자가 인쇄·스캔(복합기, 휴대폰 스캔 앱)한 합성 문서 3종×5장으로 정렬 성공 여부와 읽기 결과를 따로 보여 준다. 같은 측정으로 ① OCR 후보 확률 차이를 확인 필요 사유로 다시 켤지(결정 65) ② 가장자리 0.069가 맞는지(결정 66) ③ 확인 필요 비율을 잰다. 그때까지 정확도를 적는 문서에는 "합성 문서 기준, 실제 스캔 미검증"을 붙인다.

### 2-B 남은 단계에 추가 (2026-12-25 사용자 지시, 모두 만듦: 아래 2-B 결과)

- **D단계 내보내기:**
  - 엑셀 모양 두 가지: "문서당 한 줄"(기본, 칸 이름이 열)과 "칸당 한 줄"(지금 모양). 양식이 다르면 시트를 나눈다. 기능명세서 FEAT-010 수정안을 먼저 승인받는다.
  - 저장은 서버 PC의 윈도 저장 창이 아니라 직원 PC의 브라우저 저장으로 바꾼다(결정 32).
- **E단계 양식 등록:** 같은 칸 이름이 있으면 "후견인 성명"처럼 누구의 값인지 구분되는 이름을 쓰라고 안내한다(결정 75).

## 2-B 결과 (2026-12-26 닫음)

상태: 끝남 / 일부(남은 것을 적음) / 안 함 / 다음 단계로. 확인은 모두 합성 문서 기준이고 실제 스캔은 미검증이다.

| 계획 항목 | 상태 | 커밋 | 계획과 다르게 된 것·남은 것 |
|---|---|---|---|
| 화면 5개(홈, 읽기 진행, 칸 고르기, 확인, 내보내기) | 끝남 | d6a7ff9, d4b0ffd, fc40477 | 문서 만들기는 '준비 중' 안내만 있다. 창 너비 1024에서도 쓸 수 있다 |
| 서버 API(읽기 시작·진행·취소, 결과 칸, 확인 저장, 내보내기) | 끝남 | d6a7ff9, d4b0ffd, ccb1723, a34de7b | 올린 파일만 열고, 서버 PC의 폴더를 여는 API는 뺐다(결정 96) |
| 양식별 고른 칸 기억(FEAT-025) | 끝남 | d4b0ffd, a34de7b | 시험 기간에 고르지 않은 칸은 확인 없이 지나간다(총괄 확인 필요) |
| 판별된 양식 보여 주기·바꾸기(`form=`) | 끝남 | d4b0ffd | 점수 상위 3개는 화면에 넣지 않았다. 양식 이름, 찾은 방법(자동·직원이 고름·양식 모름)과 [양식 바꾸기]만 보인다. "B경로" 대신 "등록된 양식과 맞지 않아 AI가 칸을 찾았어요"로 알린다 |
| 양식 등록이 저장할 것(words, printed, anchors) | 끝남 | f86977c, fd98e93, f093b3e, bd5f543 | 상자가 있는 쪽의 글자만 저장한다(모든 쪽을 넣으면 220장 중 128장만 판별됨, 결정 93) |
| 칸 상자 그리기 안내 | 끝남 | bd5f543 | |
| 사람이 그린 상자로 '가장자리 걸림' 다시 재기 | 안 함 | | 스크립트가 마우스로 그린 상자로만 18건을 읽었다. 사람이 그린 상자는 실제 스캔 측정 때 같이 잰다 |
| 위치 출처·사유 표시, OCR 후보 고르기 | 끝남 | d6a7ff9, d4b0ffd, 0d6dd5f | 사유 종류가 늘었다(결정 76, 82, 83, 86) |
| 한 번 읽은 양식 등록(SPEC-020) | 끝남 | f093b3e, 87fdd67, bd5f543, b9abda3 | 저장할 글자를 모두 보여 주고 확인받는 단계를 더했다(결정 94). 관리자 권한과 변경 기록은 로그인 단계로 |
| 개인정보 가리기 화면(FEAT-040) | 끝남 | f095054, c0ca77e, e0ec88f, 6f684aa | 잘못 읽은 번호도 값 전체를 가린다(결정 90). 못 읽은 번호는 가릴 수 없다 |
| DOCX 거절 안내 | 끝남 | d6a7ff9 | |
| 순서: 2-B 먼저, 실제 스캔 측정은 발표 전까지(결정 68) | 끝남(순서) | | |
| 실제 스캔 측정(3종 × 5장) | 안 함 | | 발표 전까지. OCR 후보 확률 차이(결정 65)와 가장자리 0.069(결정 66)도 그때 정한다 |
| D단계: 엑셀 모양 두 가지(FEAT-010) | 끝남 | 65f4c7c | 화면은 엑셀만 저장한다. CSV·TXT와 이어 붙이기 화면은 다음 단계로 |
| D단계: 직원 브라우저에서 저장(결정 32) | 끝남 | b86ecff, 7069b65 | 파일을 다 받은 뒤 저장 창을 연다(결정 89) |
| E단계: 같은 칸 이름 안내(결정 75) | 끝남 | bd5f543 | 띄어쓰기만 다른 이름도 거절한다(결정 93) |
| F단계: 코드·보안 점검, 클릭 점검, 마지막 측정 | 끝남 | a34de7b, 773b558, 60eeb67, fc40477 | 결과는 `docs/작업 일지.md` |

계획에 없었지만 2-B에서 한 것(총괄 승인 범위):

- 자동 확정을 더 조심스럽게: 결정 76·77·79(47d3459, af1d1a6, e06db81), 78(c201c31), 81(4195a9b), 82~86(b2c4544, 9040b67, b062573, 1445ee1, 0d6dd5f). 모두 확인 필요를 늘리는 쪽이다.
- 다시 읽는 중 저장 막기(결정 80, b8714d4), 화면 글꼴(결정 87, 26124ff), 읽지 않은 쪽 알림(결정 91, eb1ef44).

2-B에 들어 있지 않은 다음 단계: 로그인과 관리자 권한, 결과 암호화·보관 기간·삭제, 읽은 결과 다시 열기, 문서 만들기, 설치본.
