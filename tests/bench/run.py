"""합성 30건(+처음 보는 양식 3건) 측정: 자동 확정인데 틀린 칸, 확인 필요 사유(두 번째 판독 / 페이지 대조), 경로별 1건 평균 시간.
통과 기준(2026-12-02 사용자 결정): 자동 확정인데 틀림 0 · A경로 문서 1건 평균 12초 이하.
사용: python tests/bench/run.py [출력 폴더=tests/bench/out]   (GPU, 약 10분)"""
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "Fuc"), str(ROOT / "SERVER"), str(HERE)]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "out"

import offline  # noqa: E402

BASE = next(p for p in [ROOT, *ROOT.parents] if (p / "models").is_dir())     # 작업 트리에는 models\가 없다
assert not offline.missing_models(BASE / "models"), "models\\ 에 모델이 없음"
offline.setup_offline(BASE)
import os  # noqa: E402

import make_docs  # noqa: E402

truth, _ = make_docs.write_all(OUT)
os.environ["BD_CUSTOM"] = str(OUT / "forms.json")      # 등록 양식 = 수료증·매매계약서(칸 상자 있음)
import bridgedocs as bd  # noqa: E402

FMTS = (".pdf", "_scan.png")   # DOCX는 읽기에서 뺐다(결정 53)
model, proc = bd.load("Qwen/Qwen3-VL-4B-Instruct", "bfloat16")
ocr = bd.make_ocr()
bd.process_document([OUT / "cert1.pdf"], model, proc, ocr)       # 준비 운동(첫 호출 지연은 빼고 잰다)
rows, docs = [], []
for stem in [*truth, "trip"]:
    for suf in FMTS:
        t = time.time()
        r = bd.process_document([OUT / f"{stem}{suf}"], model, proc, ocr)
        sec = round(time.time() - t, 1)
        paths = {f["path"] for f in r["fields"]}
        kind = "A" if paths == {"A"} and suf != ".docx" else "DOCX" if suf == ".docx" and stem != "trip" else "B"
        docs.append({"doc": stem, "fmt": suf, "sec": sec, "kind": kind, "doc_name": r.get("doc_name"), "error": r.get("error")})
        gt = truth.get(stem, {}).get("fields", {})
        for f in r["fields"]:
            spec = {"label": f["label"], "kind": f["kind"]}
            want = gt.get(f["label"])
            ok = None if want is None else bd.norm(f["kind"], bd.clean(f["kind"], f["value"], spec)) == bd.norm(f["kind"], bd.clean(f["kind"], want, spec))
            rows.append({"doc": stem, "fmt": suf, "label": f["label"], "path": f["path"], "value": f["value"], "truth": want,
                         "ok": ok, "status": f["status"], "reason": f["reason"], "checks": f["checks"], "candidates": f["candidates"]})
        print(stem, suf, sec, kind, r.get("doc_name"), r["summary"], flush=True)
(OUT / "result.json").write_text(json.dumps({"rows": rows, "docs": docs}, ensure_ascii=False, indent=1), encoding="utf-8")

# ── 표 ──
print("\n| 형식 | 칸 | 맞게 읽음 | 자동 확정인데 틀림 | 확인 필요 | └ 두 번째 판독 때문 | └ 페이지 대조 때문 | A칸 / B칸 |")
print("|---|---|---|---|---|---|---|---|")
for suf in FMTS:
    rs = [x for x in rows if x["fmt"] == suf and x["truth"] is not None]
    rev = [x for x in rs if x["status"] == "review"]
    print(f"| {suf.strip('._')} | {len(rs)} | {sum(x['ok'] for x in rs)} | {sum(x['status'] == 'auto' and not x['ok'] for x in rs)} | {len(rev)} "
          f"| {sum(x['checks']['second'] is False for x in rev)} | {sum(x['checks']['page'] is False for x in rev)} "
          f"| {sum(x['path'] == 'A' for x in rs)} / {sum(x['path'] == 'B' for x in rs)} |")
sec = defaultdict(list)
for d in docs:
    sec[d["kind"]].append(d["sec"])
print("\n| 문서 | 건수 | 1건 평균(초) |\n|---|---|---|")
for k, label in (("A", "A경로(PDF·스캔, 모든 칸 상자)"), ("DOCX", "등록 양식 DOCX(Qwen 글자 읽기)"), ("B", "B경로(처음 보는 양식)")):
    if sec[k]:
        print(f"| {label} | {len(sec[k])} | {sum(sec[k]) / len(sec[k]):.1f} |")
bad = [x for x in rows if x["status"] == "auto" and x["ok"] is False]
for x in bad:
    print("자동 확정인데 틀림:", x["doc"], x["fmt"], x["label"], "값", x["value"], "정답", x["truth"], x["path"])
a = sec["A"]
print("\n통과" if not bad and a and sum(a) / len(a) <= 12 else "\n통과 못 함")
