"""PDF 전자서명 검사 측정(결정 155의 통과 기준). 시험용 열쇠로 진짜 서명 도구(pyHanko)를 써서 서명한 PDF를 만들고 제품의 검사로 잰다.
pyHanko는 시험 파일을 만들 때만 쓴다. 제품의 패키지 목록(SERVER/requirements*.txt)에는 넣지 않고 따로 된 폴더에 설치한다:
  py -3.11 -m venv %USERPROFILE%\\.venvs\\bridgedocs-dev  →  pip install -r tests/bench/requirements-dev.txt
사용: (bridgedocs-dev) python tests/bench/signed_pdf.py make <서명할 PDF들이 있는 폴더>   →   (bridgedocs) python tests/bench/signed_pdf.py check
기준: 멀쩡한 문서를 잘못 의심 100장에 2장 이하, 고친 문서는 종류마다 5장 중 4장 이상 찾기."""
import datetime
import io
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pymupdf

HERE = Path(__file__).resolve().parent
OUT = HERE / "out" / "signed"
GOOD, BAD = 50, 5      # 종류마다 몇 장


def signer(name):
    """시험용 열쇠와 스스로 서명한 인증서. 파일로 남기지 않는다."""
    from asn1crypto import keys
    from asn1crypto import x509 as ax
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from pyhanko.sign import signers
    from pyhanko_certvalidator.registry import SimpleCertificateStore
    key, who = rsa.generate_private_key(65537, 2048), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    now = datetime.datetime(2026, 1, 1)
    cert = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(key.public_key()).serial_number(1).not_valid_before(now)
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.KeyUsage(True, True, *[False] * 7), critical=True).sign(key, hashes.SHA256()))
    der = serialization.Encoding.DER
    return signers.SimpleSigner(signing_cert=ax.Certificate.load(cert.public_bytes(der)), cert_registry=SimpleCertificateStore(),
                                signing_key=keys.PrivateKeyInfo.load(key.private_bytes(der, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())))


def sign(data, who, n, seen, pades):
    """n번째 서명을 덧붙인다. seen: 1쪽에 보이는 도장을 찍는지."""
    from pyhanko import stamp
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers
    meta = signers.PdfSignatureMetadata(field_name=f"Sig{n}", subfilter=fields.SigSeedSubFilter.PADES if pades else fields.SigSeedSubFilter.ADOBE_PKCS7_DETACHED)
    spec = fields.SigFieldSpec(f"Sig{n}", box=(320, 40 + 70 * n, 520, 95 + 70 * n) if seen else None)
    tool = signers.PdfSigner(meta, signer=who, stamp_style=stamp.TextStampStyle(stamp_text="Signed by %(signer)s\n%(ts)s"), new_field_spec=spec)
    return tool.sign_pdf(IncrementalPdfFileWriter(io.BytesIO(data), strict=False)).getvalue()


def dss(data, who):
    """서명 뒤에 유효성 자료(인증서 목록)를 덧붙인다. 공공기관 PDF에 흔한 멀쩡한 덧붙임."""
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation.dss import DocumentSecurityStore
    out = io.BytesIO(data)
    found = PdfFileReader(io.BytesIO(data), strict=False).embedded_signatures[-1]
    DocumentSecurityStore.add_dss(out, found.pkcs7_content, certs=[who.signing_cert])
    return out.getvalue()


def edit(data, change):
    """서명한 파일을 열어 고치고, 서명을 지우지 않게 덧붙이는 방식으로 저장한다."""
    path = OUT / "_고치는 중.pdf"
    path.write_bytes(data)
    with pymupdf.open(path) as doc:
        change(doc)
        doc.saveIncr()
    out = path.read_bytes()
    path.unlink()
    return out


def cover(doc):
    """글자 한 줄을 흰 칸으로 덮고 다른 글자를 쓴다."""
    page = doc[0]
    line = next((w for w in page.get_text("words") if len(w[4]) > 2), (100, 100, 200, 115))
    page.draw_rect(line[:4], color=(1, 1, 1), fill=(1, 1, 1))
    page.insert_text((line[0], line[3] - 2), "9,000,000", fontsize=10)


EDITS = {"글자를 덧붙임": lambda d: d[0].insert_text((90, 300), "amount: 9,000,000", fontsize=11),
         "덮고 다시 씀": cover,
         "메모 글상자를 붙임": lambda d: d[0].add_freetext_annot((90, 320, 300, 345), "amount: 9,000,000", fontsize=11),
         "쪽을 더함": lambda d: d.new_page(),
         "쪽을 지움": lambda d: d.delete_page(len(d) - 1)}


def make(folder):
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.pdf"):
        old.unlink()
    a, b, n, skipped = signer("Test Signer A"), signer("Test Signer B"), 0, []
    for path in sorted(Path(folder).rglob("*.pdf")):
        if n == GOOD:
            break
        data = path.read_bytes()
        try:
            one = sign(data, a, 1, n % 2 == 0, n % 4 < 2)
            two = sign(one, b, 2, n % 2 == 0, n % 4 < 2)
            files = {"멀쩡_서명 1개": one, "멀쩡_두 번째 서명": two, "멀쩡_유효성 자료를 덧붙임": dss(one, a)}
            pages = len(pymupdf.open(stream=data))
        except Exception as err:      # 서명 도구가 못 여는 PDF는 넘어가고 수를 적는다
            skipped.append((path.name, type(err).__name__, str(err)[:80]))
            continue
        if n < BAD:
            files |= {f"고침_{k}": edit(one, f) for k, f in EDITS.items() if k != "쪽을 지움"}
            files["고침_두 서명 사이에 글자를 덧붙임"] = sign(edit(one, EDITS["글자를 덧붙임"]), b, 2, True, True)
            files["고침_두 번째 서명 뒤에 글자를 덧붙임"] = edit(two, EDITS["글자를 덧붙임"])
        if pages > 1 and len(list(OUT.glob("고침_쪽을 지움*"))) < BAD:
            files["고침_쪽을 지움"] = edit(one, EDITS["쪽을 지움"])
        for kind, out in files.items():
            (OUT / f"{kind}_{n:02}.pdf").write_bytes(out)
        n += 1
    print("서명한 서식", n, "· 서명하지 못한 서식", len(skipped), skipped)


def check():
    sys.path[:0] = [str(HERE.parents[1] / "SERVER")]
    from doc_checks import WARN, signature
    count, odd = defaultdict(Counter), []
    for path in sorted(OUT.glob("*.pdf")):
        kind = path.stem.rsplit("_", 1)[0]
        r = signature(path.read_bytes())
        count[kind][r["state"]] += 1
        if (r["state"] == WARN) == kind.startswith("멀쩡"):
            odd.append((path.name, r["state"], r["lines"]))
    for kind, c in count.items():
        print(kind, dict(c))
    good = [c for k, c in count.items() if k.startswith("멀쩡")]
    print("멀쩡한 문서를 잘못 의심", sum(c[WARN] for c in good), "/", sum(sum(c.values()) for c in good))
    print("기준과 다른 것", len(odd), *odd[:12], sep="\n  ")


if __name__ == "__main__":
    make(sys.argv[2]) if sys.argv[1] == "make" else check()
