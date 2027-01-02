"""문서 검증에서 값을 밖으로 보내지 않는 검사(결정 155). 일부러 고친 문서는 찾고, 멀쩡한 문서는 의심하지 않는다. 모두 가짜 값."""
import datetime
import re

import cv2
import numpy as np
import pymupdf
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID

from conftest import make_pdf
from doc_checks import OK, UNKNOWN, WARN, date_order, qr, rrn_birth, signature


def f(label, value, status="auto"):
    return {"key": label, "label": label, "kind": "text", "value": value, "status": status}


# ── 주민등록번호 앞자리와 생년월일 ──
@pytest.mark.parametrize("rrn,birth,state", [
    ("900102-1234567", "1990-01-02", OK), ("900102-1******", "1990-01-02", OK), ("050102-3234567", "2005-01-02", OK),
    ("900102-5234567", "1990-01-02", OK), ("050102-8234567", "2005-01-02", OK),
    ("900102-*******", "1990-01-02", OK),      # 세기를 모르면 여섯 자리만 견준다
    ("900103-1234567", "1990-01-02", WARN), ("900102-3234567", "1990-01-02", WARN), ("050102-1234567", "2005-01-02", WARN),
    ("900102-1234567", "1990-02-01", WARN), ("900102-1234567", "1991-01-02", WARN),
    ("90010-1234567", "1990-01-02", UNKNOWN), ("900102-1234567", "", UNKNOWN)])
def test_rrn_and_birth(rrn, birth, state):
    assert rrn_birth([f("신청인 주민등록번호", rrn), f("신청인 생년월일", birth)])["state"] == state


def test_rrn_reason_shows_both_and_says_birthdays_can_differ():
    r = rrn_birth([f("주민등록번호", "900103-1234567"), f("생년월일", "1990-01-02")])
    assert "1990-01-02" in r["lines"][0] and "900103" in r["lines"][0] and "1234567" not in str(r)


def test_rrn_only_compares_the_same_person_and_confirmed_cells():
    assert rrn_birth([f("장애인 주민등록번호", "900102-1234567"), f("보호자 생년월일", "1960-05-05")])["state"] == UNKNOWN
    assert rrn_birth([f("주민등록번호", "900103-1234567", "review"), f("생년월일", "1990-01-02")])["state"] == UNKNOWN


# ── 날짜 순서 ──
@pytest.mark.parametrize("first,second,name", [
    ("계약 시작일", "계약 종료일", "계약서"), ("입사일자", "퇴사일자", "경력증명서"), ("입학 연월일", "졸업 연월일", "졸업증명서"),
    ("개업연월일", "폐업일", "폐업사실증명"), ("발급일", "만료일", "자격증"), ("신청일", "발급일", "재직증명서")])
def test_date_order(first, second, name):
    good, bad = [f(first, "2020-03-01"), f(second, "2021-03-01")], [f(first, "2021-03-01"), f(second, "2020-03-01")]
    assert date_order(good, name)["state"] == OK and date_order(bad, name)["state"] == WARN
    assert date_order([f(first, "2020-03-01"), f(second, "2020-03-01")], name)["state"] == OK
    assert date_order([bad[0], {**bad[1], "status": "review"}], name)["state"] == UNKNOWN


def test_date_order_skips_unclear_pairs():
    """재발급 신청서의 발급일은 옛 증서의 것이라 신청일보다 앞선다."""
    assert date_order([f("신청일", "2026-01-01"), f("발급일", "2018-01-01")], "교원자격증재교부신청서")["state"] == UNKNOWN
    assert date_order([f("갑 시작일", "2026-01-01"), f("을 종료일", "2018-01-01")], "계약서")["state"] == UNKNOWN


# ── PDF 전자서명 ──
@pytest.fixture(scope="module")
def signer():
    key = rsa.generate_private_key(65537, 2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
    now = datetime.datetime(2026, 1, 1)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
            .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=3650)).sign(key, hashes.SHA256()))
    return cert, key


def sign(data, signer, size=8192):
    """PDF 끝에 서명 객체를 덧붙이고 시험용 열쇠로 서명한다."""
    prev, n = int(re.findall(rb"startxref\s+(\d+)", data)[-1]), int(re.findall(rb"/Size (\d+)", data)[-1])
    root = re.findall(rb"/Root (\d+ 0 R)", data)[-1]
    if not data.endswith(b"\n"):
        data += b"\n"
    head = b"%d 0 obj\n<</Type/Sig/Filter/Adobe.PPKLite/SubFilter/adbe.pkcs7.detached/ByteRange[0 %%010d %%010d %%010d]/Contents" % n
    start = len(data) + len(head % (0, 0, 0))
    at = len(data)
    after = b">>\nendobj\n"
    xref = start + size + 2 + len(after)
    after += b"xref\n%d 1\n%010d 00000 n \ntrailer\n<</Size %d/Root %s/Prev %d>>\nstartxref\n%d\n%%%%EOF\n" % (n, at, n + 1, root, prev, xref)
    front = data + head % (start, start + size + 2, len(after))
    cms = (pkcs7.PKCS7SignatureBuilder().set_data(front + after).add_signer(*signer, hashes.SHA256())
           .sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.DetachedSignature, pkcs7.PKCS7Options.Binary]))
    return front + b"<" + cms.hex().encode().ljust(size, b"0") + b">" + after


def add(path, data, change):
    """서명한 파일을 열어 change를 하고, 덧붙이는 방식으로 저장한다."""
    path.write_bytes(data)
    doc = pymupdf.open(path)
    change(doc)
    doc.saveIncr()
    doc.close()
    return path.read_bytes()


@pytest.fixture
def signed(tmp_path, signer):
    return sign(open(make_pdf(["certificate", "name: Kim", "amount: 1,000"], str(tmp_path / "a.pdf")), "rb").read(), signer)


def test_signed_and_untouched(signed):
    r = signature(signed)
    assert r["state"] == OK and "누가 서명했는지" in str(r["lines"])


def test_text_added_after_signing(signed, tmp_path):
    r = signature(add(tmp_path / "b.pdf", signed, lambda d: d[0].insert_text((70, 300), "amount: 9,000")))
    assert r["state"] == WARN and "1쪽" in r["lines"][0]


def test_page_added_after_signing(signed, tmp_path):
    assert signature(add(tmp_path / "b.pdf", signed, lambda d: d.new_page()))["state"] == WARN


def test_signed_part_changed(signed):
    at = signed.index(b"/Producer") if b"/Producer" in signed else 20
    assert signature(signed[:at] + bytes([signed[at] ^ 1]) + signed[at + 1:])["state"] == WARN


def test_invisible_update_and_second_signature_are_not_suspected(signed, tmp_path, signer):
    """멀쩡한 문서: 서명 뒤에 보이지 않는 정보(유효성 자료 등)나 두 번째 서명이 붙는다."""
    assert signature(add(tmp_path / "b.pdf", signed, lambda d: d.set_metadata({"title": "x"})))["state"] == OK
    assert signature(sign(signed, signer))["state"] == OK


def test_change_between_two_signatures_is_found(signed, tmp_path, signer):
    changed = add(tmp_path / "b.pdf", signed, lambda d: d[0].insert_text((70, 300), "amount: 9,000"))
    assert signature(sign(changed, signer))["state"] == WARN


def test_no_signature_and_broken_files_are_unknown(tmp_path):
    assert signature(open(make_pdf(["a"], str(tmp_path / "a.pdf")), "rb").read())["state"] == UNKNOWN
    for data in (b"", b"\x89PNG....", b"%PDF-1.7 /ByteRange[0 10 20 99999999]", b"%PDF-1.7 /ByteRange[0 1 3 4]/Contents<zz>"):
        assert signature(data)["state"] == UNKNOWN


# ── QR ──
def page_with(text, at=(200, 300)):
    page = np.full((1754, 1240, 3), 255, np.uint8)
    if text:
        q = cv2.QRCodeEncoder.create().encode(text)
        q = cv2.copyMakeBorder(q, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255) if q[0, 0] == 0 else q
        q = cv2.resize(q, None, fx=5, fy=5, interpolation=cv2.INTER_NEAREST)
        page[at[0]:at[0] + q.shape[0], at[1]:at[1] + q.shape[1]] = q[..., None]
    return page


def test_qr_address_is_shown_but_never_judged():
    r = qr([page_with(""), page_with("https://www.example.go.kr/check?id=1")])
    assert r["state"] == UNKNOWN and "https://www.example.go.kr/check?id=1" in str(r["lines"]) and "2쪽" in str(r["lines"])


def test_qr_without_an_address():
    assert "주소가 아니" in str(qr([page_with("hello")])["lines"]) and "hello" not in str(qr([page_with("hello")])["lines"])
    assert "찾지 못했어요" in str(qr([page_with("")])["lines"])
    assert "원본" in str(qr([])["lines"])


def stamp(d, text="Lee"):
    """눈에 보이는 두 번째 서명 도장(서명 칸)을 붙인다."""
    page, look, box = d[0], d.get_new_xref(), d.get_new_xref()
    d.update_object(look, "<</Type/XObject/Subtype/Form/BBox[0 0 100 40]/Resources<<>>>>")
    d.update_stream(look, b"0 0 1 rg 0 0 100 40 re f")
    d.update_object(box, f"<</Type/Annot/Subtype/Widget/FT/Sig/T({text})/F 4/Rect[300 100 400 140]/AP<</N {look} 0 R>>>>")
    d.xref_set_key(page.xref, "Annots", f"[{box} 0 R]")
    d.xref_set_key(d.pdf_catalog(), "AcroForm", f"<</Fields[{box} 0 R]/SigFlags 3>>")


def test_a_second_visible_signature_stamp_is_left_to_the_person(signed, tmp_path, signer):
    stamped = add(tmp_path / "b.pdf", signed, stamp)
    r = signature(sign(stamped, signer))
    assert r["state"] == UNKNOWN and "도장" in r["lines"][0]
    assert signature(add(tmp_path / "c.pdf", stamped, lambda d: d[0].insert_text((70, 300), "amount: 9,000")))["state"] == WARN


def test_repeated_field_names_are_not_paired_across_rows():
    """경력이 두 줄이면 어느 입사일과 어느 퇴사일이 한 줄인지 모른다: 다른 줄끼리 견줘 멀쩡한 문서를 의심하지 않는다."""
    jobs = [f("입사일", "2010-01-01"), f("퇴사일", "2012-01-01"), f("입사일", "2013-01-01")]
    assert date_order(jobs, "경력증명서")["state"] == UNKNOWN
    people = [f("생년월일", "1990-01-02"), f("주민등록번호", "900102-1******"), f("생년월일", "1985-03-04")]
    assert rrn_birth(people)["state"] == UNKNOWN
