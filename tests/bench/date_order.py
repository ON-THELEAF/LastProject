"""날짜 순서 검사 측정(결정 155의 통과 기준): 견줄 날짜 짝이 있는 합성 문서 105장(10종 × 10장 멀쩡, 5장 고침)을 진짜 엔진으로 읽고 검사한다.
모두 지어낸 값이다. 기준: 멀쩡한 문서를 잘못 의심 100장에 2장 이하, 고친 문서 5장 중 4장 이상 찾기.
사용: python tests/bench/date_order.py make|read   (read는 GPU, 약 15분. 중간에 멈추면 이어서 읽는다)"""
import datetime
import json
import os
import random
import sys
import time
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
import pymupdf

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "out" / "dates"
sys.path[:0] = [str(ROOT), str(ROOT / "Fuc"), str(ROOT / "SERVER")]
FONT = "C:/Windows/Fonts/malgun.ttf"
W, H = 595, 842

# (양식, [앞 날짜, 뒤 날짜] 짝들, 짝이 아닌 날짜, 짝 사이의 가장 긴 날 수)
FORMS = [
    ("근로계약서", [("계약 시작일", "계약 종료일")], ["작성일", "근로자 생년월일"], 730),
    ("경력증명서", [("경력1 입사일자", "경력1 퇴사일자"), ("경력2 입사일자", "경력2 퇴사일자")], ["생년월일"], 2000),
    ("졸업증명서", [("입학 연월일", "졸업 연월일")], ["발급일"], 1500),
    ("입퇴원확인서", [("입원일", "퇴원일")], ["발급일", "환자 생년월일"], 20),
    ("폐업사실증명", [("개업 연월일", "폐업일")], ["처리일"], 3000),
    ("강사 자격증", [("발급일", "만료일")], ["취득일"], 1095),
    ("재직증명서", [("신청일", "발급일")], ["입사일", "생년월일"], 5),
    ("보험가입확인서", [("보험 시작일", "보험 종료일"), ("접수일", "발급일")], ["가입자 생년월일"], 365),
    ("임대차계약서", [("임대차 개시일", "임대차 종료일")], ["계약일", "임차인 생년월일"], 730),
    ("교육이수확인서", [("교육 시작일", "교육 종료일")], ["발급일"], 30)]
STYLES = ("{0}년 {1}월 {2}일", "{0}. {1}. {2}.", "{0}-{1:02}-{2:02}", "{0}.{1:02}.{2:02}")
NAMES = ["김가람", "이나래", "박다온", "최라온", "정마루", "한바다", "오사랑", "서아름", "문자람", "장차오"]


def show(d, style):
    return STYLES[style].format(d.year, d.month, d.day)


def dates(form, rnd, i):
    """멀쩡한 문서의 날짜. 장마다 사이를 달리한다: 같은 날, 하루 차이, 해를 넘김, 그 밖."""
    _, pairs, others, longest = form
    out = {}
    for a, b in pairs:
        gap = {0: 0, 1: 1}.get(i, rnd.randint(1, longest))
        x = datetime.date(rnd.randint(2015, 2025), 12, 31) if i == 2 else datetime.date(2015, 1, 1) + datetime.timedelta(days=rnd.randint(0, 3900))
        out[a], out[b] = x, x + datetime.timedelta(days=gap)
    for o in others:
        out[o] = datetime.date(1960, 1, 1) + datetime.timedelta(days=rnd.randint(0, 15000)) if "생년월일" in o else datetime.date(2015, 1, 1) + datetime.timedelta(days=rnd.randint(0, 4300))
    return out


def draw(form, values, name, style, path, rnd):
    """칸이 있는 표 모양 문서 한 쪽 → 스캔처럼 조금 돌리고 흐린 그림. → 칸 상자."""
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    text = lambda x, y, t, size=11: page.insert_text((x, y), t, fontsize=size, fontfile=FONT, fontname="malgun")
    text(W / 2 - 11 * len(form[0]), 110, form[0], 22)
    rows, boxes = [("성명", name)] + [(k, show(v, style)) for k, v in values.items()], {}
    for n, (label, value) in enumerate(rows):
        y = 170 + 44 * n
        page.draw_rect((70, y, 220, y + 44)); page.draw_rect((220, y, 525, y + 44))
        text(80, y + 27, label); text(235, y + 27, value, 12)
        boxes[label] = {"page": 1, "x0": round(224 / W, 4), "y0": round((y + 4) / H, 4), "x1": round(521 / W, 4), "y1": round((y + 40) / H, 4)}
    text(90, 700, "위의 내용이 사실과 같음을 확인합니다."); text(330, 760, "가나다시험기관장", 14)
    pix = page.get_pixmap(dpi=150)
    im = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[..., :3]
    turn = cv2.getRotationMatrix2D((pix.w / 2, pix.h / 2), rnd.uniform(-1, 1), 1)
    im = cv2.GaussianBlur(cv2.warpAffine(im, turn, (pix.w, pix.h), borderValue=(255,) * 3), (3, 3), 0)
    noise = np.random.default_rng(rnd.randint(0, 10 ** 6)).normal(0, 6, im.shape)
    path.write_bytes(cv2.imencode(".png", np.clip(im + noise, 0, 255).astype(np.uint8))[1].tobytes())
    return boxes


def make():
    OUT.mkdir(parents=True, exist_ok=True)
    rnd, truth, forms = random.Random(20270102), {}, {}
    for f, form in enumerate(FORMS):
        for i in range(11 if f % 2 == 0 else 10):      # 11번째는 일부러 고친 것: 뒤의 날을 앞의 날보다 이르게 바꾼다
            values, bad = dates(form, rnd, i), i == 10
            if bad:
                a, b = form[1][-1]
                values[b] = values[a] - datetime.timedelta(days=(1, 9, 31, 200, 365)[f // 2])
            stem = f"{form[0].replace(' ', '')}_{'고침' if bad else f'{i + 1:02}'}"
            boxes = draw(form, values, NAMES[i % 10], (i + f) % 4, OUT / f"{stem}.png", rnd)
            truth[stem] = {"form": form[0], "bad": bad, "days": {k: v.isoformat() for k, v in values.items()}}
            forms[form[0]] = [{"label": k, "kind": "name" if k == "성명" else "date", "box": b} for k, b in boxes.items()]
    for name, data in (("truth", truth), ("forms", forms)):
        (OUT / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print("멀쩡", sum(not t["bad"] for t in truth.values()), "고침", sum(t["bad"] for t in truth.values()), "양식", len(forms))


def read():
    import offline
    offline.setup_offline(ROOT)
    os.environ["BD_CUSTOM"] = str(OUT / "forms.json")
    import bridgedocs as bd
    truth, keep = json.loads((OUT / "truth.json").read_bytes()), OUT / "read.json"
    got = json.loads(keep.read_bytes()) if keep.exists() else {}
    model, proc = bd.load("Qwen/Qwen3-VL-4B-Instruct", "bfloat16")
    ocr = bd.make_ocr()
    for stem in truth:
        if stem in got:
            continue
        t = time.time()
        r = bd.process_document([OUT / f"{stem}.png"], model, proc, ocr)
        got[stem] = {"doc_name": r.get("doc_name"), "sec": round(time.time() - t, 1), "fields": [{k: f[k] for k in ("label", "value", "status", "reason")} for f in r.get("fields") or []]}
        keep.write_text(json.dumps(got, ensure_ascii=False, indent=1), encoding="utf-8")
        print(stem, got[stem]["sec"], flush=True)
    report(truth, got)


def report(truth, got):
    from doc_checks import WARN, date_order
    for mode in ("읽은 그대로", "사람이 확인한 뒤"):
        count, wrong = Counter(), []
        for stem, t in truth.items():
            fields = got[stem]["fields"] if mode == "읽은 그대로" else [{"label": k, "value": v, "status": "confirmed"} for k, v in t["days"].items()]
            r = date_order(fields, got[stem]["doc_name"] if mode == "읽은 그대로" else t["form"])
            count["고침" if t["bad"] else "멀쩡", r["state"]] += 1
            if (r["state"] == WARN) != t["bad"]:
                wrong.append((stem, r["state"], r["lines"]))
        print(mode, dict(count), *wrong, sep="\n  ")
    n = [(s, f["label"]) for s, t in truth.items() for f in got[s]["fields"] if f["status"] == "auto" and f["label"] in t["days"] and f["value"] != t["days"][f["label"]]]
    print("자동 확정인데 틀린 날짜", len(n), n, "· 평균", round(sum(g["sec"] for g in got.values()) / len(got), 1), "초")


if __name__ == "__main__":
    {"make": make, "read": read}[sys.argv[1]]()
