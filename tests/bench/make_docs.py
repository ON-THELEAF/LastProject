"""합성 문서(개인정보 없음): 수료증 5 · 매매계약서 5 · 출장 신청서 1(처음 보는 양식, 정답 없음) × PDF·PNG(스캔 대신)·DOCX.
정답은 truth.json, 등록 양식(칸 종류 + 칸 상자)은 forms.json으로 같이 만든다.
칸 상자 = 관리자가 그렸다고 보고, 5건의 값 자리를 모두 덮는 상자(쪽 크기 대비 비율).
사용: python tests/bench/make_docs.py <출력 폴더>"""
import json
import sys
import zipfile
from pathlib import Path

import pymupdf

FONT = "C:/Windows/Fonts/malgun.ttf"
W, H = 595, 842
PAD = 3

CERT = [("김하늘", "데이터 분석 실무 과정", "92점", "한빛직업능력개발원", "2026-10-31", "제 2026-0417 호"),
        ("박지호", "웹 개발 기초 과정", "88점", "서울디지털교육원", "2026-07-15", "제 2026-1123 호"),
        ("최유진", "회계 실무 과정", "95점", "대한회계교육센터", "2026-05-29", "제 2026-0058 호"),
        ("정민서", "사무 자동화 과정", "79점", "누리평생교육원", "2026-03-20", "제 2026-0702 호"),
        ("한도윤", "물류 관리 과정", "90점", "미래물류교육원", "2026-08-14", "제 2026-0931 호")]
SALE = [("박서준", "이수민", "320,000,000", "32,000,000", "2026-12-20", "2026-12-20"),
        ("김도현", "오지은", "185,000,000", "18,500,000", "2027-01-15", "2027-01-16"),
        ("이재원", "송하린", "560,000,000", "56,000,000", "2027-02-28", "2027-03-02"),
        ("문서윤", "배준호", "97,500,000", "9,750,000", "2026-12-30", "2026-12-31"),
        ("장예린", "권태양", "243,000,000", "24,300,000", "2027-01-10", "2027-01-10")]
TRIP = ["출장 신청서", "", "신청자: 정다은 (총무팀)", "출장지: 부산광역시 해운대구",
        "출장 기간: 2026년 12월 3일 ~ 2026년 12월 5일", "출장 목적: 협력 기관 업무 협의",
        "예상 경비: 450,000원", "", "신청일: 2026년 11월 28일", "결재: 팀장 최민호"]


def ko(d):
    y, m, dd = d.split("-")
    return f"{int(y)}년 {int(m)}월 {int(dd)}일"


def cert_doc(name, course, score, org, done, no):
    lines = ["수 료 증", "", f"성명: {name}", f"과정명: {course}", f"수료일: {ko(done)}", f"성적: {score}",
             f"증명서 번호: {no}", "", "위 사람은 본 기관이 실시한 위 과정을 수료하였으므로 이 증서를 수여합니다.", "",
             "발급일: 2026년 11월 20일", "", f"{org}장"]
    # (칸, 종류, 정답, 줄 번호, 페이지에서 찾을 글자)
    fields = [("성명", "name", name, 2, name), ("과정명", "text", course, 3, course), ("수료일", "date", done, 4, ko(done)),
              ("성적", "grade", score, 5, score), ("증명서 번호", "text", no, 6, no), ("발급기관", "person", org, 12, org + "장")]
    return lines, fields


def sale_doc(s, b, price, down, bal, hand):
    lines = ["부동산 매매계약서", "", f"매도인(갑): {s}   매수인(을): {b}",
             f"제1조 매매대금 금 {price}원정 (₩{price})", f"계약금 금 {down}원정은 계약 시에 지급하고 영수함.",
             f"잔금은 {ko(bal)}에 지급한다.", f"제2조 매도인은 부동산을 {ko(hand)} 매수인에게 인도한다.",
             "", "2026년 11월 10일", f"매도인 {s} (인)   매수인 {b} (인)"]
    fields = [("매도인", "name", s, 2, s), ("매수인", "name", b, 2, b), ("매매대금", "amount", price, 3, price),
              ("계약금", "amount", down, 4, down), ("잔금일", "date", bal, 5, ko(bal)), ("인도일", "date", hand, 6, ko(hand))]
    return lines, fields


def baseline(i):
    """make_pdf가 i번째 줄을 쓰는 높이."""
    return 90 if i == 0 else 90 + 34 + 24 * (i - 1)


def make_pdf(lines, path):
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    for i, t in enumerate(lines):
        if t:
            page.insert_text((70, baseline(i)), t, fontsize=20 if i == 0 else 11, fontfile=FONT, fontname="malgun")
    doc.save(path)


def make_png(pdf, path):
    pymupdf.open(pdf)[0].get_pixmap(dpi=150).save(path)   # 글자 레이어 없는 이미지 = 스캔본 대신


def make_docx(lines, path):
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{t}</w:t></w:r></w:p>' for t in lines)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:document {ns}><w:body>{body}</w:body></w:document>')


def value_rect(pdf, line, text):
    """그 줄 안에서 글자 text가 있는 자리(같은 값이 다른 줄에도 있을 수 있어 줄로 좁힌다)."""
    y = baseline(line)
    hits = pymupdf.open(pdf)[0].search_for(text, clip=pymupdf.Rect(0, y - 16, W, y + 6))
    assert hits, f"{pdf.name}: {line}번째 줄에서 '{text}'를 못 찾음"
    return hits[0]


def write_all(out):
    out.mkdir(parents=True, exist_ok=True)
    truth, boxes, kinds = {}, {}, {}
    for prefix, rows, build, form in (("cert", CERT, cert_doc, "수료증"), ("sale", SALE, sale_doc, "부동산 매매계약서")):
        for i, row in enumerate(rows, 1):
            lines, fields = build(*row)
            pdf = out / f"{prefix}{i}.pdf"
            make_pdf(lines, pdf); make_png(pdf, out / f"{prefix}{i}_scan.png"); make_docx(lines, out / f"{prefix}{i}.docx")
            truth[f"{prefix}{i}"] = {"form": form, "fields": {lab: v for lab, _, v, _, _ in fields}}
            for lab, kind, _, line, text in fields:
                r = value_rect(pdf, line, text)
                u = boxes.setdefault(form, {}).get(lab)
                boxes[form][lab] = r if u is None else u | r      # 5건을 모두 덮는 상자
                kinds.setdefault(form, {})[lab] = kind
    pdf = out / "trip.pdf"
    make_pdf(TRIP, pdf); make_png(pdf, out / "trip_scan.png"); make_docx(TRIP, out / "trip.docx")
    forms = {form: [{"label": lab, "kind": kinds[form][lab],
                     "box": {"page": 1, "x0": round((r.x0 - PAD) / W, 4), "y0": round((r.y0 - PAD) / H, 4),
                             "x1": round((r.x1 + PAD) / W, 4), "y1": round((r.y1 + PAD) / H, 4)}}
                    for lab, r in labs.items()] for form, labs in boxes.items()}
    (out / "truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "forms.json").write_text(json.dumps(forms, ensure_ascii=False, indent=1), encoding="utf-8")
    return truth, forms


if __name__ == "__main__":
    t, f = write_all(Path(sys.argv[1]))
    print("문서", len(t) * 3 + 3, "건, 등록 양식", list(f))
