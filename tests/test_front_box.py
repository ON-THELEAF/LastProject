"""화면의 칸 상자 좌표(Front/src/box.ts)·종이 크기(zoom.ts) 계산과 보내기 전 크기 확인·다시 로그인한 뒤 보내기(api.ts),
저장하지 못한 값을 다시 저장한 뒤 다시 읽기·내보내기(store.ts·export.tsx), 변경 기록의 거르기와 이어 보기(admin.tsx)를 node로 확인한다."""
import shutil
import subprocess
from pathlib import Path

import pytest

FRONT = Path(__file__).resolve().parents[1] / "Front"


@pytest.mark.skipif(not shutil.which("node"), reason="node가 없음")
@pytest.mark.parametrize("check", ["box", "zoom", "api", "candidates", "relogin", "store", "export", "audit"])
def test_front_math(check):
    r = subprocess.run(["node", f"tests/{check}.check.ts"], cwd=FRONT, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
