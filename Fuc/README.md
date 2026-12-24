# Fuc — 읽기·검증 엔진(기능별 폴더, 입구는 bridgedocs.py)

문서(PDF·이미지)에서 칸 값을 문서 글자로 만들고, 두 번째 판독·번호 검사·확인 필요 검사로 자동 확정/확인 필요를 가른다.

> 2026-12-21 결정 50~56으로 엔진 구조가 바뀐다(A/B 경로 → 위치 출처 상자/AI, DOCX 읽기 삭제, 번호 검사). 아래 흐름은 새 구조 기준이고, 코드는 2-3에서 바뀐다. 결과 형식의 이름은 2-2 설계에서 확정한다.
서버(`SERVER/service.py`)가 `import bridgedocs as bd`로 부른다.

- **명령줄 실행은 지웠다(2026-12-02):** `python bridgedocs.py run …`과 `결과보기.html` 화면은 없다. 화면은 서버 + `Front/`.
- **기본 양식 6종(부동산 5종·증명서)도 지웠다(2026-12-02):** 문서 양식은 관리자가 등록한 사용자 양식(`새 문서 종류.json`)뿐이다.

## 흐름 (`process_document()`)
| 단계 | 하는 일 |
|---|---|
| 1. 글자 얻기 | PDF 안 글자(쪽마다 믿을 수 있는지 진단, 아니면 그 쪽만 OCR) · 이미지·스캔은 PaddleOCR. 글자(줄)마다 번호·위치·확신도 |
| 2. 양식 판별·정렬 | 서식 고유 글자 점수로 판별(1등이 낮거나 2등과 가까우면 양식 모름 → 자동 확정 없음). 이어서 anchors로 스캔 페이지를 서식 자리에 맞춘다 |
| 3. 칸 값 만들기 | 상자 칸(위치 출처: 상자) = 상자 안 글자(인쇄 글자 뺌). AI 칸(위치 출처: AI) = Qwen이 글자 번호로 답하고 그 글자를 이어 붙임 |
| 4. 판정 (`verify.decide`) | 자동 확정 = 위치 출처 상자 + 두 번째 판독 일치 + 번호 검사 + 확인 필요 검사(정렬·가장자리·확신도·인쇄 글자·형식·OCR 오독 의심) 통과. 두 번째 판독: 이름·사람·번호·날짜·기관·주소 칸은 확대 이미지를 Qwen, 상자 칸의 나머지는 확대 이미지를 PaddleOCR. AI 칸은 항상 확인 필요 |

## 결과 형식
```json
{"source": ["수료증.pdf"], "route": ["pdf_text"], "doc_type": "custom", "doc_name": "수료증", "new_type": false, "pages": 1,
 "summary": {"auto": 5, "review": 1},
 "fields": [{"key": "성명", "label": "성명", "kind": "name", "value": "김하늘", "status": "auto", "reason": "",
             "candidates": [], "page": 1, "line_box": [x0, y0, x1, y1], "path": "A",
             "checks": {"second": true, "page": true}}]}
```
- (지금 코드) `path`: `A`(상자 칸) / `B`(AI 칸), `checks.second`: 두 번째 판독 일치, `checks.page`: 페이지 글자 대조. 새 구조에서는 `source_of_box`(상자/AI), `glyph_ids`, 번호 검사·형식·OCR 후보 결과로 바뀐다(2-2 설계).
- `reason`: 확인이 필요한 이유, `candidates`: 고를 후보(읽은 값, 두 번째 판독 값).
- 칸 상자: `{"page": 1부터, "x0", "y0", "x1", "y1": 쪽 크기 대비 0~1 비율}`(`DB/forms.valid_box`). 틀린 상자는 버리고 그 칸은 AI 칸.

## 측정
- 합성 220장(11개 양식 × 20장, 깨끗한 판·스캔 흉내 판): `서식 받음\`(git 밖) + `run_gen.py`. 결과는 작업 묶음마다 `2단계 대조.md`에 적는다. DOCX는 측정에서 뺀다.
- 예전 측정표(증명서 33건, 부동산 20건 등)는 지운 기본 양식 규칙으로 낸 숫자라 지웠다.

## Windows GPU 환경 (RTX 4070 SUPER 12GB에서 확인)
PaddleOCR와 Qwen을 같은 GPU에서 돌린다. 가상환경은 프로젝트 **밖** `%USERPROFILE%\.venvs\bridgedocs` 에 둔다(파일이 수만 개라 프로젝트 안에 두면 변경 목록이 넘친다).
```bash
py -3.11 -m venv %USERPROFILE%\.venvs\bridgedocs
set P=%USERPROFILE%\.venvs\bridgedocs\Scripts\python
%P% -m pip install paddlepaddle-gpu==3.3.1 -i https://www.paddlepaddle.org.cn/packages/stable/cu126/
%P% -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu126
%P% -m pip install paddleocr==3.7.0 pymupdf==1.28.2 pillow==12.3.0 transformers accelerate
%P% -m pip install nvidia-cudnn-cu12==9.10.2.21   # torch와 cuDNN 버전을 맞춤(pip 경고는 무시). paddle을 다시 설치하면 9.5로 내려가므로 이 줄을 다시 실행
```
- torch와 paddle이 이름이 같은 CUDA DLL을 따로 갖고 있어서, **torch를 먼저 불러와야** 둘 다 동작한다. `bridgedocs.py`가 Windows에서 자동으로 그렇게 한다.
- 한글 출력이 깨지면 `set PYTHONIOENCODING=utf-8`.
- Qwen은 bfloat16으로 돌린다(4070은 bf16 지원).
- 입력이 약 4,400토큰을 넘으면 GPU 메모리(화면이 약 2GB 사용)가 넘쳐 매우 느려진다.

## 지금까지 알게 된 것 (2026-10-23, 지운 결과의 요약)
- Qwen3-VL-4B + OCR 줄 같이 주기(`b --ocr`)가 가장 정확했다. 다만 OCR 오독을 그대로 따라 쓰는 경우가 있다.
- 검증 규칙은 양식이 바뀌면 깨졌다(잔금일·서명란·재질문 문구) → 잔금일 규칙, 대리인 줄 제외, 크롭 답이 페이지에서 보일 때만 경고로 고쳤다.
- 값을 글상자로 덧씌운 docx는 글자만 꺼내면 라벨과 값의 연결이 끊긴다 → 이런 docx는 이미지로 바꿔 읽는 편이 낫다.
