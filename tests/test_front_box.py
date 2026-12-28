"""화면의 칸 상자 좌표(Front/src/box.ts)·종이 크기(zoom.ts) 계산과 보내기 전 크기 확인·다시 로그인한 뒤 보내기(api.ts)를 node로 확인한다."""
import shutil
import subprocess
from pathlib import Path

import pytest

FRONT = Path(__file__).resolve().parents[1] / "Front"


@pytest.mark.skipif(not shutil.which("node"), reason="node가 없음")
@pytest.mark.parametrize("check", ["box", "zoom", "api", "candidates", "relogin"])
def test_front_math(check):
    r = subprocess.run(["node", f"tests/{check}.check.ts"], cwd=FRONT, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
