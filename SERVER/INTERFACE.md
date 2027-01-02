# 화면 ↔ 기능 약속 (INTERFACE)

화면(`web_api.py`)은 `DesktopService`만 부릅니다. `bridgedocs.py`를 직접 부르지 않습니다.
오류는 모두 **화면에 그대로 보여 줄 수 있는 한국어 문구의 `ValueError`** 로 옵니다.
화면이 보내는 파일 경로는 `upload`가 돌려준 경로만 받습니다. 다른 경로나 다른 직원이 올린 파일은 "올린 파일만 쓸 수 있어요"로 거절하고, 결과(`json_path`)도 그 문서를 읽은 직원만 저장·다시 읽기·가린 사본·내보냄 알림에 쓸 수 있습니다. 서버 PC의 폴더나 창을 여는 기능은 없습니다(결정 96).

## 시작

```python
import sys; sys.path[:0] = [".", "SERVER", "Fuc"]   # 프로젝트 맨 위에서
import offline
models = offline.setup_offline(offline.app_base())   # torch·paddle을 불러오기 전에
from service import DesktopService
svc = DesktopService(models)
```

## 로그인·권한 (웹 API, 결정 99~105)

모든 요청은 `POST /api/이름`이에요. 부를 수 있는 기능과 권한은 `access.py`의 `ACCESS` 표 하나로 정해요. 표에 없는 이름은 404예요. **새 기능을 만들면 이 표에도 넣으세요.**

| 권한 | 뜻 |
|---|---|
| `open` | 로그인 전에 불러요: `session`, `login`, `first_admin` |
| `staff` | 로그인한 사람 모두 |
| `admin` | 관리자만: 읽기 양식 등록·삭제, 워드 양식 추가·삭제, 계정 관리, 모든 결과 목록(`all_results`), 보관 기간(`set_keep_days`). 직원이 부르면 403 |

- 머리글: `X-BD: 1`(없으면 403), `X-BD-Window`(창 번호, 읽기 소식과 취소를 나눔), `X-BD-User`(화면에 로그인한 아이디. 쿠키의 사람과 다르면 401). `api.ts`가 붙여요.
- 로그인 세션은 쿠키 `bd_session`이고 8시간이에요. `login(login_id, password, keep)`의 `keep`이 참이면 직원만 7일이고 프로그램을 다시 켜도 남아요. 401은 **아무것도 실행하지 않았다**는 뜻이에요. 화면은 로그인 칸을 띄우고, 같은 사람이 로그인하면 같은 요청을 다시 보내요.
- 요청 크기: 파일 50MB, 로그인·비밀번호 4KB, 나머지 20MB. 넘으면 413이에요.

| 함수 | 하는 일 |
|---|---|
| `session()` | `{"user": {login_id, name, role} 또는 null, "first": 첫 관리자를 만들 차례인지}` |
| `login(login_id, password)` / `logout()` | 5번 틀리면 5분 잠김 / 이 계정이 올린 원본을 지우고 이 창의 읽기를 취소해요 |
| `first_admin(login_id, name, password)` | 계정이 하나도 없을 때, 프로그램이 켜진 PC에서만 |
| `change_password(old, new)` | 내 비밀번호. 이 계정의 다른 로그인은 끊겨요 |
| `accounts()` / `add_account(login_id, name, role, password)` | 계정 목록 / 만들기. `role`은 `admin`·`staff`, 비밀번호는 8자부터 |
| `set_role(id, role)` / `reset_password(id, password)` / `delete_account(id)` | 마지막 관리자는 직원으로 바꾸거나 지울 수 없어요 |
| `audit_list(kind, account, start, end, before_id)` | 변경 기록을 새것부터 100줄. `{"rows", "more", "people", "total"}`(`total`은 조건에 맞는 줄 수). 직원에게는 무엇을 보내든 자기가 바꾼 결과 값 줄만 와요. 고치거나 지우는 기능은 없어요 |
| `audit_values(id)` | 기록 한 줄의 칸별 전·후 값 `{"found", "changes": [{"label", "before", "after", "hidden"}]}`(`hidden`: 가린 자리만 바뀌어 전·후가 같아 보임). 결과 값을 바꾼 본인만 볼 수 있고(관리자도 남의 것은 못 봄), 주민·외국인등록번호 뒷자리는 가려서 와요. 결과 파일이 없으면 `found: false` |

- **누가 바꿨는지는 서버가 적어요.** `save_doc`이 디스크의 결과와 견주어 `history`에 `by`와 `at`을 적고, 화면이 보낸 이름은 쓰지 않아요. 값은 결과 파일에만 있고 `사무소.db`에는 누가·언제·어느 칸인지만 남아요(결정 102).
- 등록되지 않은 양식 이름과 칸 이름에는 개인정보가 섞일 수 있어 DB에는 "양식 모름", "n번째 칸"으로 적어요.
- 내보내기와 다시 읽기 전에는 `store.saved()`를 기다리세요. 저장하지 못한 값이 기록 없이 나가지 않게 해요.

## 1. 문서 읽기

| 함수 | 하는 일 |
|---|---|
| `status()` | `{"models_ok", "missing", "message"}`. 모델이 없으면 읽기는 못 해요. |
| `supported_suffixes()` | `[".pdf", ".png", ".jpg", ".jpeg"]` (2-3부터. `.docx`는 `rejected`의 `reason`: "이 파일은 읽을 수 없어요. Word에서 PDF로 저장한 뒤 넣어 주세요.") |
| `preview_groups(files)` | 읽기 전에 **사용자에게 보여 주고 확인받을 묶음**. `{"groups": [{"name", "files"}], "rejected": [{"file", "reason"}]}`. `X_p1.png, X_p2.png`는 한 문서로 묶입니다. |
| `start_read(files, out_dir, deskew, want=None, group=True)` | 작업(`ReadJob`)을 돌려줍니다. 돌려받은 직후 신호를 연결하세요. `want`: 사용자가 고른 칸 이름들(주면 문서 종류와 상관없이 그 칸만 읽음, 비면 AI가 정함). `group=False`: 사용자가 쪽 묶음을 거절 → 이미지마다 따로 읽음. |
| `default_out_dir()` | 설치할 때 정한 저장 폴더(프로그램 옆 `설정.json`의 `"저장 폴더"`, 없으면 `문서\BridgeDocs 결과`). 읽기 결과의 기본 자리 |
| `save_doc(doc)` | 확인 중인 문서(확정·수정 포함)를 그 문서의 `json_path`에 다시 저장. 다른 문서로 넘어갈 때 부르세요(자동 저장) |
| `busy()` / `wait_all()` | 작업 중인지 / 창 닫을 때 모두 취소하고 기다리기 |

`ReadJob`:
- 신호
  - `progress(str)`: 진행 문구
  - `doc_done(dict)`: 읽은 문서 하나(아래 "읽기 결과")
  - `doc_failed(이름, 사유)`
  - `finished(성공 수, 실패 수)`
  - `queued(int)`: 대기 순번이 바뀔 때(앞 작업이 끝나 한 칸 당겨짐, 0이면 지금 시작). 화면 객체의 메서드에 연결하세요(메인 스레드에서 받음).
- `job.queue_position`: 0이면 바로 시작해요. n이면 **앞 작업 n개가 끝난 뒤 시작**해요(대기열). 읽는 중에 또 넣어도 거절하지 않아요.
- `job.cancel()`: **지금 읽는 문서도 바로 멈춰요**(그 문서 결과는 버림). 이미 끝난 문서의 결과는 남아요. 대기 중인 작업이 있으면 그것까지 취소할지 사용자에게 물어보세요(작업마다 따로 `cancel()`).
- 지원하지 않는 파일이나 없는 파일은 그 파일만 `doc_failed(파일 이름, "지원하지 않는 파일 …")`로 돌아와요. 나머지는 읽어요. 모든 파일이 그렇다면 `start_read`가 `ValueError`를 내요.
- 문서마다 결과를 `out_dir`에 바로 저장해요. 그 경로는 결과의 `json_path`에 있어요(이름은 예전 그대로지만 암호화한 `.bdr` 파일이에요).

### 읽기 결과 (doc_done으로 오는 dict)

```json
{"source": ["clean_s01_ledger_p1.png"], "files": ["…절대 경로…"], "route": ["ocr"], "pages": 1, "unread_pages": [],
 "doc_type": "ledger", "doc_name": "건축물대장", "new_type": false, "json_path": "…/5f0c…e1.bdr",
 "summary": {"auto": 5, "review": 1},
 "fields": [
  {"key": "bldg_address", "label": "대지위치", "kind": "text", "value": "인천광역시 연수구 구월동",
   "status": "auto", "reason": "", "candidates": [], "compare": "", "page": 1, "line_box": [109, 269, 1034, 302]},
  {"key": "lessee_name", "label": "임차인", "kind": "name", "value": "이영희",
   "status": "review", "reason": "두 번 읽은 값이 다름(이영희 / 이영회)", "candidates": ["이영희", "이영회"], "compare": "이영회",
   "page": 1, "line_box": null}]}
```

`unread_pages`: 읽지 않은 뒤쪽 번호들(1부터, 결정 91). 화면 알림용이고 값·상태와는 상관없다. 예전 결과에는 없다.

- `status`: `auto`(자동 확정) · `review`(확인 필요) · `confirmed`(사용자 확인) · `edited`(사용자 수정). 한국어 이름은 `labels()["status"]`에 있어요.
- `compare`: **확인 필요 칸에서 사용자에게 보여 줄 비교 값 하나**예요. 칸마다 두 번 읽은 값이 다르면 다른 쪽 값이 들어가요. 비교할 값이 없으면 `""`예요.
- `line_box`: 쪽 이미지 원래 크기 기준 상자 `[x0, y0, x1, y1]`예요(`page_images(doc)`의 `w`·`h` 기준).
- **문서 종류는 AI가 정해요.**
  - 알려진 6종이면 `doc_type`이 그 키예요.
  - 처음 보는 문서면 `doc_type: "custom"`, `doc_name: "위임장"` 같은 이름이 와요. 칸은 AI가 골라요.
  - `new_type: true`면 모든 칸이 확인 필요예요. 확인이 끝나면 양식으로 등록할 수 있어요(아래 "양식 등록"). 다음에 같은 종류가 오면 그 칸들을 읽어요(`new_type: false`).
  - 칸 종류는 10가지예요: name, person, date, amount, number, text, flag, owners, grade, choice. 빠진 칸은 이름으로 짐작해 같이 저장해요(보증금→금액, 시작일→날짜, 임대인→이름). 등록한 양식의 칸도 모두 같은 검사(기능명세서 FEAT-022)를 받아요.
  - 저장된 종류 목록은 `custom_types()` → `{종류 이름: [칸 이름…]}`. 저장 파일이 깨져 있으면 등록할 때 덮어쓰지 않고 `ValueError`를 내요.
  - 등록한 양식은 지울 수 있어요(`delete_custom_type(name)`). 고치는 기능은 아직 없어요. 같은 이름으로 다시 등록하면 거절해요.
  - 새 문서 종류는 **모든 쪽**을 읽어요. 앞 쪽에서 찾은 칸은 뒤 쪽에서 다시 묻지 않고, 칸마다 찾은 쪽이 `page`에 들어가요.
- 두 번째 판독이 실패하면(오류) 그 칸은 확인 필요(`reason`: "두 번째 판독 실패 — 확인하세요")로 와요.
- 칸마다 `source_of_box`: `"상자"`(등록 양식의 칸 상자 자리에서 읽음 — 자동 확정은 이 칸만) · `"AI"`(Qwen이 OCR 글자를 근거로 값을 씀 — 늘 확인 필요). 화면은 칸 옆에 위치 출처를 보여 주세요(결정 50).
- `candidates`: 확인 필요 칸에서 고를 값들. OCR 후보와 Qwen 값이 맞으면 그 후보가 맨 앞이에요(`reason`: "OCR 오독 의심(Qwen 불일치)"). **값을 자동으로 바꾸지 않아요** — 사용자가 고르면 바뀌어요(FEAT-039).
- 확인 필요 사유(`reason`)에 새로 생긴 것: "OCR 오독 의심(Qwen 불일치)", "위치 출처 AI"(다른 검사를 모두 통과한 AI 칸), "날짜/금액 형식이 맞지 않음", "번호 검증 숫자가 맞지 않음"(사업자등록번호만), "이름 뒤에 다른 글자가 붙음", "주소 숫자가 붙어 있음"(둘 다 결정 76, `value_problem` 경고에도 나옴: 결정 77), "숫자 칸에 다른 글자가 있음"(값은 읽은 글자 그대로, `value_problem` 경고에도 나옴: 결정 82), "금액 하나가 아님"·"날짜 하나가 아님"·"이름의 따옴표 밖에 글자가 있음"·"있음·없음 말고 다른 글자가 있음"(결정 82와 같은 방식: 결정 83·86. 날짜는 읽은 글자에 날짜가 하나뿐이면 정리한 날짜가 후보 맨 뒤에 붙음: 결정 85), "새 양식 시험 기간(처음 5건)", "칸 상자 쪽이 문서에 없음"(값은 빈 값: 결정 78), "영어 문서(아직 측정하지 않음)"(한 쪽이라도 영문자가 한글보다 많은 문서의 모든 칸: 결정 81), "관계를 나타내는 말이 아님"·"주소에 마침표가 있음"(둘 다 `value_problem` 경고에도 나옴: 결정 135), "성씨 목록에 없는 이름"(사람 이름 칸만, `value_problem` 경고에도 나옴: 결정 142), "비슷한 글자로 읽혔을 수 있음"(이름과 기관·단체 명칭 칸만: 결정 145), "페이지를 서식 자리에 맞추지 못함"(그 쪽의 상자 칸 모두. 크기가 90~105% 밖이거나, 기준 글자가 없거나 부족하거나, 맞춘 뒤에도 어긋남: 결정 141), "양식 제목이 조금 달라요"·"양식 제목을 확인할 수 없어요"(그 문서의 모든 칸. 다른 사유가 있으면 " · " 뒤에 이어 붙음: 결정 135·136). 사유 이름은 기능명세서 FEAT-022와 같아요.
- `form_match.title`: `"same"`(제목이 등록 양식과 똑같이 읽힘) · `"different"` · `"unknown"`(등록 양식에서 제목을 정할 수 없음). `same`이 아니면 화면은 "이 양식이 맞나요?"를 묻고, [맞아요]를 고르면 `doc.form_ok = true`로 저장해요(결정 137). 양식 모름 문서와 예전 결과에는 `title`이 없고 묻지 않아요.
- `checks`의 `ocr_gap`(OCR 후보 1·2등 확률 차이)·`edge_over`·`glyph_h`·`ocr_cands`는 기록이에요. 화면에 쓰지 마세요.
- `page_sizes`(쪽마다 `[w, h]`)·`page_anchors`(글자마다 `{"text", "page", "x", "y"}`, 가운데 위치를 쪽 비율로)는 양식 등록 제안에 쓰는 값이에요. 문서 값도 들어 있어요.
- 이미지 파일은 바로 세우고 긴 변을 1754px로 줄여 읽어요. `page_sizes`·`line_box`·`page_images`는 모두 줄인 쪽 기준이에요.
- 메모리가 부족하면 그 문서만 `doc_failed(이름, "메모리 부족 — …")`로 돌아오고 다음 문서를 이어서 읽어요.
- DOCX는 읽지 않아요. 넣으면 그 파일만 `doc_failed(이름, "이 파일은 읽을 수 없어요. Word에서 PDF로 저장한 뒤 넣어 주세요.")`.

### 양식 등록 (FEAT-038·SPEC-020, 결정 93)

두 길 모두 `anchors`(인쇄 글자 위치)를 받아서 `register_form`에 넘겨요. `anchors`는 `[{"text", "page": 1부터, "x", "y"}]`이고 x·y는 글자 가운데의 쪽 비율이에요.

| 함수 | 응답 |
|---|---|
| `blank_form(files)` — 올린 빈 서식(PDF·PNG·JPG) | `{"pages": [{"src", "w", "h"}], "anchors"}` |
| `suggest_boxes(doc?)` — 방금 올린 빈 서식(또는 `doc`) | `{"fields": [{"label", "kind", "box"}]}`. 표 선과 OCR 글자로 찾은 칸 상자(관리자 전용). 틀릴 수 있어 화면에서 사람이 확인해야 저장으로 넘어가요 |
| `propose_form(doc)` — 확인을 끝낸 `new_type: true` 문서 | `{"name", "fields": [{"label", "kind", "box"?}], "anchors"}`. 쪽 이미지는 `page_images(doc)` |
| `form_texts(fields, anchors, name="")` — 저장하기 전에 보기 | `{"texts": [양식 파일에 남을 글자], "printed": {칸 이름: [상자 안 글자]}, "title": 양식 이름으로 찾은 인쇄된 제목}`. 못 찾으면 `title`이 `""`이니 알리고 직접 적게 해 주세요(결정 143). `printed`는 읽은 값에서 뺄 글자예요. `register_form`이 저장하는 것과 똑같아요 |
| `form_list()` | `[{"name", "fields": 칸 수, "boxed": 상자 있는 칸 수, "trial_left": 시험 기간 남은 건수}]` |
| `delete_form(name)` | 양식을 지워요. 고치기는 없어요(지우고 다시 등록) |
| `register_form(name, fields, anchors, remove=[], title="")` | `{종류 이름: [칸 이름]}`. `remove`에 넣은 글자는 양식 파일 어디에도 저장하지 않아요. `title`(문서에 인쇄된 제목)이 비었고 자동으로도 못 찾으면 그 양식의 문서는 모든 칸이 확인 필요예요 |

- `box`는 `{"page": 1부터, "x0", "y0", "x1", "y1"}`(쪽 비율 0~1). 상자가 없는 칸은 AI가 읽고 자동 확정하지 않아요.
- `blank_form`은 올린 파일을 읽자마자 지워요(실패해도). 쪽 이미지는 `suggest_boxes`가 쓰도록 계정마다 마지막 것만 메모리에 두고(디스크에는 없음) 로그아웃하면 지워요. 화면에 보일 이미지는 화면이 들고 있어야 해요. 문서를 읽는 중이면 거절해요.
- `propose_form`의 상자는 그 문서에 적힌 값 크기예요. **다른 문서의 값은 더 길 수 있으니 칸 크기로 넓히게 해 주세요.**
- `propose_form`의 `anchors`에서는 아는 값·값 자리의 글자·숫자 4자리 이상·개인정보 모양·읽지 않은 쪽을 뺐어요. 칸으로 뽑히지 않은 이름·주소는 남을 수 있어요. **저장 전에 `form_texts`의 글자 목록을 보여 주고 문서 값을 빼게 해 주세요**(`remove`). 상자 안에 남은 글자(`printed`)는 특히 값일 수 있어요.
- 상자가 있는 쪽의 글자만 저장해요(유의사항 쪽은 제출 문서에 없을 때가 많아요). 상자가 하나도 없으면 모든 쪽을 써요.
- 거절하는 경우(`ValueError`, 화면에 그대로 보여 줄 한국어): 이름이 빈 칸(몇 번째인지 알려 줌), 같은 칸 이름(띄어쓰기만 다른 것 포함), 잘못된 상자(칸 이름을 알려 줌), 상자가 있는 쪽에 자리를 맞출 글자가 6개보다 적음, 이미 있는 양식 이름, 적은 제목이 서식의 인쇄 글자에 없음, 글자 위치가 없는 예전 결과.
- 등록과 삭제는 관리자만 할 수 있어요(직원이 부르면 403).
- 등록한 양식은 늘 시험 기간으로 시작해요(화면이 끌 수 없음). **처음 5건을 자동 확정하지 않아요**(`custom_forms()[이름]["trial_left"]`가 남은 건수). 저장이 끝나면(`exported`) 모든 칸을 확인한 문서만 한 번 세고, 고친 칸이 있으면 다시 5건부터 세요. 센 기록은 서버가 양식 파일에 두므로(`trial_docs`: 원본 파일 해시와 고친 칸 이름·횟수) 화면이 따로 표시할 것은 없어요(결정 92).

### 저장된 결과 (FEAT-027·028·034, 결정 146·147)

| 함수 | 권한 | 하는 일 |
|---|---|---|
| `my_results()` | 직원 | 내가 읽은 결과 `{"rows": [{id, name, read_at, expires, form, left, soon}], "days"}`. `soon`: 하루 안에 지워짐, `left`: 확인 필요 칸 수 |
| `open_result(id)` | 직원 | 내 결과를 다시 열어요(읽기 결과 dict). 관리자도 남의 것은 못 열어요. 원본이 없으면 `files: []`이고 쪽 그림을 부르지 않아요. 마지막에 연 창만 저장할 수 있어요 |
| `delete_result(id)` | 직원 | 내 결과를 지워요. 관리자는 누구의 것이든 지울 수 있어요. 기록이 남고, 지운 `json_path`가 와요 |
| `all_results()` | 관리자 | 모든 결과 목록(값 없음) `{"rows": [{id, name, read_at, expires, form, owner, mine}], "days", "unreadable", "plain"}` |
| `set_keep_days(days)` | 관리자 | 보관 기간(1~365일). 줄이면 기간이 지난 결과가 바로 지워져요 |

- 암호화는 `DB/vault.py`(Windows DPAPI), 저장은 `storage.save_result` 한 곳이에요. 잠그지 못하면 저장하지 않아요.
- 프로그램을 켤 때 `prepare_results()`가 옛 `.json` 결과를 잠근 파일로 옮겨요. 다시 열어 같은지 확인한 뒤에만 옛 파일을 지워요.

## 2. 확인 화면(판별)

| 함수 | 하는 일 |
|---|---|
| `page_images(doc)` | 쪽 이미지 `[{"src": base64 JPEG, "w", "h"}]` |
| `parse_value(kind, s)` | 직접 입력한 값 검사 → `(정리된 값, 오류 문구)`. 오류가 있어도 화면은 막지 않고 경고한 뒤 `decide(as_written=True)`로 저장할 수 있다(결정 84) |
| `value_problem(field, value)` | 빈 값·형식 오류·이름과 주소 검사(결정 76)·떨어진 글자(결정 82·83)·입력 형식(결정 84)에 걸리면 그 이유, 아니면 `""` |
| `decide(field, value, status, as_written=False)` | 칸 하나 판정한 새 dict(원본 그대로). `value_problem`이 있는 값은 `as_written=True`("문서에 이렇게 적혀 있음")일 때만 되고 아니면 `ValueError`. 판정할 때마다 칸의 `history`에 `{at, action, before, after}`를 쌓아요(결정 72·77) |
| `decide_all(doc)` | **[전체 확정]**: 확인 필요 칸을 보이는 값 그대로 확정한 새 문서. `value_problem`이 있는 칸은 확인 필요로 남겨요(결정 72·77). `form_match.title`이 `same`이 아닌데 `form_ok`가 없으면 `ValueError`(결정 137) |
| `reread(doc, form)` | 고른 양식으로 다시 읽기(`""`=양식 없음). 같은 결과 파일에 덮어쓰고 `done` 소식으로 와요. 정렬된 상자 칸만 자동 확정, 인쇄 글자 위치가 없는 양식은 모두 확인 필요(결정 42·74) |
| `form_names()` | 등록된 양식 이름 |
| `unpicked()` / `save_unpicked(off)` | 양식마다 지난번에 뺀 칸 이름. 등록 양식만 기억해요 |
| `preview_groups(files)` / `read_start(files, separate)` | 한 문서로 묶일 파일들 / `separate`의 파일은 묶지 않고 따로 읽기 |
| `cancel_current(path)` / `cancel_all()` | 첫 파일이 `path`인 문서만 취소(`skipped` 소식, 대기는 계속) / 이 창이 맡긴 읽기만 모두 취소 |
| `export_sheets(docs, shape, mask)` | 엑셀에 저장될 시트들 `[{name, rows}]`(머리줄 포함, 가릴 값은 가림). 내보내기 화면의 표(결정 73·88). `shape`: `"doc"` 문서당 한 줄(기본) · `"field"` 칸당 한 줄 |
| `undo(field)` / `review_left(docs)` | 되돌리기 / 남은 확인 칸 수 |

화면 규칙(2026-10-28 사용자 결정):
- 확인 필요 칸에는 **비교 값 하나(`compare`)** 만 보여 주세요.
- **문서 하나가 한 화면**이에요. 확인 버튼을 누르면 다음 확인 필요 칸으로, 그 문서에 없으면 다음 문서로 자동으로 넘어가요. 다 끝나면 위쪽에 완료 안내를 보이고 그 자리에 머물러요.
- 원본 값은 고치지 않고 **비교 값 칸만 고쳐요**(2026-11-10 피그마). [비교 값 적용] → 비교 값이 원본과 같으면 `confirmed`(사용자 확인), 다르면 `edited`(사용자 수정, 처음 읽은 값은 `read_value`에 남음). [되돌리기] → `undo`.
- 화면에는 취소·저장 폴더·읽을 칸 고르기·문서 종류 관리·TXT 구분 기호 버튼이 없어요(2026-11-10 사용자 결정). 서비스의 `want`·`sep` 등은 그대로 있어요.
- [이 칸 확정]은 칸을 골랐을 때만 보여요(원본 값 그대로 `confirmed`). TXT는 세로줄 `|`로 구분해 내보내요(피그마).
- 새 문서(`new_type`)의 양식 등록은 `propose_form` → `register_form`으로 해요. 화면은 `Front/src/register.tsx`(등록), `boxes.tsx`(상자 그리기), `box.ts`(좌표 계산), `forms.tsx`(목록·삭제)예요(결정 94).
- "한 번에 확정"은 현재 문서의 확인 필요 칸에만 적용해요.
- 쪽 이미지를 못 불러온 문서는 목록에 ✕ 표시를 하고 확인 순서에서 건너뛰어요(오른쪽 표는 그대로 써요). 문서 목록은 숨길 수 있어요.
- "한 번에 확정" 버튼을 두세요(`decide_all`).
- 작업 스레드 신호로만 화면을 갱신하세요(창이 멈추지 않게).

## 3. 내보내기

화면의 저장(웹 API, 결정 89):
1. `export_file(docs, shape, force, seen, mask)` → 엑셀 파일 내용(JSON이 아니라 bytes, `Cache-Control: no-store`). `seen`은 화면에 보이는 `export_sheets` 답이에요. 지금 만든 표와 다르거나, 다시 읽는 중인 문서가 있거나, 확인 필요가 남았는데 `force`가 아니면 `{"error"}`가 와요. 서버 디스크에는 아무것도 남지 않아요.
2. 내용을 **다 받은 뒤에** 브라우저 저장 창을 열어요. Edge는 이미 있던 파일을 고르는 순간 그 파일을 비우기 때문이에요.
3. 쓰기가 끝나면 `exported(docs)`를 한 번 불러요(시험 기간 세기). 취소하거나 실패하면 부르지 않아요.

아래는 서비스 함수예요. CSV·TXT와 이어 붙이기는 아직 화면에 없어요.

`export(docs, kinds, path_stem, append=False, sep="\t", force=False, only=None, mask=None, shape="doc")`:
- `shape`: `"doc"`는 문서 하나가 한 줄(열: 파일, 문서 종류, 칸 이름들, 확인 필요 칸), `"field"`는 칸 하나가 한 줄(열: 파일, 문서 종류, 항목, 값, 상태, 확인 사유, 쪽). 현재 값만 넣고 처음 읽은 값은 결과 파일에만 남아요. 엑셀은 양식마다 시트를 나누고, CSV·TXT는 한 표에 모아요(결정 88).
- `kinds`: `"xlsx"`, `"csv"`, `"txt"` 중 하나 이상. `sep`: TXT 구분 기호(탭·쉼표 `,`·세미콜론 `;`·세로줄 `|`, 사용자가 고름).
- `only`: 이 칸 이름들만 내보내요. 문서 두 건 이상을 한 파일로 묶을 때 사용자가 고른 칸이에요(목록은 `field_labels(docs)`).
- 파일은 임시 파일에 먼저 쓰고 성공하면 원래 파일과 바꿔요(이어 붙이다 실패해도 원래 파일은 그대로).
- **저장할 때마다 사용자에게 물어보세요.** 새 파일로 할지, 기존 파일에 이어 붙일지(`append=True`, 파일 고르기 창)요. 이어 붙이기는 같은 문서 종류이고 열(모양과 칸)이 같으며 이 프로그램이 내보낸 파일일 때만 돼요. 직원이 시트를 더한 엑셀은 거절해요. 아니면 `ValueError`를 내요.
- 이어 붙이기에서 여러 형식을 고르면, 형식마다 같은 이름의 기존 파일이 모두 있어야 해요(없으면 "이어 붙일 파일이 없어요"). 내보낸 파일 내용은 `read_rows(path)`로 읽어요.
- **JSON은 내보내지 않아요.** 결과 파일은 암호화돼 있어 프로그램에서만 열려요. `"json"`을 넘기면 그 폴더를 적은 `ValueError`가 와요.
- `mask`: 개인정보 가리기 `{"rrn": 주민·외국인등록번호 뒷자리(칸 값이 정확한 6자리-7자리가 아니면 값 전체), "phone": 전화 가운데, "account": 계좌(끝 4자리만 남김)}`. 안 넘기면 `{"rrn": True, "phone": False, "account": False}`. 두 모양에 똑같이 써요. 확인 화면 값과 결과 파일은 그대로예요(FEAT-040). 웹 API에서는 모르는 이름이나 참·거짓이 아닌 값을 거절하고, 빠진 것은 기본값으로 채워요.
- 가린 사본(웹 API, 결정 95): `masked_copy(doc, mask)` → `{"name": 저장할 이름, "pdf": base64, "count": 칠한 곳 수, "pages": 그 PDF를 그린 쪽 그림}`. 받은 `pdf`를 그대로 저장하세요(미리 본 것과 같게). 서버 디스크에는 남지 않아요. 올린 파일이 아니거나, 원본이 지워졌거나, 문서를 읽는 중이거나, `mask`가 모두 꺼져 있으면 `{"error"}`가 와요. 화면은 `Front/src/mask.tsx`예요.
- 엔진 함수는 `Fuc.redact.redact.masked_copy([원본 경로…], mask, ocr)` → `(PDF 내용, 칠한 곳 수)`. 글자 층·메타데이터 없는 그림 PDF이고 원본은 바꾸지 않아요. 주민·외국인등록번호 라벨의 오른쪽이나 아래 열에 있는 값은 잘못 읽었어도 칠해요(결정 90). 글자 인식이 번호나 라벨을 못 읽은 자리는 칠하지 못해요. 그래서 **칠한 곳이 있어도 늘 "사본을 직접 확인하세요"를 보여 주세요.** 칠한 곳이 0이면 "가릴 곳을 찾지 못했어요"도 보여 주세요.
- 확인 필요 칸이 남아 있으면 `ValueError("남은 확인 N칸 …")`를 내요. 화면은 먼저 "남은 확인 N칸이 있어요. 그래도 내보낼까요?"라고 묻고, 사용자가 승인하면 `force=True`로 불러요.

## 4. 문서 관리 (워드 양식, 모델 필요 없음)

### 문서 만들기 (웹 API, 결정 149·150)

| 함수 | 하는 일 |
|---|---|
| `make_preview(path, template, sheet=0, header=None, off=None)` | 첫 문서 미리보기. `header`(첫 줄이 제목인지)와 `off`(뺄 열 번호)는 비우면 서버가 정해요. `{"header", "columns": [{"index","name","on"}], "count", "map": [{"slot","column","index","value","same"}], "notes": [{"kind","count","ask","text"}], "problem", "sheets", "sheet", "paragraphs", "word", "stamp"}` |
| `make_start(path, template, kind, stamp, sheet, header, off, force)` | 만들기 시작 → 작업 번호. `kind`는 `docx`·`pdf`·`png`. `stamp`는 미리보기에서 받은 값(그사이 양식이 바뀌면 거절). `ask` 알림이 있으면 `force=True`일 때만 만들어요 |
| `make_status(id)` | `{"state": working·done·failed, "waiting", "made", "total", "failed": [{"n","reason"}], "error", "name"}` |
| `make_file(id)` | 만든 파일(여러 개면 ZIP) |
| `make_drop(id)` | 취소하거나 지우기. 저장이 끝나면 꼭 부르세요 |

- `same`: `true` 이름 같음, `false` 다름(노란 줄과 글자로 알려요), `null` 견줄 이름 없음.
- 만든 파일은 서버 메모리에만 있고 만든 사람만 받아요. 저장하지 않으면 1시간 뒤, 로그아웃할 때, 새로 만들 때 지워요.
- 변경 기록에는 누가·언제·몇 장만 적고, 관리자만 봐요.
- Word 변환은 한 번에 한 건씩이에요. 한 건이 60초 넘게 멈추면 우리가 켠 Word만 끝내고 다음으로 가요.

### 문서 검증 (웹 API, 결정 155~158)

인터넷이 되고 관리자가 켰을 때만 돼요. 아니면 `{"error"}`가 와요.

| 함수 | 하는 일 |
|---|---|
| `check_status()` | `{"on", "online"}`. 꺼져 있으면 인터넷은 보지 않아요 |
| `check_doc(path)` | `{"key", "nts": [보낼 값과 앞의 결과], "sites": [공식 사이트 안내·번호·고른 것], "rows": [견줄 줄], "local": [밖으로 보내지 않는 검사]}` |
| `check_ask(path, id, values)` | 국세청 조회. `values`는 화면이 보여 준 값 그대로. 지금 값과 다르면 보내지 않아요. 답은 `check_doc`에서 `local`만 뺀 것 |
| `check_open(path, site)` | 공식 조회 화면을 기본 브라우저로 열기 |
| `check_mark(path, site, marks)` | 줄마다 `같음`·`다름` 저장. 답은 `check_ask`와 같아요 |
| `check_settings()` / `set_check(on)` / `set_check_key(key)` | 관리자만. 인증키는 있는지만 알려 주고, 빈 글자를 넣으면 지워요 |

### 워드 양식 관리

| 함수 | 하는 일 |
|---|---|
| `list_templates()` | 사용자가 넣은 워드 양식 목록. 하나도 없으면 `[]` |
| `add_template(path)` / `remove_template(id)` | 워드 양식 추가(양식 폴더로 복사) / 사용자 양식 지우기 |
| `template_slots(template)` | 양식 안 빈칸(`{{…}}`) 이름들, 문서에 나오는 순서대로 |

- 양식 추가·삭제는 **문서 관리** 화면에서 해요. 삭제는 확인 창을 띄워요.
- 만들다 실패하면 `ValueError`를 내요.
