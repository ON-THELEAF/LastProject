"""확인 화면용 쪽 이미지(base64). 옛 판별 화면 HTML(render_view)은 2026-12-02에 지웠다."""
import base64
import io
import json
from pathlib import Path


# ============================================================================
# 결과 보기: 결과·확정 JSON → 인터넷 없이 여는 HTML 한 장(쪽 이미지 + 읽은 위치 + 칸 표 + 클릭 판별·내려받기)
# ============================================================================

def image_payload(img, width=900):
    """쪽 이미지 → {"src": base64 JPEG(가로 width), "w", "h"(원래 크기)}."""
    buf = io.BytesIO()
    img.convert("RGB").resize((width, round(img.height * width / img.width))).save(buf, "JPEG", quality=80)
    return {"src": base64.b64encode(buf.getvalue()).decode(), "w": img.width, "h": img.height}


def page_images(doc, width=900):
    """쪽 이미지(읽을 때와 같은 보정)를 base64 JPEG로. 상자는 브라우저가 원래 크기 비율로 그린다. 원본이 없으면 빈 목록."""
    files = doc.get("files") or []
    if not files or not all(Path(p).exists() for p in files):
        return []
    out = []
    if doc.get("route") == ["docx"]:
        return []
    routes = doc.get("route") or []
    for i, pg in enumerate(load_pages(files)):
        if doc.get("deskew") and (routes[i] if i < len(routes) else "ocr") == "ocr":     # PDF 안 글자로 읽은 쪽은 보정하지 않았다
            pg = preprocess(pg)[0]
        out.append(image_payload(pg, width))
    return out


# 함수 안에서만 쓰는 다른 기능의 이름: 맨 아래에서 불러온다(서로 부르는 기능끼리 순환해도 됨)
from Fuc.read_pipeline.read_pipeline import load_pages  # noqa: E402,F401
from Fuc.read_pipeline.preprocess import preprocess  # noqa: E402,F401
