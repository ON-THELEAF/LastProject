"""OCR 후보 여러 개(FEAT-039): PaddleOCR 인식 모델의 시점별 확률에서 줄마다 상위 후보와 확률을 낸다.

ctc_candidates()는 kordoc(MIT License, Copyright (c) 2026 chrisryugj, https://github.com/chrisryugj/kordoc)
src/ocr/ctc-beam.ts 를 파이썬으로 옮긴 것이다(빔 폭·시점별 펼침 수·최소 확률 값은 그대로).
바꾼 것: 입력은 numpy (T, C) 배열, 사전은 PaddleX CTCLabelDecode.character(0번 = blank)를 그대로 쓴다.
후보는 직원이 고를 보기로만 쓰고 값을 자동으로 바꾸지 않는다."""
import math
import threading

import numpy as np

BEAM_WIDTH = 32          # 남기는 접두 수(후보 상한 5의 여섯 배 남짓)
FRAME_TOP_K = 8          # 시점마다 펼치는 글자 수(blank 제외, 확률 높은 순)
MIN_SYMBOL_PROB = 1e-4   # 이보다 낮은 글자는 펼치지 않는다
N_CANDIDATES = 5
_HOOK = threading.Lock()   # 인식 모델 후처리를 잠깐 바꾸므로 동시에 한 곳만
NEG = -math.inf


def _log_add(a, b):
    if a == NEG:
        return b
    if b == NEG:
        return a
    return max(a, b) + math.log1p(math.exp(-abs(a - b)))


def _log(p):
    return math.log(p) if p > 0 else NEG


def ctc_candidates(probs, character, n=N_CANDIDATES):
    """(T, C) 확률(또는 logit) → [(글, 확률)] 높은 순, 서로 다른 글 n개까지. 같은 글로 접히는 경로는 확률을 더한다."""
    probs = np.asarray(probs, dtype=np.float64)
    if n <= 0 or probs.ndim != 2 or len(probs) == 0:
        return []
    if probs.min() < 0 or probs.max() > 1.0001:      # softmax가 아니면 시점마다 정규화
        e = np.exp(probs - probs.max(axis=1, keepdims=True))
        probs = e / e.sum(axis=1, keepdims=True)
    beams = {(): (0.0, NEG)}         # 접두(글자 번호들) → (blank로 끝난 로그 확률, 글자로 끝난 로그 확률)
    for row in probs:
        order = np.argsort(row[1:])[::-1][:FRAME_TOP_K] + 1
        top = [int(c) for c in order if row[c] >= MIN_SYMBOL_PROB]
        blank = _log(row[0])
        nxt = {}
        for prefix, (pb, pnb) in beams.items():
            total = _log_add(pb, pnb)
            last = prefix[-1] if prefix else -1
            s = nxt.setdefault(prefix, [NEG, NEG])
            s[0] = _log_add(s[0], total + blank)
            if last > 0:        # 같은 글자가 이어지면 접두는 그대로
                s[1] = _log_add(s[1], pnb + _log(row[last]))
            for c in top:       # 같은 글자를 한 번 더 쓰려면 사이에 blank가 있어야 한다
                t = nxt.setdefault(prefix + (c,), [NEG, NEG])
                t[1] = _log_add(t[1], (pb if c == last else total) + _log(row[c]))
        beams = dict(sorted(nxt.items(), key=lambda kv: -_log_add(*kv[1]))[:BEAM_WIDTH])
    by_text = {}
    for prefix, (pb, pnb) in beams.items():
        text = "".join(character[c] for c in prefix if 0 < c < len(character)).strip()
        p = math.exp(_log_add(pb, pnb))
        if text and p > 0:
            by_text[text] = by_text.get(text, 0.0) + p
    return sorted(((t, min(1.0, p)) for t, p in by_text.items()), key=lambda x: -x[1])[:n]


def merge_candidates(cands, marks):
    """후보 글의 앞뒤 구분 기호를 값과 같은 규칙으로 떼고, 같아진 글은 확률을 더한다(':김하늘'과 '김하늘'은 같은 읽기)."""
    out = {}
    for text, p in cands:
        t = text.strip(marks)
        if t:
            out[t] = out.get(t, 0.0) + p
    return sorted(((t, min(1.0, p)) for t, p in out.items()), key=lambda x: -x[1])


def ocr_gap(cands):
    """1등 확률 − 2등 확률(후보가 하나면 1등 확률). 후보가 없으면 None."""
    if not cands:
        return None
    return cands[0][1] - (cands[1][1] if len(cands) > 1 else 0.0)


def alternatives(pieces):
    """조각마다 후보 목록 → 조각 하나만 2등 이하 후보로 바꾼 값들(띄어쓰기 하나로 이음). Qwen 값과 견줄 때 쓴다."""
    tops = [c[0][0] if c else "" for c in pieces]
    out = []
    for i, cands in enumerate(pieces):
        for text, _ in cands[1:]:
            v = " ".join(tops[:i] + [text] + tops[i + 1:]).strip()
            if v not in out:
                out.append(v)
    return out


def line_candidates(ocr, crops):
    """글자 조각 그림들(PIL, RGB) → 조각마다 [(글, 확률)]. 같은 인식 모델로 한 번 더 돌려 시점별 확률을 받는다.
    PaddleX 파일은 고치지 않고, 인식 후처리(CTCLabelDecode)를 잠깐 감싸 확률 배열만 가로챈다."""
    if not crops:
        return []
    rec = ocr.paddlex_pipeline._pipeline.text_rec_model
    post = rec.post_op
    got = []

    def hook(pred, **kw):
        got.extend(np.asarray(pred[0]))
        return post(pred, **kw)

    with _HOOK:
        rec.post_op = hook
        try:
            list(rec.predict([np.asarray(c.convert("RGB"))[:, :, ::-1] for c in crops]))     # PaddleX는 BGR
        finally:
            rec.post_op = post
    if len(got) != len(crops):      # 조각과 확률 배열이 1:1이 아니면 후보를 쓰지 않는다(엉뚱한 조각의 후보가 붙지 않게)
        return []
    return [ctc_candidates(p, post.character) for p in got]
