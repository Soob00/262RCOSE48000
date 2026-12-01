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
from pixelclean.review import review_regions
from pixelclean.schema import DetectResponse, LatencyMs, Mode, Preset, ReviewRegion
from pixelclean.server.worker import Worker, WorkerCrashed, WorkerTimeout

log = logging.getLogger("pixelclean")
MAX_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 40_000_000
TOO_BIG = "이미지가 너무 큽니다 (최대 15MB)"
state: dict = {}


def timeout_s() -> float:
    """요청 한 건의 분석 제한 시간(초). 0 이하면 제한 없이 서버 프로세스 안에서 돈다(테스트·디버깅).

    기본 30초: 글자가 빽빽한 4K 화면이 노트북 CPU에서 8~11초였다(2026-12-01). 목적은 느린 화면이 아니라 멈춤을 끊는 것이다.
    """
    return float(os.environ.get("PIXELCLEAN_TIMEOUT_S", "30"))


def _init_logging() -> None:
    if not logging.getLogger().handlers:  # uvicorn은 자기 로거만 설정한다 → 유형·개수·지연 로그가 보이게
        logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s %(message)s")


def _load() -> dict:
    """OCR과 판별기를 프로세스에 상주시켜 콜드스타트를 없앤다. 시간 제한이 켜져 있으면 작업 프로세스에서, 아니면 서버 프로세스에서 한 번 돈다."""
    _init_logging()
    state["ocr"] = load_engine()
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
    from pixelclean.detect.filter import model_version
    from pixelclean.detect.pipeline import default_scope
    return {"ocr": state["ocr"].name, "stage1": bool(state["stage1"]), "model_version": model_version(),
            "scope": default_scope()}


def _require_stage2() -> None:
    """판별기 없이는 뜨지 않는다. 없으면 휴리스틱으로 돌아 오탐이 몇 배로 늘어도 응답은 정상처럼 보인다 — 끝이 `+rules-only`인
    model_version 말고는 알 길이 없었다(v3.13을 다른 폴더에서 띄우면 레드팀 R1 오탐 2.2% → 14.3%). 일부러 판별기 없이 띄우려면
    PIXELCLEAN_ALLOW_NO_STAGE2=1 (2026-12-01)."""
    from pixelclean.detect.filter import DEFAULT_MODEL, stage2_loaded
    if not stage2_loaded() and os.environ.get("PIXELCLEAN_ALLOW_NO_STAGE2") != "1":
        raise RuntimeError(f"판별기 모델이 없다: {DEFAULT_MODEL} — PIXELCLEAN_STAGE2_MODEL로 경로를 주거나, "
                           "판별기 없이 띄우려면 PIXELCLEAN_ALLOW_NO_STAGE2=1")


@asynccontextmanager
async def lifespan(_: FastAPI):
    _init_logging()
    _require_stage2()
    limit = timeout_s()
    if limit > 0:
        state["worker"] = Worker(_load, _handle, limit)
        state["info"] = state["worker"].start()
    else:
        state["info"] = _load()
    log.info("ready ocr=%s stage1=%s timeout_s=%s", state["info"]["ocr"], state["info"]["stage1"], limit)
    yield
    if state.get("worker"):
        state["worker"].close()
    state.clear()


app = FastAPI(title="PixelClean", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_methods=["POST", "GET"], allow_headers=["*"],
                   allow_origins=os.environ.get("PIXELCLEAN_CORS", "http://localhost:5173").split(","))


def _decode(data: bytes) -> np.ndarray:
    if len(data) > MAX_BYTES:
        raise HTTPException(413, TOO_BIG)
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
    review = [ReviewRegion(box=b) for b in review_regions(lines)]
    log.info("detect mode=%s preset=%s types=%s n=%d review=%d ocr_ms=%.0f detect_ms=%.0f total_ms=%.0f", mode, preset,
             dict(Counter(b.type for b in boxes)), len(boxes), len(review), latency.ocr, latency.detect, latency.total)
    from pixelclean.detect.filter import model_version
    return DetectResponse(boxes=boxes, latency_ms=latency, image_size=size, model_version=model_version(), review=review)


def _handle(req: tuple[bytes, Mode, Preset]) -> tuple[int, object]:
    """작업 프로세스 쪽 한 건. HTTPException은 프로세스 경계를 못 넘으니 (상태 코드, 내용)으로 바꿔 보낸다."""
    data, mode, preset = req
    try:
        return 200, analyze(_decode(data), mode, preset).model_dump()
    except HTTPException as e:
        return e.status_code, e.detail


def run(data: bytes, mode: Mode, preset: Preset) -> DetectResponse:
    worker = state.get("worker")
    if worker is None:
        return analyze(_decode(data), mode, preset)
    if len(data) > MAX_BYTES:  # 파이프로 보내기 전에 거른다
        raise HTTPException(413, TOO_BIG)
    try:
        status, body = worker.call((data, mode, preset))
    except WorkerTimeout:
        # 무저장 원칙: 무엇을 처리하다 멈췄는지는 남기지 않는다 — 크기와 제한 시간만
        log.warning("timeout limit_s=%.0f bytes=%d worker restarted", worker.timeout_s, len(data))
        raise HTTPException(504, f"분석이 {worker.timeout_s:.0f}초 안에 끝나지 않았습니다")
    except WorkerCrashed as e:
        log.error("worker failed kind=%s", e)
        raise HTTPException(500, "분석 중 오류가 났습니다")
    if status != 200:
        raise HTTPException(status, body)
    return DetectResponse.model_validate(body)


@app.get("/health")
def health() -> dict:
    return {"ok": True, **state["info"], "timeout_s": timeout_s()}


@app.post("/detect", response_model=DetectResponse)
def detect_endpoint(image: UploadFile = File(...), preset: Preset = Form("balanced"),
                    mode: Mode = Form("full")) -> DetectResponse:
    # sync 핸들러: OCR이 CPU를 오래 잡으므로 이벤트 루프 대신 스레드풀에서 돈다
    return run(image.file.read(), mode, preset)


@app.post("/eval/batch")
def eval_batch(images: list[UploadFile] = File(...), preset: Preset = Form("balanced"),
               mode: Mode = Form("full")) -> dict:
    """평가셋 배치 실행용. 파일명별 박스와 지연 p50/p95를 돌려준다(서버에는 아무것도 저장하지 않는다)."""
    results, totals = {}, []
    for f in images:
        r = run(f.file.read(), mode, preset)
        results[f.filename] = r.model_dump()
        totals.append(r.latency_ms.total)
    return {"mode": mode, "preset": preset, "results": results,
            "latency_ms": {"p50": percentile(totals, 0.5), "p95": percentile(totals, 0.95)}}
