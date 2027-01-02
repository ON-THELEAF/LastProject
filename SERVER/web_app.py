"""BridgeDocs 웹 화면: Front/dist/를 이 PC 안(127.0.0.1)에서만 열고 Edge 앱 창으로 띄운다. 창을 닫으면 끝난다.

화면의 버튼은 /api/<이름>(web_api.Api의 메서드 중 access.ACCESS에 있는 것)을 부른다. 다른 사이트가 이 서버를 부르지 못하게
Host가 127.0.0.1인지와 화면만 붙이는 X-BD 머리글을 확인한다(머리글이 붙은 다른 출처 요청은 브라우저가 막음).
누가 불렀는지는 로그인하면 주는 쿠키로 요청마다 확인한다(DB/accounts.py).
X-BD-User는 그 화면에 로그인한 아이디다. 같은 브라우저의 다른 창에서 다른 사람이 로그인해 쿠키가 바뀌었으면 로그인하지 않은 것으로 본다.
"""
import functools
import http.server
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]   # 프로젝트 맨 위
DIST = ROOT / "Front" / "dist"
sys.path[:0] = [str(ROOT), str(ROOT / "SERVER"), str(ROOT / "Fuc")]   # DB·Fuc 폴더, 서버 파일, 엔진(import bridgedocs)
from access import ACCESS, Caller, caller  # noqa: E402
from DB import accounts  # noqa: E402

MAX_UPLOAD = 50 * 2**20      # 시험 문서 중 가장 큰 PDF 13.6MB, 휴대폰 사진 12.7MB
MAX_JSON = 20 * 2**20      # 화면(api.ts)도 같은 값. 가장 큰 export_file은 쪽 글자 위치를 빼고 보낸다: 합성 200건이 최대 4.8MB(100쪽 빽빽), 빼지 않으면 10쪽×200건 26MB
MAX_SMALL = 4 * 2**10      # 로그인하지 않은 사람도 보낼 수 있는 기능과 비밀번호를 받는 기능
TAKES_PASSWORD = ("add_account", "reset_password", "change_password", "set_check_key")
LEAVES_WORK = ("upload", "read_start", "reread", "make_start")      # 답한 뒤에도 원본이나 읽기가 서버에 남는 기능
NEED_LOGIN = {"error": "로그인이 필요해요", "login": True}      # 401은 실행하지 않았을 때만 준다: 화면이 다시 로그인한 뒤 같은 요청을 다시 보낸다
TOO_LATE = {"error": "처리하는 사이에 로그인이 끝났어요 — 다시 해 주세요"}
FILE = "application/octet-stream"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]


# Edge가 계정 동기화로 가져온 확장 프로그램이 문서 화면의 글자를 읽거나, Edge가 바깥으로 연결하지 못하게(결정 97)
PRIVATE_FLAGS = ["--disable-extensions", "--disable-sync", "--disable-features=MediaRouter",
                 "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"]


def find_browser():
    for p in EDGE_PATHS:
        if os.path.exists(p):
            return p
    return shutil.which("msedge") or shutil.which("chrome")


LOCK_WAIT = 3      # 초. 방금 닫은 프로그램이 끝나는 중일 수 있다
ALREADY = "이미 켜져 있어요.\n\n열려 있는 BridgeDocs 창을 쓰세요. 창이 보이지 않으면 잠시 뒤 다시 켜 보세요."


def lock_paths() -> list[Path]:
    """둘이 같이 켜지면 안 되는 자리: 계정 파일(켤 때 로그인을 지운다)과 올린 원본 폴더(켤 때 비운다)."""
    from web_api import UPLOADS
    db = accounts.db_path()
    return [db.with_name(f"{db.name}.켜짐"), UPLOADS.with_name("uploads.켜짐")]


def hold(path: Path):
    """이 파일을 잡은 열린 파일. 다른 프로그램이 잡고 있으면 None. 프로그램이 죽어도 Windows가 풀어 준다.
    shortcut: Windows에서만 막는다, 맥·리눅스에서 쓰게 되면 fcntl.flock을 더한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a")
    if os.name == "nt":
        import msvcrt
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            f.close()
            return None
    return f


def hold_all() -> list | None:
    """모두 잡으면 그 목록(끝날 때까지 들고 있는다), 하나라도 못 잡으면 None."""
    end = time.monotonic() + LOCK_WAIT
    while True:
        held = [hold(p) for p in lock_paths()]
        if all(held):
            return held
        for f in filter(None, held):
            f.close()
        if time.monotonic() >= end:
            return None
        time.sleep(0.5)


def tell(text: str) -> None:
    print(text)
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "BridgeDocs", 0x40 | 0x10000)      # 정보 그림, 맨 앞에


def no_password_saving(profile: Path) -> None:
    """이 프로그램이 쓰는 브라우저 프로필에서 비밀번호 저장을 묻지 않게 한다. 직원이 평소에 쓰는 브라우저 설정은 건드리지 않는다."""
    path = profile / "Default" / "Preferences"
    try:
        prefs = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):      # 처음 켜거나 깨진 파일: 브라우저가 나머지를 채운다
        prefs = {}
    prefs = prefs if isinstance(prefs, dict) else {}
    prefs = {**prefs, "credentials_enable_service": False, "credentials_enable_autosignin": False,
             "profile": {**(prefs.get("profile") or {}), "password_manager_enabled": False}}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(prefs), encoding="utf-8")
    except OSError as err:      # 묻는 창이 뜰 뿐이므로 프로그램은 켠다
        print(f"[warn] 브라우저 설정을 바꾸지 못했어요: {err}")


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".woff2": "font/woff2"}      # 기본값은 octet-stream
    api = None      # web_api.Api (start_server가 넣음). None이면 화면 파일만 준다
    new_cookie = None      # 이번 답에 붙일 쿠키(연결 하나에 요청 하나라 다음 요청에 남지 않는다)
    timeout = 60    # 보내다 멈춘 연결을 끊는다. 소켓 읽기·쓰기에만 걸려 오래 걸리는 처리는 끊지 않는다

    def log_message(self, *args):
        pass

    def end_headers(self) -> None:
        if self.command != "POST":      # 화면 파일: 새로 빌드한 화면이 바로 보이게 쓸 때마다 바뀌었는지 묻는다
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def _reply(self, body: dict | bytes, code: int = 200, kind: str = XLSX) -> None:
        """bytes면 파일 내용(kind), 아니면 JSON."""
        is_file = isinstance(body, bytes)
        data = body if is_file else json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind if is_file else "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")       # 개인정보가 브라우저 캐시에 남지 않게
        self.send_header("Content-Length", str(len(data)))
        if self.new_cookie:
            self.send_header("Set-Cookie", f"{self.new_cookie}; HttpOnly; SameSite=Strict; Path=/")
        self.end_headers()
        self.wfile.write(data)

    def _size(self) -> int | None:
        """머리글에 적힌 몸통 크기. 없거나 잘못됐거나 조각(chunked)으로 보내면 None."""
        size = self.headers.get("Content-Length", "")
        if self.headers.get("Transfer-Encoding") or not re.fullmatch(r"\d{1,18}", size, re.ASCII):
            return None
        return int(size)

    def _limit(self, name: str) -> int:
        """이 기능이 받는 몸통의 한도. 받을 때와 거절해 버릴 때 모두 이것을 쓴다."""
        return MAX_UPLOAD if name == "upload" else MAX_SMALL if ACCESS.get(name) == "open" or name in TAKES_PASSWORD else MAX_JSON

    def _read(self, size: int) -> bytes | None:
        """몸통을 size만큼. 덜 오고 끝나거나 상대가 연결을 끊었으면 None(처리하지도 답하지도 않는다)."""
        try:
            data = self.rfile.read(size)
        except ConnectionError:
            return None
        return data if len(data) == size else None

    def _length(self, name: str) -> int | None:
        """몸통을 읽기 전에 크기를 본다. 잘못됐으면 여기서 답하고 None."""
        size = self._size()
        if size is None:
            missing = self.headers.get("Transfer-Encoding") or self.headers.get("Content-Length") is None
            self._refuse({"error": "요청 크기를 알 수 없거나 잘못됐어요"}, 411 if missing else 400)
        elif size > (limit := self._limit(name)):
            self._refuse({"error": f"파일이 너무 커요({limit >> 20}MB까지 넣을 수 있어요)" if name == "upload"
                          else f"보내는 내용이 너무 커요({limit >> 10}KB까지)" if limit < 2**20
                          else f"한 번에 보내는 내용이 너무 커요({limit >> 20}MB까지) — 문서를 나눠서 해 주세요"}, 413)
        else:
            return size

    def _refuse(self, body: dict, code: int) -> None:
        """거절. 몸통을 안 읽고 끊으면 Edge가 답을 못 받으므로 한도 안이면 읽어 버린다. 한도를 넘거나 크기를 모르면 읽지 않는다."""
        left = self._size() or 0
        if left <= self._limit(self.path[5:].split("?")[0]):
            while left:
                step = min(left, 2**16)
                if self._read(step) is None:
                    return
                left -= step
        self._reply(body, code)

    def do_POST(self):
        host = self.headers.get("Host", "").split(":")[0]
        if host != "127.0.0.1" or self.headers.get("X-BD") != "1" or not self.path.startswith("/api/") or not self.api:
            return self._refuse({"error": "허용하지 않는 요청"}, 403)
        name = self.path[5:].split("?")[0]
        if name not in ACCESS:
            return self._refuse({"error": f"없는 기능 — {name}"}, 404)
        account, self.started = None, time.time()
        if ACCESS[name] != "open":
            try:
                account = accounts.session(self._token())
            except Exception:      # 계정을 확인하지 못하면 열어 주지 않는다
                traceback.print_exc()
                return self._refuse({"error": "계정 파일을 읽지 못했어요 — 잠시 뒤 다시 해 보세요"}, 500)
            if not account or unquote(self.headers.get("X-BD-User", account.login_id)) != account.login_id:
                return self._refuse(NEED_LOGIN, 401)
            if ACCESS[name] == "admin" and account.role != "admin":
                return self._refuse({"error": "관리자만 할 수 있어요"}, 403)
        size = self._length(name)
        if size is None:
            return
        if not account:
            return self._run(name, size)
        window = self.headers.get("X-BD-Window", "")
        token = caller.set(Caller(account, window if re.fullmatch(r"[A-Za-z0-9]{1,40}", window) else "", []))
        try:
            self._run(name, size)
        finally:
            caller.reset(token)

    def _run(self, name: str, size: int) -> None:
        """부른 사람이 정해진 뒤(로그인 전에 부르는 기능은 없이): 몸통을 읽고 실행해 답한다."""
        body = self._read(size)
        if body is None:
            return
        answered = False      # 맡긴 읽기를 화면이 알게 됐는지. 오류로 답하면 화면은 모르는 읽기다
        try:
            if name == "upload":
                result = self.api.save_upload(self.headers.get("X-Batch", ""), unquote(self.headers.get("X-Name", "")), body)
            else:
                run = getattr(self, f"on_{name}", None) or getattr(self.api, name)
                result = run(**(json.loads(body or b"{}")))
            if name in LEAVES_WORK and self._logged_out():
                if name == "upload":
                    Path(result).unlink(missing_ok=True)
                elif name == "make_start":
                    self.api.make_drop(result)
                return self._reply(TOO_LATE)
            answered = True
        except ValueError as err:          # 엔진의 약속: 화면에 그대로 보여 줄 한국어 문구
            return self._reply({"error": str(err)})
        except sqlite3.Error:      # 다른 연결이 오래 쓰고 있거나 디스크가 가득 참. SQLite의 문구는 영어다
            traceback.print_exc()
            return self._reply({"error": f"{accounts.db_path().name} 파일을 읽거나 쓰지 못했어요 — 잠시 뒤 다시 해 보세요"})
        except Exception as err:
            traceback.print_exc()
            return self._reply({"error": f"처리 중 오류: {err}"})
        finally:
            if name in LEAVES_WORK:
                jobs = caller.get().jobs
                if jobs and not answered:
                    self.api.take_back(jobs)
                self.api.settle(jobs)
        self._reply(result if isinstance(result, bytes) else {"ok": result}, kind=FILE if name == "make_file" else XLSX)

    # ── 로그인: 쿠키와 요청 주소가 필요해 Api가 아니라 여기서 한다 ──
    def _token(self) -> str:
        found = re.search(r"(?:^|;\s*)bd_session=([\w-]+)", self.headers.get("Cookie", ""), re.ASCII)
        return found[1] if found else ""

    def _is_this_pc(self) -> bool:
        return self.client_address[0] == "127.0.0.1"

    def _who(self, token: str) -> dict:
        """first: 계정이 하나도 없어 첫 관리자를 만들 차례인지. 프로그램이 켜진 PC에만 알린다."""
        account = accounts.session(token)
        return {"user": account and {"login_id": account.login_id, "name": account.name, "role": account.role},
                "first": not account and self._is_this_pc() and not accounts.has_accounts()}

    def on_session(self) -> dict:
        return self._who(self._token())

    def on_login(self, login_id: str, password: str, keep: bool = False) -> dict:
        token = accounts.login(login_id, password, keep=keep)
        accounts.logout(self._token())      # 브라우저가 버릴 쿠키의 세션이 8시간 남지 않게. 앞사람의 원본과 읽기는 다시 로그인해 이어 가게 둔다
        self.new_cookie = f"bd_session={token}" + (f"; Max-Age={accounts.KEEP_SECONDS}" if accounts.is_kept(token) else "")
        return self._who(token)

    def on_first_admin(self, login_id: str, name: str, password: str) -> dict:
        if not self._is_this_pc():
            raise ValueError("첫 관리자는 프로그램이 켜진 PC에서만 만들 수 있어요")
        accounts.add_account(login_id, name, "admin", password, first=True)
        return self.on_login(login_id, password)

    def on_logout(self) -> None:
        accounts.logout(self._token())
        self._forget_uploads(caller.get().account.id)
        self.api.cancel_all()
        self.new_cookie = "bd_session=; Max-Age=0"

    def on_change_password(self, old: str, new: str) -> None:
        accounts.change_password(caller.get().account.id, old, new, self._token())
        self.new_cookie = f"bd_session={self._token()}"      # 로그인 유지가 끝났다: 창을 닫으면 사라지는 쿠키로 바꾼다

    def _logged_out(self) -> bool:
        """이 요청을 처리하는 사이에 로그아웃했는지. 요청이 온 때를 기준으로 본다: 그사이 8시간이 지난 것은 로그아웃이 아니다."""
        return accounts.session(self._token(), now=lambda: self.started) is None

    def _forget_uploads(self, account_id: int) -> None:
        """정리에 실패해도 로그인·로그아웃은 끝낸다. 남은 파일은 다음 로그아웃이나 프로그램을 끝낼 때 지운다."""
        try:
            self.api.forget_uploads(account_id)
        except Exception:
            traceback.print_exc()


class Server(http.server.ThreadingHTTPServer):
    request_queue_size = 128      # 기본값 5면 연결이 60개쯤 몰릴 때 끊긴다


def start_server(api=None):
    Handler.api = api
    handler = functools.partial(Handler, directory=str(DIST))
    server = Server(("127.0.0.1", 0), handler)  # 0: 빈 포트를 고른다
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def make_api():
    from service import DesktopService
    from web_api import Api
    return Api(DesktopService())


def main():
    if not (DIST / "index.html").exists():
        sys.exit("Front/dist/index.html이 없습니다. Front 폴더에서 먼저 npm run build 를 실행하세요.")
    browser = find_browser()
    if not browser:
        sys.exit("Edge나 Chrome을 찾지 못했습니다.")
    import offline
    offline.ensure_offline()      # torch·paddle을 불러오기 전에. 계정 파일의 자리(BD_CUSTOM)도 여기서 정한다
    try:
        held = hold_all()      # make_api와 prepare 앞에: 둘이 올린 원본과 로그인을 지운다
    except OSError as err:
        sys.exit(f"프로그램 폴더에 파일을 쓸 수 없어요 — 폴더를 확인하세요: {err.filename}")
    if not held:
        return tell(ALREADY)
    api = make_api()
    try:
        accounts.prepare()
    except ValueError as err:
        sys.exit(str(err))
    api.prepare_results()      # 계정 파일 뒤에: 옛 결과의 주인을 변경 기록에서 찾는다
    server = start_server(api)
    url = f"http://127.0.0.1:{server.server_port}/index.html"
    # 따로 쓰는 프로필이라야 창을 닫을 때까지 기다린다(이미 열린 Edge에 붙지 않음)
    profile = Path(os.environ.get("LOCALAPPDATA", ROOT)) / "BridgeDocs" / "edge-profile"
    no_password_saving(profile)
    subprocess.run([browser, f"--app={url}", f"--user-data-dir={profile}",
                    "--no-first-run", "--start-maximized", *PRIVATE_FLAGS])
    api._stop_everyone()      # 창을 닫으면 읽던 작업을 멈춘다
    server.shutdown()
    from web_api import UPLOADS
    shutil.rmtree(UPLOADS, ignore_errors=True)      # 올린 원본을 남기지 않는다(강제로 꺼지면 다음에 켤 때 지운다)


if __name__ == "__main__":
    main()
