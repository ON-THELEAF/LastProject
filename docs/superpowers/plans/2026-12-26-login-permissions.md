# 로그인·권한·변경 기록 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**상태: 총괄 승인(2026-12-26, 결정 99~105).** 9절의 추천대로 정했다. 작업은 reviewer가 하나씩 확인한 뒤 다음으로 넘어간다.

**Goal:** 아이디·비밀번호로 로그인해야 프로그램을 쓸 수 있고, 양식은 관리자만 바꾸며, 직원끼리 읽는 문서가 섞이지 않고, 누가 무엇을 바꿨는지 남는다.

**Architecture:** 모든 요청은 `web_app.Handler`의 문 하나를 지난다(머리글 → 부를 수 있는 기능인지 → 크기 → 로그인 → 역할). 통과하면 "누가 불렀는지"(`Caller`)를 정하고 `web_api.Api`가 그것으로 문서와 소식을 나눈다. 계정·세션·변경 기록은 SQLite 파일 하나에 두고, 결과의 값은 지금처럼 결과 JSON에만 둔다.

**Tech Stack:** Python 3.11 표준 라이브러리(sqlite3, hashlib.scrypt, secrets, contextvars), React 19, Astryx 0.7.17. 새 패키지 없음.

**Spec:** `졸작 구조도_기능명세서.md`의 FEAT-001·021·035·037·038, SPEC-020, REQ-009(git 밖, 메인 폴더). 결정 12, 28, 30, 31, 35, 92, 96. `docs/작업 일지.md`의 "총괄 확인 필요" 3번.

## Global Constraints

- 새 패키지를 넣지 않는다. 엔진(`Fuc/`)은 고치지 않는다.
- 서버는 `127.0.0.1`에만 연다. 시험에는 합성 문서만 쓴다.
- 비밀번호: scrypt, 사용자마다 다른 소금값, 8자 이상. 원래 비밀번호는 DB·로그·변경 기록 어디에도 남기지 않는다.
- 5번 틀리면 5분 잠금. 세션은 로그인한 때부터 8시간.
- 마지막 남은 관리자는 지우거나 직원으로 바꿀 수 없다. 변경 기록은 고치거나 지울 수 없다.
- 화면은 Astryx 부품과 문서에 있는 props만 쓴다. 모양은 지금 화면(문서 관리·읽기 양식)을 따른다.
- 오류 문구는 화면에 그대로 보일 수 있는 한국어다.
- 작업마다 커밋하고, 어느 작업 뒤에 멈춰도 프로그램이 켜지고 읽기부터 내보내기까지 된다.
- 범위 밖: 결과 암호화·보관 기간·다시 열기, 설정 탭, 문서 만들기, 설치본, 127.0.0.1 밖으로 열기, HTTPS 구현.
- "총괄 확인 필요" 5번(시험 기간에 고르지 않은 칸)과 8번(`make.tsx`)은 이 계획에 넣지 않는다.

## Review Focus

명세에는 없지만 사람이 겪을 가능성이 큰 순서다. 괄호는 테스트를 넣을 작업이다.

1. 확인하던 중 8시간이 지남: 고친 값이 그대로 있고, 다시 로그인하면 못 보낸 저장이 이어진다. (작업 7)
2. 같은 직원이 창을 두 개 엶: 한 창이 다른 창의 읽기 결과를 가져가거나 취소하지 않는다. (작업 4)
3. 두 관리자가 동시에 서로를 직원으로 바꿈: 관리자가 한 명은 남는다. (작업 2)
4. 계정 파일이 깨짐: "첫 관리자 만들기"로 넘어가지 않고 멈춰서 알린다. 넘어가면 아무나 관리자가 된다. (작업 2)
5. 화면이 변경 기록을 빼거나 다른 사람 이름으로 바꿔 보냄: 서버가 저장된 기록을 지키고 이름을 직접 적는다. (작업 11)

---

## 1. 지금 코드 조사 (커밋 254f9cf)

### 1-1. 부를 수 있는 API와 필요한 권한

지금은 `Api`의 공개 메서드 31개와 `upload`를 로그인 없이 누구나 부를 수 있다. 앞으로는 아래 표(`ACCESS`)에 있는 이름만 부를 수 있고, 없는 이름은 404다.

| 권한 | API |
|---|---|
| 로그인 전 | `session`(새로 만듦), `login`(새로 만듦), `first_admin`(새로 만듦. 계정이 0개이고 요청이 서버 PC에서 온 때만) |
| 직원·관리자: 읽기 | `status`, `upload`, `preview_groups`, `read_start`, `reread`, `read_events`, `cancel_all`, `cancel_current`, `form_names` |
| 직원·관리자: 확인 | `page_images`, `decide`, `decide_all`, `value_problem`, `parse_value`, `save_doc`, `unpicked`, `save_unpicked` |
| 직원·관리자: 내보내기 | `export_sheets`, `export_file`, `exported`, `masked_copy` |
| 직원·관리자: 보기 | `form_list`, `list_templates`, `logout`·`change_password`(새로 만듦) |
| 관리자: 양식 | `blank_form`, `propose_form`, `form_texts`, `register_form`, `delete_form`, `add_template`, `remove_template` |
| 관리자: 계정·기록(새로 만듦) | `accounts`, `add_account`, `set_role`, `reset_password`, `delete_account`, `audit_list` |
| 닫음 | `undo`(화면이 부르지 않음, 결정 29), `save_upload`(`upload`로만 들어와야 하는데 이름으로도 불림) |

`status`의 `out_dir`(서버 폴더 경로)은 아무도 부르지 않는 `make.tsx`만 쓴다. 응답에서 뺀다. `make.tsx` 파일은 그대로 둔다.

### 1-2. 모두가 함께 쓰는 상태

| 상태 | 지금 문제 | 나눌 방법 |
|---|---|---|
| `Api.events` | 모든 문서의 값이 모두에게 가고, 끝없이 쌓인다 | (계정, 창)마다 따로. 화면이 받았다고 알린 것은 지운다 |
| `Api.jobs`, `cancel_all`, `cancel_current` | 누구나 남의 읽기를 취소한다. 끝난 작업도 남는다 | 작업에 주인을 적고 자기 것만 취소한다. 끝나면 뺀다 |
| `_read_lock` | `threading.Lock`은 먼저 기다린 순서를 보장하지 않아 결정 31(넣은 순서대로)과 어긋날 수 있다 | 줄 하나(`queue`)를 두고 맨 앞 작업만 읽는다 |
| 업로드 폴더 | 경로만 알면 남이 올린 문서를 읽고 그림으로 볼 수 있다 | `uploads\<계정 번호>\` 아래만 자기 것 |
| 결과 JSON 자리 | 폴더만 확인해, 파일 이름을 맞히면 남의 결과를 덮어쓴다 | 읽은 계정을 `results`에 적고 주인만 허락한다 |
| `used_names`, `rereading` | 결과 폴더가 하나라 함께 봐야 맞다 | 그대로 둔다 |
| 고른 칸(`unpicked`) | 한 직원이 뺀 칸이 다른 직원의 기본값이 된다 | 결정 28이 "양식마다"라서 그대로 둔다(9절 6번) |

### 1-3. 화면이 보낸 `json_path`·`files`로 남의 문서에 닿는 길

| API | 지금 되는 일 | 막는 곳 |
|---|---|---|
| `page_images`, `reread`, `masked_copy`, `read_start`, `preview_groups` | 남이 올린 파일의 경로를 보내면 내용이 보인다(경로에 화면이 만든 난수가 들어 있어 맞히기는 어렵다) | `_uploaded`가 자기 폴더만 허락 |
| `blank_form` | 남이 올린 파일을 읽은 뒤 **지운다** | 위와 같음 + 관리자만 |
| `save_doc`, `reread` | 파일 이름만 알면 남의 결과를 덮어쓴다. 이름은 원본 파일 이름이라 맞히기 쉽다 | `_check_result_path`가 주인 확인 |
| `exported` | 남의 문서로 시험 기간을 센다 | 위 둘 |
| `read_events` | 경로를 몰라도 모든 문서의 값과 경로를 받는다. **가장 큰 구멍** | (계정, 창)마다 나눔 |
| `export_sheets`, `export_file`, `decide_all`, `propose_form` | 보낸 내용만 계산하고 파일을 열지 않는다 | 막을 것 없음 |

### 1-4. 조사하다 찾은 것

- `Content-Length: -1`이면 `rfile.read(-1)`이 되어 연결이 끊길 때까지 끝없이 메모리에 읽는다(같은 읽기 코드로 확인함). 숫자가 아니면 오류 응답 없이 연결이 끊긴다. 작업 1에서 고친다.
- `save_doc`은 화면이 보낸 `history`를 그대로 저장한다. 직원이 기록을 지우거나 바꿀 수 있어 FEAT-037과 어긋난다. 작업 11에서 고친다.
- 직원은 양식 모름 문서를 확인할 수 있지만 등록은 관리자만 한다. 관리자가 직원의 문서를 열 방법은 다음 단계(다시 열기)에 생긴다. 9절 3번.

---

## 2. SQLite

**자리:** `custom_path()`와 같은 폴더의 `사무소.db`(양식 파일·`고른 칸.json`과 같은 방식). 시험에서 `BD_CUSTOM`을 바꾸면 함께 옮겨진다. 저장소가 공개라서 `.gitignore`에 `사무소.db*`를 넣는다.

```sql
CREATE TABLE accounts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,          -- 지운 번호를 다시 쓰지 않는다(업로드 폴더와 기록이 섞이지 않게)
  login_id TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('admin','staff')),
  salt BLOB NOT NULL, pw_hash BLOB NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE sessions (
  token_hash TEXT PRIMARY KEY,                   -- 토큰의 sha256. 원래 토큰은 저장하지 않는다
  account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, expires_at INTEGER NOT NULL);
CREATE TABLE login_fails (                       -- 없는 아이디도 똑같이 센다
  login_id TEXT PRIMARY KEY, fails INTEGER NOT NULL, locked_until INTEGER NOT NULL DEFAULT 0, at INTEGER NOT NULL);
CREATE TABLE audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL,
  account_id INTEGER, login_id TEXT NOT NULL, name TEXT NOT NULL,   -- 계정을 지워도 남게 글자로 적는다
  kind TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL,
  before TEXT NOT NULL DEFAULT '', after TEXT NOT NULL DEFAULT '', result_id TEXT);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT, '변경 기록은 고칠 수 없어요'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT, '변경 기록은 지울 수 없어요'); END;
```

- 연결은 부를 때마다 열고 닫는다(`timeout=10`, `PRAGMA foreign_keys=ON`, `PRAGMA recursive_triggers=ON`). 마지막 것이 없으면 `REPLACE`가 삭제 트리거를 건너뛰어 변경 기록을 바꿀 수 있다. DB는 `accounts.connect`로만 연다. 표 4개와 트리거는 작업 2에서 모두 만들었다. 요청마다 스레드가 달라서다.
- `PRAGMA user_version = 1`. 다른 숫자면 켜지 않고 알린다.
- 한계: 트리거는 프로그램 안의 실수와 공격을 막을 뿐이다. 서버 PC에서 파일을 직접 여는 사람은 막지 못한다.

## 3. 로그인

**쿠키로 한다.** `Set-Cookie: bd_session=<토큰>; HttpOnly; SameSite=Strict; Path=/`

| | 쿠키(고름) | 머리글 + 화면 저장소 |
|---|---|---|
| 화면에 나쁜 코드가 섞였을 때 | 코드가 토큰을 읽지 못한다 | 읽어서 가져갈 수 있다 |
| 새로 고침, 새 창 | 로그인이 유지된다 | 새 창마다 다시 로그인하거나 더 약한 곳에 저장해야 한다 |
| 다른 사이트가 몰래 부름 | 쿠키가 자동으로 붙어 따로 막아야 한다 → 지금의 `X-BD`가 막는다 | 자동으로 붙지 않는다 |
| 같은 PC의 다른 포트 | 쿠키는 포트를 가리지 않아 127.0.0.1의 다른 프로그램에도 간다(남는 한계) | 가지 않는다 |

- **`X-BD`는 그대로 둔다.** 로그인이 아니라 "우리 화면이 보낸 요청"이라는 표시다. 다른 사이트는 이 머리글을 붙이지 못하고, `Host` 확인은 주소를 속이는 공격을 막는다. 셋 다 맞아야 통과한다.
- **비밀번호 계산:** `scrypt(n=2**14, r=8, p=5)`. 이 PC에서 217ms, 메모리 약 16MB. 한 번에 하나만 계산해 메모리가 늘지 않게 한다.
- **구별할 수 없게:** 없는 아이디도 가짜 소금값으로 같은 계산을 한다. 문구, 응답 번호, 잠금이 모두 같다.
  - 틀림: "아이디나 비밀번호가 맞지 않아요. 5번 틀리면 5분 동안 로그인할 수 없어요"
  - 잠김: "5번 틀려서 5분 동안 로그인할 수 없어요". 잠긴 동안은 맞는 비밀번호도 거절한다.
- **8시간:** 로그인한 때부터 센다. 화면이 10초마다 상태를 물어서, 쓸 때마다 늘리면 끝나지 않는다.
- **역할을 바꿈:** 요청마다 DB에서 역할을 읽으므로 바로 적용된다. 세션은 그대로다.
- **계정을 지움:** 세션이 함께 지워지고(CASCADE), 읽던 작업을 취소하고, 올린 파일을 지운다.
- **비밀번호를 재설정함:** 그 계정의 세션을 모두 끊고 잠금을 푼다.
- **로그아웃:** 세션을 지우고 그 창의 읽기를 취소한다. 그 계정의 다른 세션이 없으면 올린 파일도 지운다. 문서가 화면에 있으면 먼저 묻는다.
- **프로그램을 켤 때:** 남은 세션을 모두 지운다. 지금은 창을 닫으면 서버도 꺼지므로, 다시 켜면 로그인부터 한다.

**세션이 끝나도 확인하던 값을 지키는 방법:**

1. 서버는 401과 `{"error": "로그인이 필요해요", "login": true}`를 준다.
2. 화면은 `App`을 없애지 않고 `<div hidden>`으로 가린 뒤 로그인 칸을 보인다. 값은 화면 메모리에 남고, 지나가는 사람에게는 보이지 않는다.
3. 401을 받은 요청은 실패로 끝내지 않고 기다린다. 다시 로그인하면 같은 요청을 한 번 더 보낸다. 그래서 저장이 빠지지 않는다.
4. 아이디는 고정한다. [다른 사람으로 로그인]은 화면을 새로 열며, 읽은 문서가 있으면 지금처럼 먼저 묻는다.
5. 읽기 결과는 세션이 아니라 (계정, 창)에 쌓이므로, 다시 로그인하면 이어서 받는다.

## 4. 첫 관리자(D1)

총괄이 지금 명세서 방식으로 정했다(결정 100). 계정이 0개이면 서버 PC(요청 주소 127.0.0.1)에서만 "첫 관리자 만들기"가 나온다.

나중에 활성화 코드 방식을 더한다면 작업 6의 `first_admin`에 코드 칸과 서명 확인이 더해지고, 배포자용 코드 발급 도구가 따로 필요하다. 프로그램에는 확인용 공개 키만 넣는다. 서명 확인은 이미 잠금 파일에 있는 `cryptography==50.0.2`로 할 수 있다. 계정 표와 로그인은 바뀌지 않는다.

## 5. 변경 기록에 남길 것

| 종류 | 언제 | 서버 DB(`audit`) | 결과 JSON |
|---|---|---|---|
| 양식 | 읽기 양식 등록·삭제 | 양식 이름, "칸 N개, 상자 M개: 칸 이름들". 인쇄 글자(`words`)는 적지 않는다 | |
| 양식 | 워드 양식 추가·삭제 | 파일 이름 | |
| 결과 값 | 승인·수정·전체 확정·양식 바꿔 다시 읽기 | 누가, 언제, 무엇(양식 이름 + 칸 이름), `result_id`. **전·후 값은 적지 않는다** | 칸마다 전·후 값, 누가, 언제(지금 `history`에 `by`를 더함) |
| 계정 | 만들기·지우기·역할·비밀번호 재설정·자기 비밀번호 바꾸기 | 아이디와 역할. 비밀번호는 적지 않는다 | |
| 설정 | 설정 탭 단계에서 | | |

- **값을 DB에 넣지 않는 이유:** DB는 평문이고 다음 단계의 암호화는 결과 JSON에만 한다. 또 명세서는 결과가 지워지면 값 기록도 지워지고, 변경 기록은 지울 수 없다고 한다. 값을 JSON에만 두면 둘 다 지켜진다.
- `result_id`는 서버가 만든 난수다. 결과 파일 이름에는 사람 이름이 들어갈 수 있어 DB에 적지 않는다.
- 양식 모름 문서는 AI가 붙인 이름과 칸 이름에 개인정보가 섞일 수 있다. DB에는 "양식 모름"과 "3번째 칸"으로 적는다.
- 저장 한 번에 한 줄이다. [전체 확정] 12칸은 "12칸: 성명, 주소, …" 한 줄이 된다.
- 기록을 못 쓰면 양식 변경도 하지 않는다(같은 트랜잭션 안에서 바꾼다).

## 6. 화면

| 화면 | 부품 | 내용 |
|---|---|---|
| 로그인 | `TextInput`(`type="password"`, `onEnter`), `Button`, `Banner` | 아이디, 비밀번호, [로그인] |
| 첫 관리자 만들기 | 위와 같음 | 아이디, 이름, 비밀번호, 비밀번호 다시 |
| 위쪽 메뉴 | `TopNav`의 `endContent`에 `Text`, `Button` | "이름 (관리자)", [비밀번호 바꾸기], [로그아웃], 서버 상태 |
| 관리(관리자만) | `SegmentedControl` | 문서 관리처럼 "계정 / 변경 기록" 두 칸. 메뉴는 하나만 늘린다 |
| 계정 | `List`, `ListItem`, `Dialog`, `Selector`, `AlertDialog` | 만들기, 역할 바꾸기, 비밀번호 재설정, 지우기(한 번 물음) |
| 변경 기록 | `Table`, `DateInput`, `Selector` | 시각·사용자·종류·한 일·대상·전·후. 날짜·사용자·종류로 거르기, [더 보기] |

직원에게는 [양식 등록], [삭제], [문서 양식 추가], [선택 양식 삭제]를 보이지 않는다. 확인 화면의 "새 양식으로 등록할까요?"는 9절 3번대로 한다. 화면에서 숨기는 것은 편의이고, 막는 것은 서버다.

## 7. 작업 순서

파일이 하는 일:

| 파일 | 하는 일 |
|---|---|
| `DB/accounts.py` (새로) | DB 열기, 계정, 비밀번호, 세션, 잠금 |
| `DB/audit.py` (새로) | 변경 기록 쓰기·보기 |
| `SERVER/access.py` (새로) | `Caller`, `caller`, `ACCESS` 표 |
| `SERVER/reset_admin.py` (새로) | 서버 PC에서 관리자 비밀번호 재설정 |
| `SERVER/web_app.py`, `web_api.py` | 요청의 문, 직원마다 나누기 |
| `Front/src/login.tsx`, `admin.tsx` (새로) | 로그인·첫 관리자·다시 로그인, 계정·변경 기록 |

모든 작업의 공통 확인: `python -X utf8 -m pytest -q -m "not gpu"` 모두 통과. 화면이 바뀐 작업은 `tsc --noEmit -p .`와 `vite build`, 1366x680·1024x680 화면, 콘솔 오류 0까지 본다. 각 작업은 실패하는 테스트를 먼저 돌려 실패를 본 뒤 고치고, 마지막에 커밋한다.

### 작업 1: 요청 크기 제한

**Files:** Modify `SERVER/web_app.py`(`do_POST`), `Front/src/api.ts`(`upload`) · Test `tests/test_request_limits.py`

**Interfaces:** Produces `MAX_UPLOAD = 50 * 2**20`, `MAX_JSON = 20 * 2**20`, `Handler._length(name: str) -> int | None`(잘못되면 직접 응답하고 `None`), `Handler._refuse(body: dict, code: int) -> None`(몸통을 버리고 거절).

- [x] 실패 테스트. 몸통은 보내지 않고 머리글만 보낸다. `raw(site, name, length)`는 응답 번호와 JSON을 돌려주는 이 파일의 도우미다.

```python
@pytest.mark.parametrize("name,length,code", [
    ("upload", MAX_UPLOAD + 1, 413), ("status", MAX_JSON + 1, 413),
    ("status", "-1", 400), ("status", "abc", 400), ("status", None, 411)])
def test_bad_sizes_are_refused_before_reading(site, name, length, code):
    status, body = raw(site, name, length)
    assert status == code and body["error"]
```

- [x] 구현: 크기는 몸통을 읽기 전에 본다. 413 문구는 "파일이 너무 커요(50MB까지 넣을 수 있어요)". `Handler.timeout = 60`으로 보내다 멈춘 연결을 끊는다. 화면도 `file.size`를 먼저 봐서 큰 파일은 보내지 않고 같은 문구를 보인다(몸통을 읽지 않고 끊으면 브라우저는 "연결되지 않았어요"로 보기 때문이다).
- [x] 거절할 때 몸통 버리기. 몸통을 읽지 않고 거절하면 Edge가 응답을 받지 못한다(2026-12-26 재현: 몸통 100KB까지는 20번 모두 401을 받고, 1MB와 20MB는 20번 모두 연결 오류. 64KB씩 읽어 버린 뒤 응답하면 모두 401을 받음). 그래서 `_refuse`는 한도 안의 몸통을 64KB씩 읽어 버리고(메모리에 쌓지 않음) 응답한다. 한도를 넘거나 길이가 잘못된 요청은 읽지 않고 끊는다. 지금의 403·404와 작업 3·6의 401·403·404가 모두 이것을 쓴다.

```python
def test_refused_request_reads_the_body_first(site):      # 없는 기능에 5MB를 보내도 404와 이유를 받는다
def test_exact_limit_passes_and_one_more_byte_does_not(site):
def test_chunked_request_is_411(site):
```

- [x] 끝: 50MB PDF는 올라가고 그보다 크면 한국어 이유가 보인다. 커밋 `fix: 요청 크기를 읽기 전에 확인`.

한도의 근거: 시험 문서 중 가장 큰 PDF가 13.6MB, 휴대폰 사진이 12.7MB다.

### 작업 2: 계정·세션 저장

**Files:** Create `DB/accounts.py`, `tests/test_accounts.py` · Modify `.gitignore`, `tests/test_api_paths.py`(git 제외 목록에 `사무소.db`, `사무소.db-journal`)

**Interfaces:** Produces

```python
class Account(NamedTuple): id: int; login_id: str; name: str; role: str      # 'admin' | 'staff'
def db_path() -> Path
def connect() -> ContextManager[sqlite3.Connection]          # BEGIN IMMEDIATE, 끝나면 commit, 예외면 rollback
def prepare() -> None                                        # 켤 때: 표 만들기(CREATE … IF NOT EXISTS), 깨진 파일·다른 버전이면 ValueError, 세션 모두 지우기
def has_accounts() -> bool
def add_account(login_id, name, role, password, first=False) -> Account   # first=True: 계정이 0개일 때만
def list_accounts() -> list[Account]
def set_role(account_id, role) -> None
def reset_password(account_id, password) -> None
def change_password(account_id, old, new, keep_token) -> None   # keep_token의 세션만 남긴다
def delete_account(account_id) -> None
def login(login_id, password, now=time.time) -> str          # 토큰. 틀림·잠김은 ValueError
def session(token, now=time.time) -> Account | None
def logout(token) -> None
```

- [x] 실패 테스트(각각 하나씩, 값은 가짜):

```python
def test_password_is_not_stored(db):                      # DB 파일 바이트에 비밀번호와 토큰이 없다
def test_short_password_is_refused(db):                   # 7자는 ValueError, 8자는 됨
def test_five_wrong_locks_five_minutes(db):               # 5번 뒤 맞는 비밀번호도 거절, 299초 거절, 301초 됨
def test_unknown_id_looks_the_same(db):                   # 1~6번째 문구가 있는 아이디와 모두 같고, scrypt를 부른 횟수도 같다
def test_session_ends_after_eight_hours(db):              # 28799초 됨, 28801초 None
def test_role_change_is_seen_by_open_session(db):         # session(token).role == "staff"
def test_deleted_account_and_reset_end_sessions(db):
def test_last_admin_stays(db):                            # 지우기·직원으로 바꾸기 모두 ValueError
def test_two_admins_demoting_each_other_leaves_one(db):   # 스레드 2개, Barrier로 동시에
def test_first_admin_only_once(db):                       # first=True 두 개를 동시에 → 하나만 성공
def test_broken_file_stops_instead_of_starting_over(db):  # 파일에 b"깨짐" → prepare()가 ValueError, 파일은 그대로
```

- [x] 구현: 아이디는 앞뒤 공백을 떼고 NFC·소문자로 맞춘다(1~32자, 글자·숫자·`.`·`_`·`-`). 비밀번호는 8~128자. 토큰은 `secrets.token_urlsafe(32)`, 견주기는 `hmac.compare_digest`. 로그인은 모듈의 잠금 하나로 한 번에 하나씩 처리한다(동시에 보내도 정확히 5번). 하루 지난 `login_fails`는 로그인할 때 지운다.
- [x] 끝: 위 테스트 통과. 프로그램은 아직 이 파일을 쓰지 않으므로 동작이 그대로다. 커밋 `feat: 계정·세션 저장(FEAT-035)`.

### 작업 3: 부를 수 있는 기능 표와 부른 사람

**Files:** Create `SERVER/access.py`, `tests/test_access.py` · Modify `SERVER/web_app.py`, `SERVER/web_api.py`(`undo`와 `status`의 `out_dir` 뺌), `tests/conftest.py`

**Interfaces:** Produces

```python
class Caller(NamedTuple): account: Account; window: str
caller: ContextVar[Caller]                      # 기본값 없음: 정하지 않고 쓰면 LookupError(조용히 통과하지 않게)
ACCESS: dict[str, Literal["open", "staff", "admin"]]
LOCAL = Account(0, "local", "이 PC", "admin")     # 작업 6에서 지운다
```

- [ ] 실패 테스트:

```python
def test_every_public_function_has_a_level():
    public = {n for n, f in vars(web_api.Api).items() if not n.startswith("_") and callable(f)}
    assert public - {"save_upload"} | {"upload"} == set(ACCESS)
def test_functions_not_in_the_table_are_404(site):        # undo, save_upload
```

- [ ] 구현: `do_POST`의 순서는 머리글 → `ACCESS` → 크기 → 부른 사람 → 몸통 읽기 → 실행이다. 아직 로그인이 없으므로 부른 사람은 늘 `LOCAL`이다. 창 번호는 `X-BD-Window` 머리글(영문자·숫자 40자까지, 없으면 `""`)이다. `conftest.py`에 `caller`를 시험 계정으로 정하는 autouse 픽스처를 둔다.
- [ ] 끝: 화면 동작이 그대로다. 커밋 `refactor: 부를 수 있는 기능을 표 하나로`.

### 작업 4: 읽기 소식·취소·대기 줄 나누기

**Files:** Modify `SERVER/web_api.py`(`_run`, `read_events`, `cancel_all`, `cancel_current`, `_ocr_alone`), `Front/src/api.ts`, `Front/src/store.ts` · Test `tests/test_split_reading.py`, 고침 `tests/test_review_actions.py`, `test_bundle2a.py`, `test_browser_save.py`, `test_mask_web.py`, `test_form_register.py`

**Interfaces:** Consumes `caller`. Produces `Api.inbox: dict[tuple[int, str], Inbox]`, `Inbox(events: list, base: int, polled: float)`, `Api.queue: list[ReadJob]`, `job.owner: tuple[int, str]`. `read_events(since)`의 응답은 `{"events", "next", "gone": bool}`.

- [ ] 실패 테스트. `as_(계정, 창)`은 `caller`를 바꾸는 이 파일의 도우미다.

```python
def test_events_go_only_to_the_reader(api):               # 갑이 읽으면 을과 갑의 다른 창에는 0개
def test_cancel_touches_only_own_jobs(api):               # 을의 cancel_all·cancel_current(갑의 경로) 뒤에도 갑의 문서가 끝난다
def test_acknowledged_events_are_dropped(api):            # read_events(next) 뒤 inbox의 events == []
def test_unacknowledged_events_come_again(api):           # 같은 since로 두 번 부르면 같은 소식(응답이 끊겨도 잃지 않음)
def test_jobs_run_in_the_order_given(api):                # 작업 5개를 넣은 순서 == 읽은 순서
def test_waiting_message_has_no_names(api):               # "앞에 문서 2건이 있어요"만, 파일 이름 없음
def test_finished_jobs_and_old_boxes_are_removed(api):    # 끝난 작업은 queue에 없고, 24시간 동안 묻지 않은 inbox는 다음 읽기 때 지워진다
```

- [ ] 구현: `Condition` 하나로 `queue[0]`인 작업만 돈다. 예외로 끝나도 반드시 줄에서 뺀다. `_ocr_alone`은 줄이 비어 있을 때만 들어간다. 화면은 열릴 때 창 번호를 한 번 만들어 모든 요청에 붙이고, `skipOld`는 지운다(새 창은 새 소식함이라 옛 소식이 없다). `gone`이면 화면은 "읽기 결과를 이어받지 못했어요. 파일을 다시 넣어 주세요"를 보이고 기다리기를 끝낸다.
- [ ] 끝: 창 두 개로 동시에 읽어도 결과가 섞이지 않는다. 커밋 `feat: 읽기 소식·취소를 직원과 창마다 나눔`.

남는 한계: 다른 직원이 읽는 동안에는 가린 사본 만들기와 양식 등록이 지금처럼 거절된다.

### 작업 5: 올린 파일과 결과의 주인

**Files:** Modify `SERVER/web_api.py`(`save_upload`, `_uploaded`, `_check_result_path`, `_run`) · Test `tests/test_owner.py`, 고침 `tests/test_browser_save.py`, `test_mask_web.py`, `test_api_paths.py`, `test_trial_count.py`, `test_review_actions.py`

**Interfaces:** Produces `Api.results: dict[str, Result]`, `Result(owner: int, id: str)`(키는 `json_path`), `Api.forget_uploads(account_id: int) -> None`.

- [ ] 실패 테스트:

```python
@pytest.mark.parametrize("name", ["page_images", "read_start", "preview_groups", "reread", "masked_copy", "exported", "blank_form"])
def test_other_peoples_uploads_are_refused(site, name):   # "올린 파일만", 그리고 파일이 그대로 있다
@pytest.mark.parametrize("name", ["save_doc", "reread", "masked_copy", "exported"])
def test_other_peoples_results_are_refused(site, name):   # 오류가 나고 JSON 바이트가 그대로다
def test_reader_can_save_after_logging_in_again(site):    # 같은 계정, 다른 세션이면 된다
```

- [ ] 구현: 올린 파일은 `UPLOADS/<계정 번호>/<묶음>/`에 둔다. `doc_done`을 소식함에 넣기 **전에** `results`에 적는다. 다시 읽기는 같은 주인과 `id`를 유지한다. `results`는 메모리에만 둔다: `# shortcut: 끄면 사라진다(지금은 다시 열 수 없다), 다시 열기(FEAT-027)를 만들 때 DB로 옮긴다`.
- [ ] 끝: 커밋 `fix: 다른 직원의 파일과 결과를 열거나 덮어쓰지 못하게`.

### 작업 6: 로그인 켜기(서버와 화면을 한 번에)

**Files:** Modify `SERVER/web_app.py`, `SERVER/web_api.py`, `SERVER/access.py`(`LOCAL` 지움), `Front/src/main.tsx`, `App.tsx`, `api.ts`, `tests/test_browser_save.py`(`site`가 로그인함) · Create `Front/src/login.tsx`, `tests/test_login_web.py`

**Interfaces:** Produces API `session() -> {"user": {"login_id","name","role"} | null, "first": bool}`, `login(login_id, password)`, `first_admin(login_id, name, password)`, `logout()`. 화면 `Gate({ children: (user: User) => ReactNode })`, `type User = { login_id: string; name: string; role: "admin" | "staff" }`.

- [ ] 실패 테스트:

```python
def test_every_function_needs_login(site):                # ACCESS의 "open"이 아닌 모든 이름이 쿠키 없이 401, login=True
def test_staff_cannot_call_admin_functions(site):         # ACCESS의 "admin" 모두 403, 양식 파일 바이트 그대로
def test_cookie_is_httponly_and_strict(site):
def test_cookie_without_screen_header_is_refused(site):   # 쿠키가 맞아도 X-BD가 없으면 403
def test_first_admin_only_from_this_pc_and_once(site):    # 요청 주소가 192.168.0.5면 거절, 계정이 있으면 거절
def test_logout_ends_session_and_removes_uploads(site):   # 같은 계정의 다른 세션이 있으면 올린 파일은 남는다
def test_password_and_token_are_not_logged(site, capsys):
```

- [ ] 구현: `Gate`가 `session`을 물어 첫 관리자 만들기, 로그인, `App` 중 하나를 보인다. `App`은 로그인한 뒤에만 만든다(지금은 켜자마자 `unpicked`·`list_templates`를 부른다). 위쪽 메뉴에 이름·역할·[로그아웃]을 넣는다. `web_app.main`은 창을 열기 전에 `accounts.prepare()`를 부르고, 실패하면 이유를 알리고 끝낸다. 로그인 요청의 크기 한도는 4KB다.
- [ ] 끝: 새 폴더에서 켜면 첫 관리자 만들기 → 읽기 → 확인 → 저장 → 로그아웃까지 된다. 커밋 `feat: 로그인(FEAT-035)`.

### 작업 7: 세션이 끝났을 때 이어서 하기

**Files:** Modify `Front/src/api.ts`, `login.tsx`, `App.tsx`(상태 확인은 기다리지 않음) · Create `Front/tests/relogin.check.ts` · Modify `tests/test_front_box.py`(목록에 `relogin`)

**Interfaces:** Produces `retryAfterLogin(send: () => Promise<Response>, ask: () => Promise<void>): Promise<Response>`.

- [ ] 실패 테스트(`node`): 401 한 번 뒤 200이면 `send` 2번·`ask` 1번이고 200을 돌려준다. 동시에 5개가 401이어도 `ask`는 1번이고 5개 모두 다시 보낸다. 401이 아닌 오류는 다시 보내지 않는다.
- [ ] 화면 확인: 칸을 수정하는 순간 세션을 지운다 → 문서가 가려지고 로그인 칸이 나온다 → 로그인 → 고친 값이 화면과 결과 JSON에 모두 있다. 읽는 중, 파일을 올리는 중, 엑셀을 저장하는 중에도 같은 확인을 한다.
- [ ] 끝: 커밋 `feat: 세션이 끝나도 확인하던 값을 지키고 이어서 저장`.

### 작업 8: 양식 화면의 관리자 권한

**Files:** Modify `Front/src/forms.tsx`, `documents.tsx`, `verify.tsx`, `App.tsx`

- [ ] 서버는 작업 6에서 이미 막는다. 여기서는 직원에게 등록·추가·삭제 단추를 보이지 않고, 등록 화면으로 가는 길을 막는다. 양식 모름 문서는 9절 3번의 답대로 한다(추천: "이 서식을 자주 읽는다면 관리자에게 양식 등록을 부탁하세요" 한 줄).
- [ ] 화면 확인: 직원과 관리자로 각각 문서 관리 두 탭과 확인 화면을 연다. 계정 화면이 아직 없으므로 직원 계정은 `accounts.add_account`로 만든다.
- [ ] 끝: 커밋 `feat: 양식 등록·삭제 단추는 관리자에게만`.

### 작업 9: 계정 관리와 재설정 명령

**Files:** Modify `SERVER/web_api.py`, `Front/src/App.tsx`, `ui.tsx`(`Screen`에 `admin`) · Create `Front/src/admin.tsx`, `SERVER/reset_admin.py`, `tests/test_account_web.py`

**Interfaces:** Produces API `accounts()`, `add_account(login_id, name, role, password)`, `set_role(id, role)`, `reset_password(id, password)`, `delete_account(id)`, `change_password(old, new)`(로그인한 사람 모두, 자기 것만). 명령 `python SERVER/reset_admin.py <아이디>`.

- [ ] 실패 테스트:

```python
def test_answers_never_contain_password_fields(site):     # accounts()의 키 == {"id","login_id","name","role"}
def test_deleting_an_account_stops_its_work(site):        # 읽던 작업 취소, 올린 파일 삭제, 다음 요청 401
def test_own_password_needs_the_old_one(site):            # 틀리면 거절(5번이면 잠금), 바꾸면 이 창의 로그인만 남음
def test_reset_command_changes_only_admins(tmp_path):     # 직원 아이디는 거절, 비밀번호는 인자로 받지 않음(getpass)
```

- [ ] 화면: 자기 계정을 지우거나 직원으로 바꾸면 결과를 알리고 한 번 묻는다. 마지막 관리자는 서버 문구를 그대로 보인다.
- [ ] 끝: 커밋 `feat: 계정 관리 화면과 관리자 비밀번호 재설정 명령`.

### 작업 10: 양식·계정 변경 기록

**Files:** Create `DB/audit.py`, `tests/test_audit.py` · Modify `DB/accounts.py`(표와 트리거), `SERVER/web_api.py`(양식 4개, 계정 5개), `SERVER/reset_admin.py`

**Interfaces:** Produces

```python
def logged(who: Account, kind, action, target, before="", after="", result_id=None) -> ContextManager[None]
    # 기록을 먼저 넣고 안의 일을 한 뒤 commit. 안에서 예외가 나면 기록도 없던 일이 된다
def audit_list(kind="", account="", start="", end="", before_id=0, limit=100) -> list[dict]
```

- [ ] 실패 테스트:

```python
def test_rows_cannot_be_changed_or_deleted(db):           # UPDATE·DELETE 모두 sqlite3.IntegrityError
def test_failed_change_leaves_no_row(db):
def test_unwritable_log_stops_the_change(db):             # 기록을 못 쓰면 양식 파일 바이트가 그대로다
def test_form_rows_have_no_printed_text(site):            # words·printed의 글자가 DB 파일에 없다
def test_rows_stay_after_the_account_is_deleted(db):
```

- [ ] 구현: 계정 함수도 `logged` 안에서 같은 연결을 쓴다(연결을 두 개 열면 서로 기다린다). 재설정 명령은 이름을 "서버 PC 명령"으로 적는다.
- [ ] 끝: 커밋 `feat: 양식·계정 변경 기록(FEAT-037)`.

### 작업 11: 결과 값 기록에 누가

**Files:** Create `DB/result_log.py`, `tests/test_result_log.py` · Modify `SERVER/web_api.py`(`save_doc`, `reread`)

**Interfaces:** Produces `stamp(old: dict | None, new: dict, who: Account) -> tuple[dict, list[Change]]`, `Change(action: str, labels: list[str])`. `old`는 디스크의 결과 JSON이다.

- [ ] 실패 테스트:

```python
def test_new_entries_get_the_real_name(old, who):         # 화면이 보낸 by·at은 버리고 서버가 적는다
def test_removed_or_edited_history_is_restored(old, who):
def test_changed_value_without_entry_gets_one(old, who):  # 값·상태만 바꿔 보내도 전·후 값이 남는다
def test_decide_all_is_one_row(site):                     # 12칸 확정 → audit 1줄, "12칸"
def test_values_and_file_name_are_not_in_the_db(site):    # 전·후 값과 결과 파일 이름이 DB 파일 바이트에 없다
def test_unknown_form_uses_numbers_not_labels(site):      # "양식 모름", "3번째 칸"
def test_saving_without_change_adds_nothing(site):        # 칸 고르기만 한 저장은 0줄
```

- [ ] 구현: 칸은 `key`로 짝짓는다. 옛 기록보다 뒤에 붙은 것만 새 기록으로 본다. `Fuc/export/export.py`의 `decide`는 고치지 않는다. `result_id`는 작업 5의 `Result.id`를 서버가 문서에 적는다. JSON 저장은 `logged` 안에서 한다.
- [ ] 끝: 220장 기준 파일은 바뀌지 않는다(엔진을 건드리지 않음). 커밋 `feat: 결과 값을 누가 바꿨는지 서버가 기록`.

### 작업 12: 변경 기록 화면

**Files:** Modify `SERVER/web_api.py`(`audit_list`), `Front/src/admin.tsx` · Test `tests/test_audit.py`

- [ ] 실패 테스트: 종류·사용자·날짜로 거른 결과가 맞고, 끝 날짜는 그날 23:59까지 들어가며, 100줄 뒤 [더 보기]에 겹치거나 빠지는 줄이 없다(보는 동안 새 줄이 생겨도).
- [ ] 화면: 결과 값 줄의 전·후 칸에는 "값은 결과 파일에만 있어요"를 보인다. 기록이 없으면 `EmptyState`를 보인다.
- [ ] 끝: 커밋 `feat: 변경 기록 화면`.

### 작업 13: 마지막 점검

- [ ] 진짜 서버와 합성 문서로 관리자 1명, 직원 2명이 브라우저 프로필 3개에서 동시에 읽기 → 확인 → 저장. 엑셀 값이 각자 화면과 같은지 본다.
- [ ] GPU 테스트 4개와 `security-review`. 로그인·권한·입력 처리를 모두 건드렸으므로 꼭 한다.
- [ ] `SERVER/INTERFACE.md`, `README.md`, 작업 일지, 기능명세서 진행 상태(백업 먼저). 화면 캡처는 총괄 승인 뒤 `docs\화면 캡처\`에 넣는다.
- [ ] 끝: 총괄이 직접 로그인해 보고 승인한다.

## 8. 지금 테스트와 점검 스크립트가 깨지는 범위

실제로 로그인을 넣어 보고 센 것이 아니라 코드를 읽고 찾은 범위다.

| 무엇 | 왜 | 대책 |
|---|---|---|
| `test_browser_save`, `test_api_paths`, `test_mask_web` | 모두 `site` 픽스처로 HTTP를 부른다 → 401 | `site`의 `send`가 로그인 쿠키를 붙인다. 고칠 곳 하나 |
| `Api`를 바로 부르는 `test_review_actions`, `test_form_register`, `test_trial_count`, `test_bundle2a` | 부른 사람이 없다 → `LookupError` | `conftest.py`의 autouse 픽스처(작업 3) |
| `test_trial_count`의 스레드 테스트 | 새 스레드에는 `caller`가 이어지지 않는다 | 스레드 안에서 정한다 |
| `api.events`, `_read_lock`을 바로 보는 테스트(5개 파일) | 모양이 바뀐다 | 작업 4에서 함께 고친다. 확인하는 내용은 줄이지 않는다 |
| 읽지 않은 `a.json`을 저장하는 테스트 | 주인이 없다 → 거절 | 픽스처가 `results`에 적는다 |
| 화면 점검 스크립트(`서식 받음\시안\*.mjs`, `기록\워드양식화면\*.js`) | 로그인 화면에서 멈춘다 | 가짜 응답에 `session`을 더한다. 진짜 서버를 쓰는 것은 시험 계정으로 로그인한다. 다시 쓸 스크립트만 고친다 |
| 엔진 테스트, 220장 측정 | 서버를 거치지 않는다 | 바뀌지 않는다 |

로그인을 건너뛰는 시험용 스위치는 만들지 않는다. 실수로 켜진 채 나가면 로그인이 없는 것과 같다.

## HTTPS에 필요한 것 (조사만, 구현하지 않음)

1. **인증서.** Python 표준 라이브러리는 HTTPS로 열 수 있지만 인증서를 만들지는 못한다. 잠금 파일에 이미 있는 `cryptography`로 사무소용 인증서를 만들 수 있다. 서버 PC의 이름과 내부망 주소를 함께 넣어야 하고, 주소가 바뀌면 다시 만들어야 한다.
2. **직원 PC마다 한 번 설치.** 사무소 인증서를 "신뢰할 수 있는 루트"에 넣지 않으면 Edge가 경고를 낸다. 관리자 권한이 필요할 수 있다.
3. **서버 고침.** 포트 고정(지금은 켤 때마다 다름), `Host` 확인에 서버 이름 더하기, 쿠키에 `Secure`, 연결 확인을 요청 스레드에서 하기(한 PC가 멈춰도 나머지가 기다리지 않게), 방화벽 규칙.
4. **켜는 방식.** 지금은 서버 PC의 창을 닫으면 서버가 꺼진다. 직원들이 쓰려면 창과 따로 켜 두는 방식이 필요하다.

3·4번이 끝나기 전에는 여러 PC에서 쓸 수 없다. 이번 단계의 "여러 직원"은 한 PC에서 브라우저 프로필을 나눠 확인한다.

## 9. 총괄이 정한 것

아래 추천대로 승인했다(2026-12-26). 차례로 결정 99~105이다.

| # | 질문 | 정한 답과 이유 |
|---|---|---|
| 1 | 이 계획대로 구현을 시작할까? | 시작. 여러 직원이 쓰기 전에 꼭 필요한 것만 담았다 |
| 2 | 첫 관리자(D1)를 어떻게 만들까? | 서버 PC에서 처음 켤 때 만들기. 지금 명세서와 같고, 활성화 코드는 나중에 더해도 다른 부분이 바뀌지 않는다 |
| 3 | 직원이 확인을 끝낸 양식 모름 문서는 어떻게 등록할까? | 이번에는 "관리자에게 부탁하세요" 안내만. 관리자가 직원의 문서를 여는 기능은 다음 단계에 생긴다 |
| 4 | 결과 값의 전·후 값을 서버 DB에도 적을까? | 적지 않음. DB는 평문이라 개인정보가 남고, 지울 수도 없다. 관리자는 누가·언제·어느 칸인지만 본다 |
| 5 | 계정 변경도 변경 기록에 남길까? (명세서에는 양식·설정·결과 값만 있음) | 남김. 누가 관리자가 됐는지 모르면 다른 기록도 믿기 어렵다 |
| 6 | 고른 칸 기억을 직원마다 나눌까? | 나누지 않음. 결정 28이 "양식마다"이고, 직원이 읽을 때마다 바꿀 수 있다 |
| 7 | 직원이 자기 비밀번호를 바꾸는 기능을 넣을까? (명세서에 없는 새 기능) | 넣음. 없으면 관리자가 모든 직원의 비밀번호를 알아 "누가 바꿨는지"가 흔들린다. 작업 9에 더했다 |

### 기능명세서와 어긋나거나 비어 있는 점

1·2·3·5·6번은 명세서를 고쳤다(2026-12-26). 4번은 다시 열기 단계에서 정한다.

1. FEAT-037은 기록 한 줄에 전 값·후 값이 있다고 하지만, 같은 기능에서 결과가 지워지면 값도 지워지고 기록은 지울 수 없다고 한다. 9절 4번으로 푼다.
2. FEAT-035는 잠금 시각을 계정에 둔다. 이 계획은 따로 둔다(`login_fails`). 계정에만 두면 잠기는지로 아이디가 있는지 알 수 있다.
3. SPEC-020은 직원이 확인을 끝내면 관리자에게 제안한다고 하지만, 제안을 전달하는 방법이 없다. 9절 3번.
4. FEAT-027·POL-003은 같은 사무소 직원이면 저장된 결과를 열 수 있다고 한다. 이번에는 읽은 직원만 저장할 수 있게 막고, 다시 열기를 만들 때 바꾼다.
5. FEAT-001의 메뉴에는 "관리"가 없다. 관리자에게만 하나 늘린다.
6. FEAT-035의 "직원 비밀번호 재설정"만 있고 자기 비밀번호 바꾸기가 없다. 9절 7번.
