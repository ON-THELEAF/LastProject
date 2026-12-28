"""관리자가 비밀번호를 잊었을 때: python SERVER/reset_admin.py <아이디>
이 PC에서 새 비밀번호를 두 번 입력받아 바꾼다. 그 계정의 로그인은 모두 끝나고 잠금도 풀린다. 프로그램이 켜져 있어도 된다."""
import getpass
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from DB import accounts  # noqa: E402


def main() -> None:
    if len(sys.argv) != 2:      # 비밀번호를 인자로 받으면 명령 기록에 남는다
        sys.exit("사용법: python SERVER/reset_admin.py <관리자 아이디>  (비밀번호는 실행한 뒤에 물어요)")
    try:
        login_id = accounts._login_id(sys.argv[1])
        admin = next((a for a in accounts.list_accounts() if a.login_id == login_id and a.role == "admin"), None)
        if not admin:
            sys.exit("그 아이디의 관리자가 없어요. 직원의 비밀번호는 관리자가 프로그램의 [관리] 화면에서 재설정해요")
        password = getpass.getpass("새 비밀번호(8자 이상, 입력해도 보이지 않아요): ")
        if password != getpass.getpass("새 비밀번호 다시: "):
            sys.exit("두 비밀번호가 서로 달라요. 바꾸지 않았어요")
        accounts.reset_password(admin.id, password, by=admin.id, command=True)      # 입력하는 사이에 직원이 됐으면 바꾸지 않는다
    except ValueError as err:
        sys.exit(str(err))
    except sqlite3.Error:
        sys.exit(f"계정 파일을 쓸 수 없어요. 프로그램을 한 번이라도 켰는지 확인하세요: {accounts.db_path()}")
    print(f"{admin.name}({admin.login_id})의 비밀번호를 바꿨어요. 새 비밀번호로 로그인하세요")


if __name__ == "__main__":
    main()
