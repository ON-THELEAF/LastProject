# Fuc — 읽기·검증 엔진(기능별 폴더, 입구는 bridgedocs.py)

문서(PDF·이미지·docx)에서 칸 값을 읽고, 두 번째 판독과 페이지 글자 대조로 자동 확정/확인 필요를 가른다.
서버(`SERVER/service.py`)가 `import bridgedocs as bd`로 부른다.

- **명령줄 실행은 지웠다(2026-12-02):** `python bridgedocs.py run …`과 `결과보기.html` 화면은 없다. 화면은 서버 + `Front/`.
- **기본 양식 6종(부동산 5종·증명서)도 지웠다(2026-12-02):** 문서 양식은 관리자가 등록한 사용자 양식(`새 문서 종류.json`)뿐이다.

## 흐름 (`process_document()`)
| 단계 | 하는 일 |
|---|---|
| 1. 글자 얻기 | PDF 안 글자(쪽마다 믿을 수 있는지 진단, 아니면 그 쪽만 OCR) · 이미지·스캔은 PaddleOCR · docx는 문서 글자 |
| 2. 양식 판별 | 등록 양식의 칸 이름이 쪽 글자에 절반 이상 있으면 그 양식(AI 없이). 못 정하면 Qwen에게 묻고, 등록 양식이 아니면 처음 보는 양식 |
| 3. 칸 읽기 | **A경로**: 칸 상자가 있는 칸 — 상자 자리를 PaddleOCR로만 읽는다(Qwen 안 씀). **B경로**: 상자가 없는 칸·처음 보는 양식 — Qwen3-VL이 OCR 글자 줄을 근거로 쪽마다 한 번에 읽는다 |
| 4. 판정 (`verify.decide`) | 자동 확정 조건은 두 가지뿐: ① 두 번째 판독이 첫 값과 같음 ② 값이 페이지 글자에 있음. A경로 두 번째 판독 = 같은 상자를 2.5배 확대해 PaddleOCR로 다시. B경로 = 이름·번호·날짜·기관명 칸은 그 줄을 확대해 Qwen으로, 나머지는 OCR 없이 쪽 전체로 다시. docx는 쪽 이미지가 없어 ②만 본다. B경로 칸은 늘 확인 필요 |

## 결과 형식
```json
{"source": ["수료증.pdf"], "route": ["pdf_text"], "doc_type": "custom", "doc_name": "수료증", "new_type": false, "pages": 1,
 "summary": {"auto": 5, "review": 1},
 "fields": [{"key": "성명", "label": "성명", "kind": "name", "value": "김하늘", "status": "auto", "reason": "",
             "candidates": [], "page": 1, "line_box": [x0, y0, x1, y1], "path": "A",
             "checks": {"second": true, "page": true}}]}
```
- `path`: `A`(칸 상자를 PaddleOCR로) / `B`(Qwen). `checks.second`: 두 번째 판독 일치(docx는 `null`), `checks.page`: 페이지 글자 대조.
- `reason`: 확인이 필요한 이유, `candidates`: 고를 후보(읽은 값, 두 번째 판독 값).
- 칸 상자: `{"page": 1부터, "x0", "y0", "x1", "y1": 쪽 크기 대비 0~1 비율}`(`DB/forms.valid_box`). 틀린 상자는 버리고 그 칸은 B경로.

## 측정
- 합성 30건(수료증 5·매매계약서 5 × PDF·PNG·DOCX): `tests/bench/`. 결과는 작업 묶음마다 `2단계 대조.md`에 적는다.
- 예전 측정표(증명서 33건, 부동산 20건 등)는 지운 기본 양식 규칙으로 낸 숫자라 지웠다.

## Windows GPU 환경 (RTX 4070 SUPER 12GB에서 확인)
A경로(PaddleOCR)와 B경로(VLM)를 같은 GPU에서 돌린다. 가상환경은 프로젝트 **밖** `%USERPROFILE%\.venvs\bridgedocs` 에 둔다(파일이 수만 개라 프로젝트 안에 두면 변경 목록이 넘친다).
```bash
py -3.11 -m venv %USERPROFILE%\.venvs\bridgedocs
set P=%USERPROFILE%\.venvs\bridgedocs\Scripts\python
%P% -m pip install paddlepaddle-gpu==3.3.1 -i https://www.paddlepaddle.org.cn/packages/stable/cu126/
%P% -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu126
%P% -m pip install paddleocr==3.7.0 pymupdf==1.28.2 pillow==12.3.0 transformers accelerate
%P% -m pip install nvidia-cudnn-cu12==9.10.2.21   # torch와 cuDNN 버전을 맞춤(pip 경고는 무시)
```
- torch와 paddle이 이름이 같은 CUDA DLL을 따로 갖고 있어서, **torch를 먼저 불러와야** 둘 다 동작한다. `bridgedocs.py`가 Windows에서 자동으로 그렇게 한다.
- 한글 출력이 깨지면 `set PYTHONIOENCODING=utf-8`.
- B경로는 `--dtype bfloat16`으로 돌린다(4070은 bf16 지원).
- 입력이 약 4,400토큰을 넘으면 GPU 메모리(화면이 약 2GB 사용)가 넘쳐 매우 느려진다. `docx` 명령은 긴 문서를 자동으로 줄인다.

## 지금까지 알게 된 것 (2026-10-23, 지운 결과의 요약)
- Qwen3-VL-4B + OCR 줄 같이 주기(`b --ocr`)가 가장 정확했다. 다만 OCR 오독을 그대로 따라 쓰는 경우가 있다.
- 검증 규칙은 양식이 바뀌면 깨졌다(잔금일·서명란·재질문 문구) → 잔금일 규칙, 대리인 줄 제외, 크롭 답이 페이지에서 보일 때만 경고로 고쳤다.
- 값을 글상자로 덧씌운 docx는 글자만 꺼내면 라벨과 값의 연결이 끊긴다 → 이런 docx는 이미지로 바꿔 읽는 편이 낫다.
