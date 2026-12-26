"""열 수 없는 파일은 직원이 읽을 수 있는 이유로 알린다: 영어 오류나 서버 폴더 경로를 보이지 않는다(클릭 점검에서 나옴)."""
import pymupdf
import pytest
from PIL import Image

from Fuc.read_pipeline import read_pipeline as rp


def _locked(path):
    d = pymupdf.open()
    d.new_page()
    d.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="1", owner_pw="2")


MAKE = {
    "빈.pdf": lambda p: p.write_bytes(b""),
    "빈.png": lambda p: p.write_bytes(b""),
    "깨진.pdf": lambda p: p.write_bytes(b"%PDF-1.4 broken"),
    "깨진.png": lambda p: p.write_bytes(b"\x89PNG\r\n\x1a\nxx"),
    "암호.pdf": _locked,
    "큰그림.png": lambda p: Image.new("1", (14000, 14000)).save(p),
}
WORD = {"암호.pdf": "비밀번호", "큰그림.png": "너무 커요"}


@pytest.mark.parametrize("name", MAKE)
@pytest.mark.parametrize("open_it", [lambda p: rp.read_pages([p], None), lambda p: rp.read_blank([p], None), lambda p: rp.load_pages([p])], ids=["읽기", "빈 서식", "쪽 그림"])
def test_unopenable_file_says_why_in_korean(tmp_path, name, open_it):
    path = tmp_path / name
    MAKE[name](path)
    with pytest.raises(ValueError) as e:
        open_it(path)
    assert WORD.get(name, "열 수 없어요") in str(e.value)
    assert str(tmp_path) not in str(e.value) and "\\" not in str(e.value)
    path.unlink()       # 깨진 파일도 잡고 있지 않는다


def test_out_of_memory_is_not_called_a_broken_file(tmp_path, monkeypatch):
    path = tmp_path / "a.png"
    Image.new("RGB", (10, 10)).save(path)
    monkeypatch.setattr(rp.ImageOps, "exif_transpose", lambda im: (_ for _ in ()).throw(MemoryError("out of memory")))
    with pytest.raises(MemoryError):
        rp.load_pages([path])
