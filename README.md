# BridgeDocs — 개인정보 문서용 오프라인 AI 문서처리 프로그램 (졸업작품)

부동산·학교·병원·주민센터·은행처럼 개인정보가 들어 있는 문서를 많이 다루는 기관을 위한 **Windows 데스크톱 프로그램**이다. PDF·이미지 문서의 값을 문서 글자에서 읽고, AI가 잘못 읽었을 수 있는 칸만 사람이 확인한 뒤 엑셀·CSV·txt로 내보내거나 기존 파일에 누적한다. 기본 문서 작업은 인터넷 없이 사무실 PC 한 대(그래픽카드 메모리 12GB 이상, 예: RTX 3060 12GB)에서 돌고, 문서와 결과는 PC 밖으로 나가지 않는다. 화면은 웹(React)으로 만들어 이 PC 안(127.0.0.1)에서만 열고 Edge 앱 창으로 띄운다.

## 기능 현황 (기능명세서 기준)

| 기능명세 | 내용 | 상태 |
|---|---|---|
| REQ-001 홈 화면 | 위쪽 메뉴(홈·문서 읽기·문서 만들기·문서 관리), 파일 놓는 곳, 작업 고르기 카드, 워드 양식 관리 | ✅ 구현 (문서 만들기는 "준비 중") |
| REQ-003 문서 읽기 | 파일 넣기·대기열·취소, 글자 얻기(PDF 글자·OCR), 양식 판별·정렬, 칸마다 위치 출처(**상자**: 상자 안 글자 / **AI**: Qwen3-VL-4B가 OCR 글자를 근거로 값을 씀), 사용자 양식 저장. DOCX는 PDF로 저장해 넣으라고 안내 | ✅ 구현 (읽기 전 칸 고르기·저장된 결과 다시 열기/삭제는 미구현) |
| REQ-002 환각 검증·사람 확인 | 두 번째 판독 + 페이지 대조 + 확인 필요로만 보내는 검사(정렬·가장자리·확신도·인쇄 글자·형식·OCR 오독 의심(Qwen 불일치)) → 상자 칸만 자동 확정, 나머지 "확인 필요". 확인 화면: 승인·수정·전체 확정 | ✅ 구현 |
| REQ-004 내보내기 | 엑셀·CSV·TXT, 새 파일 / 기존 파일에 이어 붙이기, 여러 문서 한 파일로, 확인 필요 칸 남으면 경고 | ✅ 구현 |
| REQ-006 설치·업종 설정·로컬 처리 | 인터넷 없이 로컬 처리, 모델은 PC 안 `models\`에서만 | ✅ 구현 (첫 실행 업종 선택·테마는 미구현) |
| REQ-009 계정·설정·변경 기록 | 아이디·비밀번호 로그인(8시간), 관리자·직원 권한, 계정 관리, 양식·계정·결과 값의 변경 기록과 보는 화면 | ✅ 구현 (설정 탭, 여러 PC에서 쓰기 위한 HTTPS는 미구현) |
| REQ-007 표 데이터로 문서 만들기 | 표 데이터를 워드 양식 빈칸에 채워 여러 문서 생성, PDF·PNG 저장 | ⏳ 향후 (2026-11-25 엔진·서버에서 걷어냄, 화면은 "준비 중"으로 막음) |
| REQ-008 온라인 문서 진위 확인 | 인터넷 연결·문서별 동의 시에만 필요한 칸 값을 발급기관 조회로 확인하고 즉시 삭제, 로컬 검증 결과와 분리 표시 | ⏳ 향후 |

**정책:** 기본 작업은 PC 밖으로 문서·결과를 보내지 않음(POL-001) · 확인 필요 칸이 남으면 내보내기 전 사람 확인 우선(POL-002) · 고쳐도 처음 읽은 값 보존(POL-003) · 오류는 화면에 그대로 보여 줄 수 있는 한국어 문장(POL-004)

**핵심 지표 (PRD):** 필드 정확도 70% 이상 · 상자 칸 문서 50건 10분 이내 · 자동 확정인데 틀린 칸 0 · GPU 메모리 12GB 이내. 합성 220장 측정(2026-12-26, 2-B 끝): 자동 확정인데 틀린 칸 0, 문서 1건 평균 4.6초, 확인 필요 깨끗 13.5%·스캔 흉내 38.5%. **합성 문서 기준, 실제 스캔 미검증**(실제 스캔 측정은 발표 전까지, 결정 68)

## 실행

- **팀원 PC 처음 한 번:** Git·Python 3.11·Node.js를 깔고 `git clone https://github.com/ON-THELEAF/LastProject.git` → `BridgeDocs 설치.bat`(패키지 설치·화면 빌드·AI 모델 약 9GB 받기, 모델은 git에 안 올라감)
- **그다음부터:** `BridgeDocs 실행.bat`만 누른다. 켤 때마다 GitHub에서 최신 코드를 받고(`git pull`), 바뀐 게 있으면 패키지·화면을 다시 빌드한 뒤 실행한다. 내 수정을 팀원에게 주려면 커밋하고 `git push`.
- 소스로(GPU PC): `BridgeDocs 실행.bat` 또는 `python SERVER\web_app.py` (먼저 `Front` 폴더에서 `npm install` → `npm run build`로 `Front/dist/`를 만든다. 화면을 고치면 다시 `npm run build`)
- 처음 켜면 첫 관리자 계정을 만들고, 그다음부터는 켤 때마다 로그인한다. 계정은 `새 문서 종류.json` 옆의 `사무소.db`에 있다(커밋하지 않음)
- 읽기 양식 등록·삭제, 워드 양식 추가·삭제, 계정 관리, 변경 기록은 관리자만 할 수 있다. 직원은 자기가 읽은 문서와 결과만 열고 고친다
- **프로그램을 두 번 켜지 않는다.** 두 번째를 켜면 먼저 켠 쪽의 로그인이 풀리고 올린 원본이 지워진다(저장한 결과는 남는다)
- 관리자가 비밀번호를 잊었으면 이 PC에서 `python SERVER\reset_admin.py <아이디>`(새 비밀번호는 실행한 뒤에 묻는다. 프로그램이 켜져 있어도 된다)
- 엔진 구조·결과 형식: [`Fuc/README.md`](Fuc/README.md) (명령줄 실행 `bridgedocs.py run`은 2026-12-02에 지웠다)

## 시스템 구조

```
화면 Front/  →  서버 SERVER/(web_app·web_api·service)  →  기능 Fuc/(bridgedocs.py가 입구)  →  저장 DB/ · 모델 models/
```

| 단계 | 하는 일 |
|---|---|
| **1. 문서 입력** | PDF·이미지 받기(DOCX는 PDF로 저장해 넣으라고 안내) → 쪽 이미지로 바꾸기 → 스캔본 기울기 보정 → 문서 종류 판별(처음 보는 종류는 새 종류) |
| **2. 문서 분석** | **PDF 안 글자**(믿을 수 없는 쪽만 OCR) · **OCR**(PaddleOCR 한국어 모델). 양식 판별 → 정렬 → 칸마다 값: 상자 칸은 상자 안 글자, AI 칸은 Qwen3-VL-4B가 쓴 값 |
| **3. 환각검증·사람 확인** | 두 번째 판독(확대 이미지), 페이지 대조, 형식·오독 의심 검사 → 자동 확정(상자 칸만) / 확인 필요. 문서 읽기 탭에서 칸을 누르면 문서 위에 상자(노랑 = 확정, 빨강 = 확인 필요) |
| **4. 내보내기** | 엑셀·CSV·txt 저장(이어 붙이기 가능). 문서마다 결과 JSON은 읽을 때 바로 저장 |

**문서 만들기:** 2026-11-25에 엔진·서버에서 걷어냈고, 화면은 "준비 중" 안내로 막아 둠(`make.tsx`는 다시 붙일 때 씀). 기능명세 REQ-007대로 다시 구현할 예정.

## 폴더

| 폴더/파일 | 내용 |
|---|---|
| `Front/` | 화면(부품은 Astryx. 문서 관리만 아직 옛 모양 `legacy.css`). `src/`: `App.tsx`(위쪽 메뉴·화면 전환), `home.tsx`(홈), `read.tsx`(문서 읽기), `pick.tsx`(칸 고르기), `verify.tsx`(결과 확인), `export.tsx`(내보내기), `login.tsx`(로그인), `admin.tsx`(계정 관리·변경 기록), `store.ts`(읽은 문서 상태), `make.tsx`(문서 만들기 1~3단계, 지금은 쓰지 않음), `documents.tsx`(문서 관리), `ui.tsx`(공통 모양), `api.ts`(엔진 부르기). `dist/`는 `npm run build` 결과(저장소에 안 올림) |
| `SERVER/` | 서버: `web_app.py`(이 PC 안 서버·Edge 앱 창), `web_api.py`(화면 버튼 ↔ DesktopService), `access.py`(기능마다 누가 부를 수 있는지), `reset_admin.py`(관리자 비밀번호 재설정), `service.py`(엔진의 유일한 입구), `worker.py`(읽기 작업 스레드), `offline.py`(인터넷 차단·모델 위치·설정.json), `INTERFACE.md`(약속), `requirements.txt` |
| `Fuc/` | 기능: `bridgedocs.py`(입구·명령줄) 아래 기능별 폴더 — `path_a_ocr`(상자 칸 OCR), `pdf_text`(PDF 안 글자), `docx_read`(docx 글자 — 읽기에서 뺄 예정, 2-3), `path_b_vlm`(AI 칸 질문), `hallucination_check`(환각검증·재판독), `read_pipeline`(문서 읽기 전체 흐름·종류 판별·기울기 보정), `view`(결과 보기 HTML), `export`(판정·내보내기), `make_doc`(문서 종류 표기·표 파일 읽기·워드 양식 빈칸 찾기 도우미), `scoring`(정답 비교) |
| `DB/` | 저장·불러오기: `forms.py`(사용자 양식 만들기·칸 종류 짐작·칸 상자 검사. 기본 양식 6종은 2026-12-02에 지웠다), `storage.py`(새 문서 종류 목록 JSON, 워드 양식 폴더, 결과 JSON 다시 저장), `accounts.py`(계정·로그인), `audit.py`(변경 기록), `result_log.py`(결과 값을 누가 바꿨는지) |
| `models/` | AI 모델(약 9GB, 저장소에 안 올림) |

## 설치할 때 정하는 폴더

프로그램 옆에 `설정.json`을 두면 워드 양식 폴더와 저장 폴더(읽기 결과 JSON·내보내기)를 바꿀 수 있어요. 없으면 양식은 프로그램 옆 `양식\`, 저장은 `문서\BridgeDocs 결과`예요.

```json
{"양식 폴더": "D:/사무소/양식", "저장 폴더": "D:/사무소/결과"}
```

- 필요 사양: 그래픽카드 메모리(VRAM) 12GB 이상.

## 사용한 오픈소스

| 이름 | 용도 | 라이선스 | 상업적 이용 |
|---|---|---|---|
| PaddleOCR 3.7 / PaddleX 3.7 | 글자 읽기(OCR) | Apache-2.0 | 가능 |
| PaddlePaddle-GPU 3.3 | PaddleOCR 실행 | Apache-2.0 | 가능 |
| PyTorch 2.14 / torchvision | Qwen 실행 | BSD-3-Clause | 가능 |
| Transformers 5.20 / Accelerate / huggingface_hub / safetensors | Qwen 불러오기·실행 | Apache-2.0 | 가능 |
| PyMuPDF 1.28 | PDF 쪽 이미지, PDF 글자 꺼내기, 글자 신뢰도 진단, 취소선·워터마크 거르기 | **AGPL-3.0** (또는 유료 상용 라이선스) | 조건부: 판매·배포 시 전체 소스 공개 또는 상용 라이선스 필요 → 교체는 결정 대기 |
| Pillow 12 | 이미지 자르기·확대 | MIT-CMU (HPND) | 가능 |
| NumPy 2.3 | 정렬 계산 | BSD-3-Clause | 가능 |
| PySide6 6.12 | main에서 읽기 작업 스레드와 신호(QThread·Signal)에 사용. 제거 예정 | LGPL-3.0 | 가능(동적 링크, 교체 가능하게 배포) |
| NVIDIA cuDNN·cuBLAS 등 (pip 휠) | GPU 실행 | NVIDIA 소프트웨어 라이선스 | 재배포 조건 확인 필요 |
| React 19 / Vite 8 / Tailwind CSS 4 / TypeScript 5 | 화면 | MIT (TypeScript는 Apache-2.0) | 가능 |
| Astryx(@astryxdesign) 0.7.17 | 화면 부품 | MIT | 가능 |
| Pretendard 1.3.9 | 화면 글꼴(Front/src/fonts). 출처·전문은 THIRD_PARTY/Pretendard-SOURCE.txt·Pretendard-LICENSE | SIL OFL 1.1 | 가능(글꼴 단독 판매 금지) |
| pypdfium2 5.14 | 가린 사본 쪽 이미지(Fuc/redact) | Apache-2.0 / BSD-3 | 가능 |
| kordoc 4.25.22 | OCR 후보 빔 서치 파이썬 이식(Fuc/path_a_ocr/ctc_beam.py)·개인정보 찾기 규칙 참고(Fuc/redact). NOTICE·THIRD_PARTY/kordoc-LICENSE | MIT | 가능(출처 표시) |

**모델 가중치**

| 모델 | 라이선스 | 상업적 이용 |
|---|---|---|
| Qwen3-VL-4B-Instruct | Apache-2.0 | 가능(LICENSE 동봉) |
| PP-OCRv5 검출·한국어 인식 모델 | Apache-2.0 | 가능 |
