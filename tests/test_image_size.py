"""큰 이미지 줄이기·사진 바로 세우기·메모리 부족이면 그 문서만 실패(2-B A단계)."""
from pathlib import Path

import pytest
from PIL import Image

import bridgedocs as bd
from Fuc.read_pipeline import read_pipeline as rp
from Fuc.redact import redact
from worker import ReadJob


def save(tmp_path, size, name="a.jpg", exif=None):
    p = tmp_path / name
    Image.new("RGB", size, "white").save(p, **({"exif": exif} if exif else {}))
    return p


def test_large_image_is_shrunk_to_max_side(tmp_path):
    img = rp.open_image(save(tmp_path, (4000, 6000)))
    assert max(img.size) == rp.MAX_SIDE and abs(img.width / img.height - 4 / 6) < 0.001


def test_150dpi_a4_image_is_not_changed(tmp_path):
    assert rp.open_image(save(tmp_path, (1240, 1754))).size == (1240, 1754)


def test_phone_photo_is_turned_upright(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6        # 휴대폰을 세워 찍은 사진(옆으로 누워 저장됨)
    assert rp.open_image(save(tmp_path, (1200, 900), exif=exif)).size == (900, 1200)


def test_view_and_masked_copy_use_same_page_size_as_reading(tmp_path):
    p = save(tmp_path, (4000, 6000))
    read = rp.open_image(p).size
    assert bd.load_pages([p])[0].size == read
    assert redact._page_images([p])[0].size == read


OOM = [MemoryError(), RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB"), RuntimeError("bad allocation")]


@pytest.mark.parametrize("err", OOM)
def test_out_of_memory_in_a_field_fails_the_document(err, monkeypatch):
    def boom(*a, **k):
        raise err
    monkeypatch.setattr(rp, "read_box_info", boom)
    sp = {"label": "메모", "kind": "text", "box": {"page": 1, "x0": .1, "y0": .1, "x1": .4, "y1": .2}}
    with pytest.raises(type(err)):
        rp.read_a_field(sp, None, None, None, Image.new("RGB", (100, 100)), [], lambda: None)
    monkeypatch.setattr(rp, "b_second", boom)
    with pytest.raises(type(err)):
        rp._b_decide(sp, "값", None, 0, None, None, [None], [[]])


@pytest.mark.parametrize("err", OOM)
def test_out_of_memory_document_fails_and_next_document_is_read(err, tmp_path):
    files = [save(tmp_path, (50, 50), n) for n in ("a.jpg", "b.jpg")]

    class Engine:
        def get(self):
            return None, None, None

    def process(paths, *a, **k):
        if Path(paths[0]).stem == "a":
            raise err
        return {"fields": []}
    job = ReadJob(files, tmp_path / "out", False, Engine(), process=process)
    done, failed = [], []
    job.doc_done.connect(done.append)
    job.doc_failed.connect(lambda n, r: failed.append((n, r)))
    job.run()
    assert [n for n, _ in failed] == ["a"] and "메모리 부족" in failed[0][1]
    assert len(done) == 1
