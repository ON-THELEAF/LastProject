"""테스트 공통: 엔진을 오프라인 설정으로 불러오고, 개인정보 없는 합성 문서(PDF·DOCX)를 만든다."""
import json
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "Fuc"), str(ROOT / "SERVER")]

import offline  # noqa: E402

# torch·paddle보다 먼저: 모델을 models\ 에서만 찾게. 작업 트리(.claude/worktrees/…)에는 models\가 없으니 위 폴더의 것을 쓴다
_BASE = next(p for p in [ROOT, *ROOT.parents] if (p / "models").is_dir())
assert not offline.missing_models(_BASE / "models"), "models\\ 에 모델이 없음 — 테스트가 인터넷에서 받지 않도록 멈춤"
offline.setup_offline(_BASE)

import bridgedocs as bd  # noqa: E402,F401
import web_api  # noqa: E402
from access import Caller, caller  # noqa: E402
from DB import vault  # noqa: E402
from DB.accounts import Account  # noqa: E402

FONT = "C:/Windows/Fonts/malgun.ttf"
ME = Account(1, "admin", "김관리", "admin")      # 시험을 하는 사람. HTTP 시험의 site가 만드는 첫 계정과 같다


def put_result(path, doc):
    """시험이 결과 파일을 직접 만든다. 프로그램처럼 잠가서 쓴다."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(vault.lock(json.dumps(doc, ensure_ascii=False).encode("utf-8")))


def result_text(path):
    return vault.unlock(Path(path).read_bytes()).decode("utf-8")


def make_pdf(lines, path):
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for i, t in enumerate(lines):
        if t:
            page.insert_text((70, 90 + i * 24), t, fontsize=11, fontfile=FONT, fontname="malgun")
    doc.save(path)
    return path


def make_docx(lines, path):
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{t}</w:t></w:r></w:p>' for t in lines)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:document {W}><w:body>{body}</w:body></w:document>')
    return path


@pytest.fixture(autouse=True)
def _test_caller(tmp_path, monkeypatch):
    """Api를 직접 부르는 시험에도 부른 사람이 있게. HTTP로 부를 때와 같은 계정이라 올린 파일과 결과가 이어진다."""
    monkeypatch.setenv("BD_CUSTOM", str(tmp_path / "양식.json"))      # 시험이 이 PC의 진짜 계정·양식 파일을 만들거나 고치지 않게
    monkeypatch.setattr(web_api, "UPLOADS", tmp_path / "up")      # Api()는 만들 때 이 폴더를 지운다
    token = caller.set(Caller(ME, ""))
    yield
    caller.reset(token)


@pytest.fixture
def cert_lines():
    return ["수 료 증", "성명: 김하늘", "과정명: 데이터 분석 실무 과정", "수료일: 2026년 10월 31일",
            "증명서 번호: 제 2026-0417 호", "한빛직업능력개발원장"]
