"""FastAPI 서빙. 이미지와 OCR 텍스트는 메모리에서만 처리하고, 로그에는 유형·개수·지연만 남긴다.

    uvicorn pixelclean.server.app:app --port 8000
"""
from __future__ import annotations

import io
import logging
import os
import time
from collections import Counter
from contextlib import asynccontextmanager

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image

from pixelclean.blocks.backmap import spans_to_boxes
from pixelclean.blocks.merge import merge_lines
from pixelclean.detect.pipeline import detect
from pixelclean.eval.metrics import percentile
from pixelclean.ocr.engine import load_engine, run_ocr
from pixelclean.schema import DetectResponse, LatencyMs, Mode, Preset

log = logging.getLogger("pixelclean")
MAX_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 40_000_000
state: dict = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not logging.getLogger().handlers:  # uvicorn은 자기 로거만 설정한다 → 유형·개수·지연 로그가 보이게
        logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s %(message)s")
    # OCR과 판별기를 프로세스에 상주시켜 콜드스타트를 없앤다
    state["ocr"] = load_engine(os.environ.get("PIXELCLEAN_OCR", "auto"))
    state["stage1"] = None
    model_dir = os.environ.get("PIXELCLEAN_STAGE1_MODEL")
    if model_dir and os.path.isdir(model_dir):
        from pixelclean.detect.model.infer import load_stage1
        state["stage1"] = load_stage1(model_dir)
    warm = np.full((64, 256, 3), 255, dtype=np.uint8)
    run_ocr(state["ocr"], warm)
    # 후보가 실제로 생기는 텍스트로 데워야 Stage 2(LightGBM 로드)까지 상주한다 — "warmup" 한 단어로는 첫 요청이 5초 걸렸다
    from pixelclean.data.synth.fakes import Fakes
    detect([f"GITHUB_TOKEN={Fakes(0).github_pat()}\nDB_PASS={Fakes(0).password()}"], mode="full", stage1=state["stage1"])
    log.info("ready ocr=%s stage1=%s", state["ocr"].name, bool(state["stage1"]))
    yield
    state.clear()


app = FastAPI(title="PixelClean", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_methods=["POST", "GET"], allow_headers=["*"],
                   allow_origins=os.environ.get("PIXELCLEAN_CORS", "http://localhost:5173").split(","))


def _decode(data: bytes) -> np.ndarray:
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "이미지가 너무 큽니다 (최대 15MB)")
    try:
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > MAX_PIXELS:
            raise HTTPException(413, "이미지 해상도가 너무 큽니다")
        return np.asarray(img.convert("RGB"))
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "이미지를 읽을 수 없습니다")


def analyze(image: np.ndarray, mode: Mode, preset: Preset) -> DetectResponse:
    t0 = time.perf_counter()
    lines = run_ocr(state["ocr"], image)
    t1 = time.perf_counter()
    blocks = merge_lines(lines)
    spans = detect(blocks, mode=mode, preset=preset, stage1=state["stage1"])
    size = (image.shape[1], image.shape[0])
    boxes = spans_to_boxes(blocks, spans, size)
    t2 = time.perf_counter()
    latency = LatencyMs(ocr=round((t1 - t0) * 1e3, 1), detect=round((t2 - t1) * 1e3, 1),
                        total=round((t2 - t0) * 1e3, 1))
    # 무저장 원칙: 텍스트·좌표·이미지는 로그에 남기지 않는다
    log.info("detect mode=%s preset=%s types=%s n=%d ocr_ms=%.0f detect_ms=%.0f total_ms=%.0f", mode, preset,
             dict(Counter(b.type for b in boxes)), len(boxes), latency.ocr, latency.detect, latency.total)
    from pixelclean.detect.filter import model_version
    return DetectResponse(boxes=boxes, latency_ms=latency, image_size=size, model_version=model_version())


@app.get("/health")
def health() -> dict:
    from pixelclean.detect.filter import model_version
    from pixelclean.detect.pipeline import default_scope
    return {"ok": True, "ocr": state["ocr"].name, "stage1": bool(state["stage1"]), "model_version": model_version(),
            "scope": default_scope()}


@app.post("/detect", response_model=DetectResponse)
def detect_endpoint(image: UploadFile = File(...), preset: Preset = Form("balanced"),
                    mode: Mode = Form("full")) -> DetectResponse:
    # sync 핸들러: OCR이 CPU를 오래 잡으므로 이벤트 루프 대신 스레드풀에서 돈다
    return analyze(_decode(image.file.read()), mode, preset)


@app.post("/eval/batch")
def eval_batch(images: list[UploadFile] = File(...), preset: Preset = Form("balanced"),
               mode: Mode = Form("full")) -> dict:
    """평가셋 배치 실행용. 파일명별 박스와 지연 p50/p95를 돌려준다(서버에는 아무것도 저장하지 않는다)."""
    results, totals = {}, []
    for f in images:
        r = analyze(_decode(f.file.read()), mode, preset)
        results[f.filename] = r.model_dump()
        totals.append(r.latency_ms.total)
    return {"mode": mode, "preset": preset, "results": results,
            "latency_ms": {"p50": percentile(totals, 0.5), "p95": percentile(totals, 0.95)}}
