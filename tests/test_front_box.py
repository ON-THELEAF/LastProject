"""화면의 칸 상자 좌표 계산(Front/src/box.ts)을 node로 확인한다."""
import shutil
import subprocess
from pathlib import Path

import pytest

FRONT = Path(__file__).resolve().parents[1] / "Front"


@pytest.mark.skipif(not shutil.which("node"), reason="node가 없음")
def test_box_math():
    r = subprocess.run(["node", "tests/box.check.ts"], cwd=FRONT, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
