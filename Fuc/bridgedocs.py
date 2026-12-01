"""BridgeDocs 읽기·검증 엔진.

서버(SERVER/service.py)가 `import bridgedocs as bd`로 이 엔진을 부른다.
명령줄 실행(`python bridgedocs.py run`, 결과보기.html)은 2026-12-02에 지웠다.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # 프로젝트 맨 위(Fuc·DB를 찾게)

import argparse
import base64
import difflib
import io
import json
import os
import random
import re
import sys
import tempfile
import time
import unicodedata
import zipfile
from datetime import date, timedelta
from pathlib import Path

# x86 CPU에서 paddle의 oneDNN 가속 경로가 "ConvertPirAttribute2RuntimeAttribute not support" 오류를 낸다(실측). 가속을 꺼서 우회한다.
os.environ.setdefault("PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT", "False")
os.environ.setdefault("FLAGS_use_mkldnn", "0")

# Windows: torch와 paddle이 이름이 같은 CUDA DLL(cuDNN·cuBLAS)을 따로 갖고 있어, paddle을 먼저 불러오면 torch가 깨진다(실측).
# torch를 먼저 불러오면 둘 다 동작한다(cuDNN은 torch와 같은 9.10으로 맞춤, 설치는 README 참고).
try:
    import torch  # noqa: F401
except ImportError:
    pass  # torch가 없는 환경(A경로만 쓸 때)은 순서 문제가 없다

import pymupdf  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

# 기능별 폴더(Fuc/…, DB/)의 이름을 모두 여기로 모은다: 다른 코드는 계속 `import bridgedocs as bd`로 쓴다.
# 불러오는 순서가 중요하다: 기능끼리 서로 부르므로, 모듈 맨 위에서 다른 기능을 쓰는 hallucination_check·make_doc보다
# 그 대상(scoring·read_pipeline)을 먼저 불러온다. 다른 코드는 이 파일(import bridgedocs)로만 엔진을 부른다.
import Fuc.scoring.scoring  # noqa: E402,F401
import Fuc.read_pipeline.read_pipeline  # noqa: E402,F401
from DB.storage import ROOT, custom_forms, custom_path, custom_types, delete_custom_type, forms_dir, save_custom_type, save_result  # noqa: E402,F401
from Fuc.docx_read.docx_read import DOCX_KEEP, DOCX_MAX_CHARS, WNS, _para_text, _run_text, _w, ask_text, docx_lines  # noqa: E402,F401
from Fuc.hallucination_check.hallucination_check import DATE_ANY, DATE_FORMS, EN_MON, OCR_DET, ZOOM_Q, _MON, any_dates, dates_in, format_ok, occurrences, share_sum_ok, spaced, squash, zoom_raw  # noqa: E402,F401
from Fuc.make_doc.make_doc import KIND_HINT, KV_LINE, SLOT, SLOT_PART, TXT_SEPS, WIN_RESERVED, read_table, read_text_any, read_txt_table, read_xlsx, template_slots  # noqa: E402,F401
from Fuc.path_a_ocr.path_a_ocr import HERE, lines_xy, make_ocr, ocr_items  # noqa: E402,F401
from Fuc.path_b_vlm.path_b_vlm import HERE, OCR_NOTE, ask, garbled, load, with_ocr  # noqa: E402,F401
from Fuc.pdf_text.pdf_text import PUA, TH, _dedupe, _join, _mark_flat, _mark_struck, _mark_watermark, _union_area, chars_of, diagnose_page, extract_text_layer, is_bad, is_hangul, is_pua, text_items, usable  # noqa: E402,F401
from Fuc.read_pipeline.preprocess import deskew_angle, preprocess, render  # noqa: E402,F401
from Fuc.read_pipeline.read_pipeline import Cancelled, read_fields, EXPORT_COLUMNS, JOINT_PRE, NEW_TYPE_Q, ROUTE_LABEL, STATUS_LABEL, SUPPORTED, TYPE_PRE, ask_doc_type, custom_fields, docx_body, group_documents, label_items, joint_answers, joint_question, load_pages, parse_joint, parse_json_obj, process_document, read_pages, resolve_ai_type, text_question, type_question  # noqa: E402,F401
from Fuc.scoring.scoring import is_org, strip_org_title, GRADE_DROP, NUM_RE, REFUSAL, SEAL_TAIL, SHARE_RE, _digits, clean, grade_key, norm, owners_text, parse_owners, person_key, strip_seal  # noqa: E402,F401
from Fuc.view.view import image_payload, page_images  # noqa: E402,F401
from Fuc.hallucination_check.verify import decide, zoom_second  # noqa: E402,F401
from Fuc.path_a_ocr.box_read import SECOND_SCALE, box_pixels, read_box  # noqa: E402,F401
