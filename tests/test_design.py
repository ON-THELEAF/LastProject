"""DESIGN.md의 색·모양 표와 테마 파일의 값이 같은지. 디자인 규칙은 DESIGN.md에서만 정한다."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_design_table_matches_theme():
    design = dict(re.findall(r"^\| `(--[\w-]+)` \| `([^`]+)` \|", (ROOT / "DESIGN.md").read_text(encoding="utf-8"), re.M))
    code = (ROOT / "Front/src/astryx-themes.ts").read_text(encoding="utf-8")
    names = dict(re.findall(r'^const (\w+) = "([^"]+)"', code, re.M))
    pairs = re.findall(r'"(--[\w-]+)": (?:"([^"]+)"|([A-Z]+))', code)
    theme = {k: text or names[name] for k, text, name in pairs if name != "FONT"}     # 글꼴은 tests/test_font.py가 본다
    assert theme and design == theme


def test_no_color_values_outside_theme():
    screens = [p for p in (ROOT / "Front/src").glob("*.tsx") if p.name != "make.tsx"] + [ROOT / "Front/src/index.css"]
    assert not [(p.name, m) for p in screens for m in re.findall(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b|rgba?\(", p.read_text(encoding="utf-8"))]
