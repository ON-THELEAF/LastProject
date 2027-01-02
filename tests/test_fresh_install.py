"""새로 설치한 프로그램의 처음 모습과, 이 PC에만 있어야 하는 것이 git(설치본)에 들어가지 않는지."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import checking
from DB import accounts, storage

ROOT = Path(__file__).resolve().parents[1]
LOOK = """
import json, sys
sys.path[:0] = [r"{0}", r"{0}/Fuc", r"{0}/SERVER"]
import checking
from DB import accounts, storage
accounts.prepare()
print(json.dumps({{"days": storage.keep_days(), "check": checking.status(), "settings": checking.settings(), "first": not accounts.has_accounts(), "forms": storage.custom_types(), "at": str(storage.custom_path())}}))
"""


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), "-c", "core.quotepath=off", *args], capture_output=True, text=True, encoding="utf-8")


@pytest.fixture(scope="module")
def tracked():
    if shutil.which("git") is None or git("rev-parse").returncode:
        pytest.skip("git 저장소가 아니면 볼 수 없다")
    return git("ls-files").stdout.splitlines()


def test_a_fresh_copy_keeps_results_7_days_and_checking_is_off(tracked, tmp_path):
    """설치본 = git에 있는 파일. 이 PC의 설정 파일이 옆에 없는 곳에서 그대로 실행해 본다."""
    for name in tracked:
        if name.startswith(("DB/", "SERVER/", "Fuc/")):
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, tmp_path / name)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BD_", "PYTHONPATH"))}
    done = subprocess.run([sys.executable, "-X", "utf8", "-c", LOOK.format(tmp_path.as_posix())], capture_output=True, text=True, encoding="utf-8", env=env, cwd=tmp_path)
    assert done.returncode == 0, done.stderr[-800:]
    got = json.loads(done.stdout.splitlines()[-1])
    assert Path(got["at"]).parent == tmp_path      # 이 PC의 저장소를 보고 있지 않다
    assert got["days"] == 7
    assert got["check"] == {"on": False, "online": False} and got["settings"] == {"on": False, "key": "", "broken": False}
    assert got["first"] is True and not got["forms"]      # 계정도 양식도 없다


def test_what_belongs_to_this_pc_is_never_in_git(tracked, monkeypatch):
    for name in ("BD_CUSTOM", "BD_DB", "BD_OUT"):
        monkeypatch.delenv(name, raising=False)
    here = [storage.custom_path(), storage.keep_path(), checking.settings_path(), accounts.db_path(), ROOT / "설정.json", ROOT / "양식" / "a.pdf", ROOT / "고른 칸.json"]
    names = [p.relative_to(ROOT).as_posix() for p in here]
    assert not set(names) & set(tracked)
    for name in names:
        assert git("check-ignore", "-q", name).returncode == 0, f"{name}을 git이 무시하지 않는다"
        assert git("check-ignore", "-q", name + ".새것").returncode == 0 or name.endswith((".pdf", "설정.json")), name      # 저장하다 만 임시 파일


def test_git_has_no_results_forms_or_keys(tracked):
    private = ("문서/", "실제 문서/", "실제문서/", "문서 예시/", "models/", "양식/")
    bad = [n for n in tracked if n.startswith(private) or n.endswith((".db", ".dat", ".pem", ".pfx", ".key", ".env"))
           or (n.startswith("서식 받음/") and not n.endswith(".py"))]
    assert not bad
