"""화면 글꼴(결정 87): 받은 원본 그대로이고, 서버가 글꼴 종류로 보내며, 외부 주소로 불러오지 않는다."""
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "SERVER"))
import web_app  # noqa: E402

SRC = ROOT / "Front/src"


def test_font_file_is_the_official_original():
    digest = hashlib.sha256((SRC / "fonts/PretendardVariable.woff2").read_bytes()).hexdigest()
    assert digest == "9599f12fd42fc0bce1cd50b47a0c022e108d7aa64dd0d1bb0ed44f3282d900b4"
    assert digest in (ROOT / "THIRD_PARTY/Pretendard-SOURCE.txt").read_text(encoding="utf-8")


def test_server_sends_font_type():
    assert web_app.Handler.guess_type(web_app.Handler.__new__(web_app.Handler), "x/PretendardVariable.woff2") == "font/woff2"


def test_no_font_from_outside():
    css = "".join(p.read_text(encoding="utf-8") for p in SRC.glob("*.css"))
    assert re.findall(r"url\(([^)]*woff2?[^)]*)\)", css) == ['"./fonts/PretendardVariable.woff2"']
    assert not re.search(r"(@import|url\()\s*[^;]*https?://", css)
