"""FastAPI 서빙. 이미지와 OCR 텍스트는 메모리에서만 처리하고, 로그에는 계약 8절의 허용 항목(유형·개수·지연 등)만 남긴다.

    python -m pixelclean.server                                                # 로컬 실행기(__main__.py): 127.0.0.1, 화면까지
    uvicorn pixelclean.server.app:app --port 8000 --no-access-log --ws none   # API를 직접 띄울 때

이 컴퓨터에서 온 요청만 받는다(guards.LocalOnly). 빌드된 검수 화면(frontend/dist)이 있으면 `/`에서 내주고,
API는 `/detect`와 `/api/detect` 둘 다로 받는다 — 개발 때(Vite 프록시)와 같은 경로를 쓰게.
uvicorn의 접속 기록(클라이언트 주소·요청 줄)과 웹소켓 핸드셰이크 줄(주소·경로·쿼리)은 앱이 import·기동 때 스스로 끈다(계약 8절).
"""
from __future__ import annotations

import logging
import os
import sys
import time
from collections import Counter
from contextlib import asynccontextmanager
from typing import Callable, get_args

import anyio
import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.formparsers import MultiPartParser
from starlette.staticfiles import StaticFiles

from pixelclean.blocks.merge import merge_lines
from pixelclean.config.presets import default_preset, preset_names
from pixelclean.detect.pipeline import detect
from pixelclean.eval.metrics import percentile
from pixelclean.ocr.engine import load_engine, run_ocr
from pixelclean.review import review_regions
from pixelclean.schema import (ALL_TYPES, CLASSES, PII_TYPES, DetectResponse, LatencyMs, Limits, MetaResponse, Mode,
                               Preset, ReviewRegion, TaxonomyClass)
from pixelclean.server import decode as decoding
from pixelclean.server.guards import ApiPrefix, BodyLimit, LocalOnly, allowed_origin
from pixelclean.server.span_ids import boxes_with_ids
from pixelclean.server.web import register_web_types, web_dir
from pixelclean.server.worker import Worker, WorkerCancelled, WorkerCrashed, WorkerTimeout, where

log = logging.getLogger("pixelclean")
MAX_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 40_000_000
MAX_BATCH_BYTES = 64 * 1024 * 1024   # /eval/batch 요청 하나 — 넘으면 나눠 보낸다
MULTIPART_SLACK = 64 * 1024          # multipart 경계·머리말·preset·mode 필드 몫
TOO_BIG = f"이미지가 너무 큽니다 (최대 {MAX_BYTES // (1024 * 1024)}MB)"
TOO_BIG_BATCH = f"한 번에 보낸 이미지가 너무 큽니다 (요청당 최대 {MAX_BATCH_BYTES // (1024 * 1024)}MB) — 나눠서 보내세요"
TOO_BIG_BODY = "요청 본문이 너무 큽니다"
FAILED = "분석 중 오류가 났습니다"
CANCELLED = "요청이 취소됐습니다"
DEFAULT_MODE: Mode = "full"
DEFAULT_PRESET: Preset = default_preset()   # presets.yaml의 default (계약 3절 — 프리셋의 유일한 출처)
# 기동 때 데우는 텍스트. 가짜 값을 런타임에 조립한다 — faker(synth 의존성) 없이 서버만 설치해도 뜨게
WARM_TEXT = "GITHUB_TOKEN=ghp_" + "a1B2" * 9 + "\nDB_PASS=" + "Qz7" + "kP3x" * 3
state: dict = {}

# 업로드를 디스크에 쓰지 않는다(무저장). Starlette는 1MB가 넘는 업로드 파일을 임시 파일로 옮긴다 — 문턱을 없애 메모리에만 두고,
# 메모리 상한은 BodyLimit(요청 본문)이 건다. 이름이 버전마다 다르다(1.x spool_max_size, 예전 max_file_size).
for _attr in ("spool_max_size", "max_file_size"):
    if hasattr(MultiPartParser, _attr):
        setattr(MultiPartParser, _attr, sys.maxsize)


def timeout_s() -> float:
    """요청 한 건의 분석 제한 시간(초). 0 이하면 제한 없이 서버 프로세스 안에서 돈다(테스트·디버깅).

    기본 30초: 글자가 빽빽한 4K 화면이 노트북 CPU에서 8~11초였다(2026-12-01). 목적은 느린 화면이 아니라 멈춤을 끊는 것이다.
    """
    return float(os.environ.get("PIXELCLEAN_TIMEOUT_S", "30"))


def _init_logging() -> None:
    if not logging.getLogger().handlers:  # uvicorn은 자기 로거만 설정한다 → 유형·개수·지연 로그가 보이게
        logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s %(message)s")


class _NoHandshakeLines(logging.Filter):
    """uvicorn.error에서 버리는 줄(계약 8절):
    - 웹소켓 핸드셰이크 줄(`<주소> - "WebSocket <경로?쿼리>" 403`). 이 앱에 웹소켓은 없는데, 웹소켓을 켠 채(--ws none 없이) 띄우면
      다른 사이트가 연 핸드셰이크를 막아도 주소와 그 사이트가 정한 경로·쿼리가 남았다.
    - INFO 아래(DEBUG·TRACE) 전부. --log-level debug면 웹소켓 라이브러리가 이 로거로 핸드셰이크 요청 줄(경로·쿼리)과 머리말
      전부(Host·Origin·Cookie — 이 컴퓨터의 다른 앱 쿠키도)를, trace면 uvicorn이 연결마다 주소를 남겼다."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno < logging.INFO:
            return False
        return not (isinstance(record.msg, str) and record.msg.startswith('%s - "WebSocket %s"'))


class _DropAll(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return False


_HANDSHAKE_LINES, _ACCESS_LINES = _NoHandshakeLines(), _DropAll()


def _quiet_uvicorn() -> None:
    """접속 기록(클라이언트 주소·요청 줄)과 웹소켓 핸드셰이크 줄을 끈다(계약 8절). 실행 옵션(--no-access-log, --ws none)에만 맡기면
    uvicorn을 직접 띄우거나 uvicorn.run()·IDE로 띄울 때 켜진 채였다. 로거에 거르개를 건다 — uvicorn의 로깅 설정(dictConfig)은
    로거를 다시 켜도(disabled=False) 거르개는 지우지 않으므로, uvicorn 명령(로깅 설정 → 앱 import)이든 uvicorn.run(앱 객체)
    (앱 import → 로깅 설정)이든, --lifespan off여도 남는다. import 때와 기동 때 둘 다 부른다(두 번 걸리지 않는다).
    uvicorn.asgi는 --log-level trace일 때만 쓰이는 로거로, 요청마다 연결한 쪽 주소·경로·쿼리를 남긴다 — 전부 버린다."""
    access = logging.getLogger("uvicorn.access")
    access.disabled = True
    for logger, kept_out in ((access, _ACCESS_LINES), (logging.getLogger("uvicorn.asgi"), _ACCESS_LINES),
                             (logging.getLogger("uvicorn.error"), _HANDSHAKE_LINES)):
        if kept_out not in logger.filters:
            logger.addFilter(kept_out)


_quiet_uvicorn()


def _warm_image() -> np.ndarray:
    """글자가 있는 작은 그림. 빈 그림은 검출만 돌고 인식 모델은 쉬어서, 첫 요청이 인식 모델 준비를 떠안았다."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (320, 64), "white")
    ImageDraw.Draw(img).text((10, 20), "PixelClean warmup 0123", font=ImageFont.load_default(), fill="black")
    return np.asarray(img)


def _load() -> dict:
    """OCR과 판별기를 프로세스에 상주시켜 콜드스타트를 없앤다. 시간 제한이 켜져 있으면 작업 프로세스에서, 아니면 서버 프로세스에서 한 번 돈다."""
    _init_logging()
    state["ocr"] = load_engine()
    state["stage1"] = None
    model_dir = os.environ.get("PIXELCLEAN_STAGE1_MODEL")
    if model_dir and os.path.isdir(model_dir):
        from pixelclean.detect.model.infer import load_stage1
        state["stage1"] = load_stage1(model_dir)
    if not run_ocr(state["ocr"], _warm_image()):
        log.warning("warmup read no text; the first request may be slow")
    # 후보가 실제로 생기는 텍스트로 데워야 Stage 2(LightGBM 로드)까지 상주한다 — "warmup" 한 단어로는 첫 요청이 5초 걸렸다
    detect([WARM_TEXT], mode=DEFAULT_MODE, preset=DEFAULT_PRESET, stage1=state["stage1"])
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
    _quiet_uvicorn()   # uvicorn.run(앱 객체)이면 import 뒤의 로깅 설정이 접속 기록을 다시 켠다 — 여기서 다시 끈다
    _require_stage2()
    limit = timeout_s()
    if limit > 0:
        state["worker"] = Worker(_load, _handle, limit)
        state["info"] = state["worker"].start()
    else:
        state["info"] = _load()
    state["timeout_s"] = limit if limit > 0 else 0
    info = state["info"]
    log.info("ready ocr=%s stage1=%s model_version=%s scope=%s timeout_s=%s", info["ocr"], info["stage1"],
             info["model_version"], info["scope"], state["timeout_s"])
    yield
    if state.get("worker"):
        # 이벤트 루프에서 잠금을 기다리지 않는다(worker.py의 잠금 규칙) — 자기 몫의 스레드에서 끝낸다(스레드풀이 차 있어도)
        await anyio.to_thread.run_sync(state["worker"].close, limiter=anyio.CapacityLimiter(1))
    state.clear()


def _body_limit(path: str) -> tuple[int, str]:
    """POST 본문 상한(BodyLimit, /api를 뗀 라우트 경로 기준). 파일 하나의 정확한 상한(MAX_BYTES)은 핸들러가 다시 본다.
    다른 POST 경로는 본문을 쓰지 않으니 작게 — 경로가 어긋나도(설정·미들웨어 순서) 상한이 아예 없어지지는 않게.
    끝의 `/`는 뗀다 — `/detect/`가 작은 상한에 걸려 '본문이 너무 크다'(413)가 됐다(Starlette는 307로 /detect에 보낸다)."""
    path = path.rstrip("/") or "/"
    if path == "/detect":
        return MAX_BYTES + MULTIPART_SLACK, TOO_BIG
    if path == "/eval/batch":
        return MAX_BATCH_BYTES, TOO_BIG_BATCH
    return MULTIPART_SLACK, TOO_BIG_BODY


class _SameOriginCheckCors(CORSMiddleware):
    """출처 판단을 LocalOnly와 같은 함수(guards.allowed_origin — 요청 때 환경 변수를 읽고, 적힌 값·받은 값을 둘 다 브라우저 꼴로
    맞춘다) 하나로 한다(allow_origins·allow_origin_regex는 주지 않는다 — Starlette는 이 함수로만 판단한다). 따로 판단하면 어긋났다:
    적힌 값만 소문자로 맞추던 때는 LocalOnly가 넘긴 Origin(적힌 대로의 `http://MyPC:8000`)의 사전 확인에 계약의 403 JSON이 아닌
    400 글자 응답이 나갔다. 응답의 Access-Control-Allow-Origin은 받은 값 그대로다(브라우저는 자기가 보낸 값과 비교한다)."""

    def is_allowed_origin(self, origin: str) -> bool:
        return allowed_origin(origin)


app = FastAPI(title="PixelClean", lifespan=lifespan)
# add_middleware는 바깥쪽에 쌓는다 — 요청은 LocalOnly → CORS → ApiPrefix → BodyLimit → 라우트 순서로 지난다.
# LocalOnly가 맨 바깥이다: CORS가 바깥이면 CORS 사전 확인(OPTIONS)에는 CORS가 먼저 답해, 다른 기기·DNS 리바인딩 Host에도
# 200(허용 목록·출처 확인), 다른 출처에는 JSON이 아닌 400이 나갔다(계약 2절의 403이 아니라).
app.add_middleware(BodyLimit, limit_for=_body_limit)
app.add_middleware(ApiPrefix)
app.add_middleware(_SameOriginCheckCors, allow_methods=["POST", "GET"], allow_headers=["*"])
app.add_middleware(LocalOnly)


@app.exception_handler(RequestValidationError)
async def _invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI 기본 422는 받은 값(input)을 응답에 되돌려 준다. 위치·종류·문구만 남긴다."""
    detail = [{"loc": list(e.get("loc", ())), "msg": str(e.get("msg", "")), "type": str(e.get("type", ""))}
              for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": detail})


def analyze(image: np.ndarray, mode: Mode, preset: Preset) -> DetectResponse:
    t0 = time.perf_counter()
    lines = run_ocr(state["ocr"], image)
    t1 = time.perf_counter()
    blocks = merge_lines(lines)
    spans = detect(blocks, mode=mode, preset=preset, stage1=state["stage1"])
    size = (image.shape[1], image.shape[0])
    boxes = boxes_with_ids(blocks, spans, size)
    t2 = time.perf_counter()
    latency = LatencyMs(ocr=round((t1 - t0) * 1e3, 1), detect=round((t2 - t1) * 1e3, 1),
                        total=round((t2 - t0) * 1e3, 1))
    # 무저장 원칙: 텍스트·좌표·이미지는 로그에 남기지 않는다
    review = [ReviewRegion(box=b) for b in review_regions(lines)]
    log.info("detect mode=%s preset=%s types=%s n=%d review=%d ocr_ms=%.0f detect_ms=%.0f total_ms=%.0f", mode, preset,
             dict(Counter(b.type for b in boxes)), len(boxes), len(review), latency.ocr, latency.detect, latency.total)
    from pixelclean.detect.filter import model_version
    return DetectResponse(boxes=boxes, latency_ms=latency, image_size=size, model_version=model_version(), review=review)


def _analyze_bytes(data: bytes, mode: Mode, preset: Preset) -> DetectResponse:
    try:
        image = decoding.decode(data, MAX_PIXELS)
    except decoding.Rejected as e:
        raise HTTPException(e.status, e.detail) from None
    return analyze(image, mode, preset)


def _handle(req: tuple[bytes, Mode, Preset]) -> tuple[int, object]:
    """작업 프로세스 쪽 한 건. HTTPException은 프로세스 경계를 못 넘으니 (상태 코드, 내용)으로 바꿔 보낸다."""
    data, mode, preset = req
    try:
        return 200, _analyze_bytes(data, mode, preset).model_dump()
    except HTTPException as e:
        return e.status_code, e.detail


def run(data: bytes, mode: Mode, preset: Preset, cancelled: Callable[[], bool] | None = None) -> DetectResponse:
    if len(data) > MAX_BYTES:  # 파이프로 보내기 전에 거른다
        raise HTTPException(413, TOO_BIG)
    worker = state.get("worker")
    if worker is None:
        try:
            return _analyze_bytes(data, mode, preset)
        except HTTPException:
            raise
        except Exception as e:
            # 무저장 원칙: 예외 메시지·traceback에는 OCR 글자가 섞일 수 있어 종류와 위치만 남긴다(작업 프로세스와 같게)
            log.error("analyze failed kind=%s", where(e))
            raise HTTPException(500, FAILED) from None
    try:
        status, body = worker.call((data, mode, preset), cancelled=cancelled)
    except WorkerCancelled:
        log.info("detect cancelled before start")
        raise HTTPException(499, CANCELLED) from None
    except WorkerTimeout:
        # 무저장 원칙: 무엇을 처리하다 멈췄는지는 남기지 않는다 — 제한 시간만
        log.warning("timeout limit_s=%.0f worker %s", worker.timeout_s,
                    "restarted" if worker.alive() else "not restarted")   # 서버가 끝나는 중이면 새로 띄우지 않는다
        raise HTTPException(504, f"분석이 {worker.timeout_s:.0f}초 안에 끝나지 않았습니다 — 화면을 잘라서 다시 시도해 주세요") from None
    except WorkerCrashed as e:
        log.error("worker failed kind=%s", e)
        raise HTTPException(500, FAILED) from None
    if status != 200:
        raise HTTPException(status, body)
    return DetectResponse.model_validate(body)


_RUN_FINISHED = getattr(anyio, "RunFinishedError", ())   # anyio 4.x 뒤쪽 — 예전 anyio에는 없다(그때는 아래 Exception으로)


def _gone(request: Request) -> Callable[[], bool]:
    """요청한 쪽이 연결을 끊었는가 — 스레드풀에서 이벤트 루프에 물어본다.

    이벤트 루프가 이미 끝났으면(두 번째 Ctrl+C로 강제 종료) 끊긴 것이다 — 결과를 받을 쪽이 없다. 예전에는 '알 수 없음'으로 보고
    대기열의 분석을 하나씩 다 돌린 뒤에야 프로세스가 끝났다. 그 밖에 확인할 수 없으면(루프 밖에서 부름) 끊기지 않은 것으로 본다."""
    def cancelled() -> bool:
        try:
            return anyio.from_thread.run(request.is_disconnected)
        except _RUN_FINISHED:
            return True
        except Exception:
            return False
    return cancelled


def emitted_types(scope: str) -> list[str]:
    """이 범위에서 낼 수 있는 박스 타입. detect.pipeline의 정책과 같다: mvp면 개인정보 타입을 내지 않는다(룰북 v3.8.1 7절)."""
    return [t for t in ALL_TYPES if not (scope == "mvp" and t in PII_TYPES)]


@app.get("/health")
async def health() -> dict:
    """ok: 분석을 받을 수 있는가(작업 프로세스가 살아 있음). async — 앞 분석이 길어도 바로 답한다."""
    worker = state.get("worker")
    body = {"ok": worker.alive() if worker is not None else True, **state["info"], "timeout_s": state["timeout_s"]}
    if worker is not None:
        body["restarts"] = worker.restarts
    return body


@app.get("/meta", response_model=MetaResponse)
async def meta() -> MetaResponse:
    info = state["info"]
    return MetaResponse(model_version=info["model_version"], scope=info["scope"], types=emitted_types(info["scope"]),
                        formats=[f"image/{f.lower()}" for f in decoding.FORMATS],
                        limits=Limits(max_upload_bytes=MAX_BYTES, max_pixels=MAX_PIXELS),
                        presets=preset_names(), default_preset=DEFAULT_PRESET,
                        modes=list(get_args(Mode)), default_mode=DEFAULT_MODE,
                        taxonomy=[TaxonomyClass(**c) for c in CLASSES])


@app.post("/detect", response_model=DetectResponse)
def detect_endpoint(request: Request, image: UploadFile = File(...), preset: Preset = Form(DEFAULT_PRESET),
                    mode: Mode = Form(DEFAULT_MODE)) -> DetectResponse:
    # sync 핸들러: OCR이 CPU를 오래 잡으므로 이벤트 루프 대신 스레드풀에서 돈다
    return run(image.file.read(), mode, preset, cancelled=_gone(request))


@app.post("/eval/batch")
def eval_batch(images: list[UploadFile] = File(...), preset: Preset = Form(DEFAULT_PRESET),
               mode: Mode = Form(DEFAULT_MODE)) -> dict:
    """평가셋 배치 실행용. 파일명별 박스와 지연 p50/p95를 돌려준다(서버에는 아무것도 저장하지 않는다).
    읽지 못한 파일은 배치 전체를 실패시키지 않고 `errors`에 따로 담는다."""
    names = [f.filename or "" for f in images]
    if len(set(names)) != len(names):
        raise HTTPException(400, "파일 이름이 겹칩니다 — 결과를 파일 이름으로 돌려주므로 서로 달라야 합니다")
    results, errors, totals = {}, {}, []
    for name, f in zip(names, images):
        try:
            r = run(f.file.read(), mode, preset)
        except HTTPException as e:
            errors[name] = {"status": e.status_code, "detail": e.detail}
            continue
        results[name] = r.model_dump()
        totals.append(r.latency_ms.total)
    return {"mode": mode, "preset": preset, "results": results, "errors": errors,
            "latency_ms": {"p50": percentile(totals, 0.5), "p95": percentile(totals, 0.95)}}


class _WebFiles(StaticFiles):
    """빌드된 검수 화면 파일. 찾을 수 없는 경로는 무엇이든 404다 — Windows는 파일 이름에 쓸 수 없는 글자(`<>:"|?*`)가 든 경로면
    os.stat이 FileNotFoundError가 아닌 OSError(WinError 123)를 내서 Starlette가 500을 냈고, uvicorn이 그 경로(요청한 쪽이 정한다 —
    다른 사이트의 <img>도)와 화면 폴더의 절대 경로(사용자 이름)를 traceback째 남겼다(계약 8절). ValueError(널 바이트, Windows의
    다른 드라이브 경로)는 Starlette 1.10이 이미 404로 답한다 — 버전에 기대지 않게 같이 받는다."""

    def lookup_path(self, path: str):
        try:
            return super().lookup_path(path)
        except (OSError, ValueError):
            return "", None


# 빌드된 검수 화면. 라우트를 다 정한 뒤 맨 끝에 붙인다 — API 경로가 먼저 맞는다
_web = web_dir()
if _web is not None:
    register_web_types()
    app.mount("/", _WebFiles(directory=_web, html=True), name="web")
