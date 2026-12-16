"""/detect 계약과 무저장 원칙. OCR은 고정 라인을 돌려주는 스텁(server_stub.py)으로 바꿔 모델 다운로드 없이 돈다."""
import asyncio
import importlib
import io
import logging
import mimetypes
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path
from typing import get_args

import anyio
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from starlette.websockets import WebSocketDisconnect

import server_stub
from pixelclean.config.presets import default_preset, preset_names
from pixelclean.schema import CLASSES, PII_TYPES, SCHEMA_VERSION, DetectResponse, Mode, Preset, TextLine
from pixelclean.server import app as server
from pixelclean.server import worker as worker_module
from pixelclean.server.decode import UNREADABLE
from pixelclean.server.guards import NOT_LOCAL, cors_origins, host_name
from pixelclean.server.worker import WorkerCancelled, WorkerCrashed, WorkerTimeout

PAT, PHONE, LINES, StubOcr = server_stub.PAT, server_stub.PHONE, server_stub.LINES, server_stub.StubOcr
ROOT = Path(__file__).resolve().parents[1]
LOCAL = "http://localhost"   # TestClient 기본 Host(testserver)는 이 컴퓨터 밖 주소로 보고 막는다
PEER = ("127.0.0.1", 50000)  # 연결한 쪽 주소도 이 컴퓨터여야 한다 — TestClient 기본("testclient")은 IP가 아니라 막힌다
TOP_KEYS = {"schema_version", "model_version", "boxes", "latency_ms", "image_size", "review"}
BOX_KEYS = {"id", "span_id", "type", "confidence", "box", "source", "masked_by_default", "reason"}
# 계약 8절의 로그 허용 항목(key=value의 key). 값에 이미지·OCR 글자·파일명이 들어가는 항목은 없다
ALLOWED_LOG_KEYS = {"ocr", "stage1", "model_version", "scope", "timeout_s",                 # 기동
                    "mode", "preset", "types", "n", "review", "ocr_ms", "detect_ms", "total_ms",  # 요청 한 건
                    "limit_s", "kind", "reason"}                                             # 시간 초과·오류·차단


def local(app=None, peer=PEER) -> TestClient:
    return TestClient(server.app if app is None else app, base_url=LOCAL, client=peer)


@pytest.fixture(autouse=True)
def _hang_guard_and_stop_flag(pytestconfig):
    """멈춘 테스트는 traceback을 찍고 끝낸다(server_stub.hang_guard). 서버 종료 표시(request_stop)는 테스트마다 지운다."""
    with server_stub.hang_guard(pytestconfig):
        yield
    worker_module._stop.clear()
    worker_module._force.clear()


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(server, "load_engine", lambda name="auto": StubOcr())
    monkeypatch.setenv("PIXELCLEAN_SCOPE", "all")   # 개인정보(전화번호)까지 계약을 확인한다 — 기본 mvp 범위는 test_policy.py
    monkeypatch.setenv("PIXELCLEAN_TIMEOUT_S", "0")  # 서버 프로세스 안에서 돈다 — 작업 프로세스 모드는 아래 따로
    with local() as c:
        yield c


def png(size=(800, 120)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, "PNG")
    return buf.getvalue()


def upload(name="s.png", data=None) -> dict:
    return {"image": (name, png() if data is None else data, "image/png")}


def assert_wire(body: dict) -> None:
    """프론트(api.ts)가 받는 JSON 모양 그대로인지. 모델로 다시 읽으면 빠진 필드를 기본값으로 메워 버려 못 잡는다."""
    assert set(body) == TOP_KEYS and body["schema_version"] == SCHEMA_VERSION
    assert set(body["latency_ms"]) == {"ocr", "detect", "total"}
    assert len(body["image_size"]) == 2 and all(isinstance(v, int) for v in body["image_size"])
    for i, b in enumerate(body["boxes"]):
        assert set(b) == BOX_KEYS and b["id"] == f"b{i}" and re.fullmatch(r"s\d+", b["span_id"])
        assert len(b["box"]) == 4 and b["source"] in ("rule", "model", "both")
    for r in body["review"]:
        assert set(r) == {"box", "reason"}


def test_detect_contract(client):
    r = client.post("/detect", files=upload(), data={"mode": "rules"})
    assert r.status_code == 200
    assert_wire(r.json())
    body = DetectResponse.model_validate(r.json())
    assert sorted(b.type for b in body.boxes) == ["phone", "token"]
    assert len({b.span_id for b in body.boxes}) == 2   # 값 둘 = 묶음 둘
    assert body.image_size == (800, 120)
    for b in body.boxes:
        x, y, w, h = b.box
        assert 0 <= x and x + w <= 800 and 0 <= y and y + h <= 120 and b.masked_by_default
    assert body.latency_ms.total >= body.latency_ms.detect >= 0


def test_logs_use_only_allowlisted_fields_and_never_the_content(client, monkeypatch, caplog):
    name = f"INVOICE-{PAT}.png"   # 파일명도 남기면 안 된다(계약 8절)
    with caplog.at_level(logging.INFO), caplog.at_level(logging.DEBUG, logger="pixelclean"):
        client.post("/detect", files=upload(name))                                     # 200
        client.post("/detect", files=upload(name, b"not an image"))                    # 400
        client.post("/detect", files=upload(name), headers={"origin": "https://evil.example"})   # 403
        client.post("/detect", files=upload(name), headers={"host": "attacker.example"})        # 403
        monkeypatch.setitem(server.state, "worker", StubWorker(WorkerTimeout()))
        client.post("/detect", files=upload(name))                                     # 504
        monkeypatch.setitem(server.state, "worker", StubWorker(WorkerCrashed("ValueError x.py:1")))
        client.post("/detect", files=upload(name))                                     # 500
        monkeypatch.setitem(server.state, "worker", StubWorker(WorkerCancelled()))
        client.post("/detect", files=upload(name))                                     # 499
    ours = [rec.getMessage() for rec in caplog.records if rec.name.startswith("pixelclean")]
    assert any("n=2" in m and "total_ms" in m for m in ours)
    assert {k for m in ours for k in re.findall(r"(\w+)=", m)} <= ALLOWED_LOG_KEYS
    logged = " ".join(rec.getMessage() for rec in caplog.records)
    assert PAT not in logged and PHONE not in logged and "담당자" not in logged and "INVOICE" not in logged
    assert "evil" not in logged and "attacker" not in logged   # 막은 Host·Origin 값도 남기지 않는다


def test_startup_log_is_allowlisted_and_the_access_log_is_off(monkeypatch, caplog):
    """접속 기록(클라이언트 주소·요청 줄)은 실행 옵션과 상관없이 앱이 기동할 때 끈다 — uvicorn을 직접 띄워도."""
    monkeypatch.setattr(server, "load_engine", lambda name="auto": StubOcr())
    monkeypatch.setenv("PIXELCLEAN_TIMEOUT_S", "0")
    monkeypatch.setattr(logging.getLogger("uvicorn.access"), "disabled", False)
    with caplog.at_level(logging.DEBUG, logger="pixelclean"):
        with local():
            pass
    ready = [rec.getMessage() for rec in caplog.records if rec.getMessage().startswith("ready ")]
    assert ready and set(re.findall(r"(\w+)=", ready[0])) <= ALLOWED_LOG_KEYS
    assert logging.getLogger("uvicorn.access").disabled is True


def test_bad_inputs(client):
    r = client.post("/detect", files=upload("x.png", b"not an image"))
    assert r.status_code == 400 and r.json()["detail"] == UNREADABLE
    r = client.post("/detect", files=upload(), data={"preset": "paranoid"})
    assert r.status_code == 422


def test_validation_errors_do_not_echo_the_input(client):
    """FastAPI 기본 422는 받은 값을 되돌려 준다 — 위치·종류·문구만."""
    r = client.post("/detect", files=upload(), data={"preset": f"paranoid-{PAT}"})
    assert r.status_code == 422 and PAT not in r.text
    assert all(set(e) == {"loc", "msg", "type"} for e in r.json()["detail"])


@pytest.mark.parametrize("fmt", ["GIF", "BMP", "TIFF"])
def test_only_png_jpeg_webp_are_decoded(client, fmt):
    buf = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(buf, fmt)
    r = client.post("/detect", files=upload("x", buf.getvalue()))
    assert r.status_code == 400 and r.json()["detail"] == UNREADABLE


def test_eps_never_reaches_ghostscript(client, monkeypatch):
    """EPS 디코더는 업로드를 임시 파일로 쓰고 Ghostscript를 돌린다(무저장 위반) — 형식 목록에서 막는다."""
    import subprocess
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("Ghostscript가 돌았다"))
    eps = b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\nshowpage\n"
    assert client.post("/detect", files=upload("x.eps", eps)).status_code == 400


def test_a_decompression_bomb_is_413(client):
    """머리말만 커다란 PNG. Pillow 자체 상한(DecompressionBombError)도 400이 아니라 해상도 문제로 답한다."""
    from test_decode import png_header_only
    for size in ((7000, 7000), (20000, 20000)):   # 서버 상한(4천만 픽셀) / Pillow 상한(약 1.8억 픽셀)을 넘는다
        r = client.post("/detect", files=upload("x.png", png_header_only(*size)))
        assert r.status_code == 413 and "해상도" in r.json()["detail"]


class StubWorker:
    timeout_s = 20.0
    restarts = 0

    def __init__(self, outcome):
        self.outcome = outcome

    def call(self, req, cancelled=None):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome

    def alive(self):
        return True

    def close(self):
        pass


@pytest.mark.parametrize("outcome, status", [
    (WorkerTimeout(), 504),                      # 제한 시간 초과
    (WorkerCrashed("ValueError x.py:1"), 500),   # 작업 프로세스가 죽었거나 예외
    (WorkerCancelled(), 499),                    # 차례를 기다리는 사이 요청한 쪽이 끊었다 — 돌리지 않았다
    ((400, "이미지를 읽을 수 없습니다"), 400),    # 작업 프로세스가 돌려준 입력 오류는 그대로
])
def test_worker_outcomes_map_to_http_status(client, monkeypatch, caplog, outcome, status):
    monkeypatch.setitem(server.state, "worker", StubWorker(outcome))
    with caplog.at_level(logging.DEBUG):
        r = client.post("/detect", files=upload())
    assert r.status_code == status and isinstance(r.json()["detail"], str)
    assert PAT not in " ".join(rec.getMessage() for rec in caplog.records)
    if status == 504:   # 계약 2절: 잘라서 다시 시도하라고 안내한다 — 프론트는 detail을 그대로 보여 준다
        assert "20초" in r.json()["detail"] and "잘라서" in r.json()["detail"]
    if status == 499:
        assert r.json()["detail"] == server.CANCELLED and "detect cancelled before start" in caplog.text


def test_the_timeout_log_says_whether_a_new_worker_came_up(client, monkeypatch, caplog):
    """시간 초과 로그가 새 작업 프로세스를 띄웠는지 맞게 말한다 — 서버가 끝나는 중이면 띄우지 않는다(예전에는 늘 restarted)."""
    for up, said in ((True, "worker restarted"), (False, "worker not restarted")):
        stub = StubWorker(WorkerTimeout())
        stub.alive = lambda up=up: up
        monkeypatch.setitem(server.state, "worker", stub)
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="pixelclean"):
            assert client.post("/detect", files=upload()).status_code == 504
        assert said in caplog.text and ("not restarted" in caplog.text) == (not up)


def test_detect_passes_a_disconnect_check_and_both_endpoints_use_the_yaml_default(client, monkeypatch):
    """/detect는 대기열에서 끊긴 요청을 건너뛰도록 확인 함수를 넘긴다(연결돼 있으면 False). preset을 안 보내면 presets.yaml의 default."""
    seen, real = [], server.run

    def spy(data, mode, preset, cancelled=None):
        seen.append((preset, mode, None if cancelled is None else cancelled()))   # 요청 스레드 안에서 부른다
        return real(data, mode, preset, cancelled)
    monkeypatch.setattr(server, "run", spy)
    assert client.post("/detect", files=upload()).status_code == 200
    assert client.post("/eval/batch", files=[("images", ("a.png", png(), "image/png"))]).status_code == 200
    assert seen == [(default_preset(), "full", False), (default_preset(), "full", None)]


def test_the_disconnect_check_asks_the_event_loop():
    """스레드풀(동기 핸들러)에서 이벤트 루프의 request.is_disconnected()를 묻는다."""
    class Gone:
        async def is_disconnected(self):
            return True

    async def main():
        return await anyio.to_thread.run_sync(server._gone(Gone()))
    assert anyio.run(main) is True
    assert server._gone(Gone())() is False   # 루프 밖(확인할 수 없음)이면 끊기지 않은 것으로 본다


def test_the_disconnect_check_says_gone_once_the_event_loop_has_finished():
    """강제 종료(두 번째 Ctrl+C)로 이벤트 루프가 먼저 끝나면 결과를 받을 쪽이 없다 — 대기열의 분석을 돌리지 않게 '끊김'으로 본다.
    예전에는 '알 수 없음'(False)이라 남은 분석을 하나씩 다 돌린 뒤에야 프로세스가 끝났다."""
    class Connected:
        async def is_disconnected(self):
            return False
    check, release, waiting, seen = server._gone(Connected()), threading.Event(), threading.Event(), []

    def queued():   # 스레드풀에서 차례를 기다리는 요청
        waiting.set()
        release.wait(10)
        seen.append(check())

    async def main():
        with anyio.CancelScope() as scope:
            async def leave_once_queued():   # 스레드가 일을 받은 뒤에 떠난다 — 받기 전에 떠나면 일이 아예 돌지 않는다
                while not waiting.is_set():
                    await anyio.sleep(0.01)
                scope.cancel()
            async with anyio.create_task_group() as tg:
                tg.start_soon(leave_once_queued)
                await anyio.to_thread.run_sync(queued, abandon_on_cancel=True)
    anyio.run(main)   # 루프가 끝났다 — 스레드는 아직 기다리는 중
    release.set()
    deadline = time.monotonic() + 10
    while not seen and time.monotonic() < deadline:
        time.sleep(0.02)
    assert seen == [True]


def test_an_analysis_error_in_process_reports_only_its_kind(client, monkeypatch, caplog):
    """시간 제한을 끈(서버 프로세스 안) 모드도 작업 프로세스처럼 예외 종류·위치만 남긴다. 예외 메시지에는 OCR 글자가 섞인다."""
    def broken(*a, **k):
        raise ValueError(f"could not parse {LINES[0]}")
    monkeypatch.setattr(server, "detect", broken)
    with caplog.at_level(logging.DEBUG):
        r = client.post("/detect", files=upload())
    assert r.status_code == 500 and r.json() == {"detail": server.FAILED}
    logged = " ".join(rec.getMessage() + str(rec.exc_info or "") for rec in caplog.records)
    assert "ValueError" in logged and PAT not in logged


def test_oversized_upload_is_rejected_before_reaching_the_worker(client, monkeypatch):
    monkeypatch.setitem(server.state, "worker", StubWorker(AssertionError("작업 프로세스까지 가면 안 된다")))
    monkeypatch.setattr(server, "MAX_BYTES", 10)
    r = client.post("/detect", files=upload())
    assert r.status_code == 413 and r.json()["detail"] == server.TOO_BIG


@pytest.mark.parametrize("path", ["/detect", "/api/detect"])   # 빌드된 화면은 /api/detect를 부른다
def test_an_oversized_body_is_refused_before_it_is_read(client, monkeypatch, path):
    """본문 상한(BodyLimit): Content-Length가 넘으면 읽지 않고, 없으면(청크 전송) 받으며 세다가 413."""
    monkeypatch.setattr(server, "MAX_BYTES", 10)
    monkeypatch.setattr(server, "run", lambda *a, **k: pytest.fail("핸들러까지 왔다"))
    body = b"x" * (server.MULTIPART_SLACK + 100)
    r = client.post(path, files=upload("s.png", body))
    assert r.status_code == 413 and r.json()["detail"] == server.TOO_BIG

    def chunks():
        for _ in range(4):
            yield b"y" * (server.MULTIPART_SLACK // 2)
    r = client.post(path, content=chunks(), headers={"content-type": "multipart/form-data; boundary=zz"})
    assert r.status_code == 413 and r.json()["detail"] == server.TOO_BIG


@pytest.mark.parametrize("path", ["/eval/batch", "/api/eval/batch"])
def test_a_batch_body_has_its_own_cap(client, monkeypatch, path):
    monkeypatch.setattr(server, "MAX_BATCH_BYTES", 1000)
    monkeypatch.setattr(server, "run", lambda *a, **k: pytest.fail("핸들러까지 왔다"))
    files = [("images", (f"{i}.png", b"z" * 600, "image/png")) for i in range(2)]
    r = client.post(path, files=files)
    assert r.status_code == 413 and r.json()["detail"] == server.TOO_BIG_BATCH


def test_other_post_paths_get_a_small_cap_not_none(client):
    """본문을 쓰지 않는 경로도 상한이 있다 — 경로가 어긋나도(root_path 등) 상한이 아예 사라지지 않게."""
    r = client.post("/nowhere", content=b"q" * (server.MULTIPART_SLACK + 1))
    assert r.status_code == 413 and r.json()["detail"] == server.TOO_BIG_BODY
    assert client.post("/nowhere", content=b"q").status_code in (404, 405)


def test_a_trailing_slash_keeps_the_upload_cap(client):
    """`/detect/`도 /detect의 상한을 쓴다 — 예전에는 작은 상한(64KB)에 걸려 보통 화면이 '본문이 너무 크다'(413)였다.
    본문을 다 받은 뒤의 답은 라우팅이 정한다: 빌드된 화면이 없으면 끝의 `/`를 떼라는 307, 있으면 `/`에 붙은 정적 파일이 405."""
    assert server._body_limit("/detect/") == server._body_limit("/detect")
    assert server._body_limit("/eval/batch/") == server._body_limit("/eval/batch")
    assert server._body_limit("/") == server._body_limit("/nowhere")
    buf = io.BytesIO()
    Image.fromarray(np.random.default_rng(1).integers(0, 256, (200, 400, 3), dtype=np.uint8)).save(buf, "PNG")
    assert len(buf.getvalue()) > server.MULTIPART_SLACK
    r = client.post("/api/detect/", files=upload("s.png", buf.getvalue()), follow_redirects=False)
    assert r.status_code == (405 if server.web_dir() else 307)


def test_large_uploads_stay_in_memory(client, monkeypatch):
    """1MB가 넘는 업로드도 임시 파일로 옮기지 않는다(무저장). Starlette 기본은 1MB부터 디스크에 쓴다."""
    def no_disk(*a, **k):
        raise AssertionError("업로드가 디스크로 갔다")
    monkeypatch.setattr(tempfile, "TemporaryFile", no_disk)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", no_disk)
    buf = io.BytesIO()
    Image.fromarray(np.random.default_rng(0).integers(0, 256, (700, 1100, 3), dtype=np.uint8)).save(buf, "PNG")
    assert len(buf.getvalue()) > 1024 * 1024
    assert client.post("/detect", files=upload("big.png", buf.getvalue())).status_code == 200


def test_health_reports_the_time_limit(client):
    body = client.get("/health").json()
    assert body["ok"] and body["ocr"] == "stub" and body["scope"] == "all" and body["timeout_s"] == 0


def test_meta_comes_from_the_single_sources(client):
    m = client.get("/meta").json()
    keys = ("id", "group", "tier", "masked_by_default", "label_ko", "color")
    assert m["schema_version"] == SCHEMA_VERSION and m["model_version"]
    assert m["taxonomy"] == [{k: c[k] for k in keys} for c in CLASSES]
    assert m["presets"] == preset_names() and m["default_preset"] == default_preset()
    assert m["modes"] == list(get_args(Mode)) and m["default_mode"] == "full"
    assert m["limits"] == {"max_upload_bytes": server.MAX_BYTES, "max_pixels": server.MAX_PIXELS}
    assert m["formats"] == ["image/png", "image/jpeg", "image/webp"] and m["feedback_enabled"] is False
    assert m["scope"] == "all" and m["types"] == [c["id"] for c in CLASSES]


def test_meta_under_the_mvp_scope_lists_no_personal_info_types(monkeypatch):
    """mvp 범위(기본)에서는 개인정보 박스가 나오지 않는다 — 프론트는 types에 없는 항목을 감춘다."""
    from pixelclean.detect.pipeline import detect
    monkeypatch.setattr(server, "load_engine", lambda name="auto": StubOcr())
    monkeypatch.setenv("PIXELCLEAN_TIMEOUT_S", "0")
    monkeypatch.delenv("PIXELCLEAN_SCOPE", raising=False)
    with local() as c:
        m = c.get("/meta").json()
        boxes = c.post("/detect", files=upload()).json()["boxes"]
    assert m["scope"] == "mvp" and not set(m["types"]) & set(PII_TYPES)
    assert {b["type"] for b in boxes} <= set(m["types"])
    assert {s.type for s in detect(["\n".join(LINES)], scope="mvp")} <= set(m["types"])   # 탐지기의 실제 정책과 같다


def test_presets_follow_presets_yaml():
    """프리셋의 유일한 출처는 presets.yaml(계약 3절). 서버 Literal과 기본값이 어긋나면 여기서 깨진다."""
    assert set(get_args(Preset)) == set(preset_names()) and server.DEFAULT_PRESET == default_preset()


def test_api_prefix_matches_the_vite_proxy(client):
    """빌드된 화면을 이 서버가 내줄 때도 프론트 코드(/api/detect) 그대로 — 개발 서버의 /api 떼기와 같은 규칙."""
    assert client.post("/api/detect", files=upload()).status_code == 200
    assert client.get("/api/health").json()["ok"] and client.get("/api/meta").status_code == 200


@pytest.mark.parametrize("headers", [
    {"host": "attacker.example:8000"},   # DNS 리바인딩
    {"origin": "https://evil.example"},  # 다른 사이트의 폼 전송 — 사전 확인 없이 온다
    {"origin": "null"},                  # 샌드박스 iframe·file:// 페이지
    {"origin": "http://localhost.evil.example"},          # 앞부분만 같은 출처 — 전체가 맞아야 한다
    {"origin": "http://127.0.0.1.evil.example:8000"},
])
def test_requests_from_outside_this_computer_are_refused_before_analysis(client, monkeypatch, headers):
    monkeypatch.setattr(server, "run", lambda *a, **k: pytest.fail("분석까지 갔다"))
    r = client.post("/detect", files=upload(), headers=headers)
    assert r.status_code == 403 and "PIXELCLEAN_CORS" in r.json()["detail"]
    assert client.get("/health", headers=headers).status_code == 403


def test_other_machines_are_refused_even_when_they_send_a_loopback_host(monkeypatch, caplog):
    """Host·Origin 검사는 브라우저만 막는다 — 다른 기기의 curl은 `Host: localhost`를 보낼 수 있다(0.0.0.0에 묶었을 때).
    PIXELCLEAN_ALLOWED_HOSTS로 일부러 열지 않았으면 연결한 쪽 주소도 이 컴퓨터여야 한다. 막히면 라우트까지 가지 않는다."""
    monkeypatch.setattr(server, "run", lambda *a, **k: pytest.fail("분석까지 갔다"))
    monkeypatch.delenv("PIXELCLEAN_ALLOWED_HOSTS", raising=False)
    for peer in (("192.168.0.77", 51515), ("203.0.113.9", 1), ("testclient", 50000)):
        with caplog.at_level(logging.INFO, logger="pixelclean"):
            r = local(peer=peer).post("/detect", files=upload())
        assert r.status_code == 403
    assert "blocked reason=client" in caplog.text and "192.168" not in caplog.text and "203.0" not in caplog.text
    for peer in (("::1", 1), ("::ffff:127.0.0.1", 1), ("127.0.0.2", 1)):
        assert local(peer=peer).get("/openapi.json").status_code == 200   # 루프백은 그대로 받는다
    monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", "192.168.0.10")   # 일부러 열면 주소는 보지 않는다(Host·Origin은 본다)
    lan = local(peer=("192.168.0.77", 51515))
    assert lan.get("/openapi.json", headers={"host": "192.168.0.10:8000"}).status_code == 200
    assert lan.get("/openapi.json", headers={"host": "evil.example"}).status_code == 403


def test_forwarded_headers_cannot_make_another_machine_look_local(monkeypatch, caplog):
    """uvicorn은 X-Forwarded-For로 연결한 쪽 주소를 바꾼다 — FORWARDED_ALLOW_IPS='*'(컨테이너에서 흔하다)면 다른 기기가
    `127.0.0.1`이라고 적기만 해도 주소 검사를 넘었다. 일부러 열지 않았으면 프록시 머리말이 붙은 요청은 받지 않는다
    (브라우저와 Vite 개발 프록시는 붙이지 않는다)."""
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    monkeypatch.setattr(server, "run", lambda *a, **k: pytest.fail("분석까지 갔다"))
    monkeypatch.delenv("PIXELCLEAN_ALLOWED_HOSTS", raising=False)
    lan = local(ProxyHeadersMiddleware(server.app, trusted_hosts="*"), peer=("192.168.0.77", 51515))
    with caplog.at_level(logging.INFO, logger="pixelclean"):
        for headers in ({"x-forwarded-for": "127.0.0.1"}, {"forwarded": "for=127.0.0.1"}, {"x-real-ip": "127.0.0.1"}):
            assert lan.post("/detect", files=upload(), headers=headers).status_code == 403
        assert local().get("/openapi.json", headers={"x-forwarded-for": "127.0.0.1"}).status_code == 403
    assert "blocked reason=client" in caplog.text and "192.168" not in caplog.text
    assert local().get("/openapi.json").status_code == 200
    monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", "192.168.0.10")   # 일부러 열었으면 주소처럼 보지 않는다
    assert lan.get("/openapi.json", headers={"host": "192.168.0.10", "x-forwarded-for": "10.0.0.1"}).status_code == 200


def test_allowed_hosts_ignore_case(client, monkeypatch):
    monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", "MyBox.Local")
    for host in ("mybox.local:8000", "MYBOX.LOCAL", "MyBox.Local:8000"):
        assert client.get("/health", headers={"host": host}).status_code == 200
    assert client.get("/health", headers={"host": "otherbox.local"}).status_code == 403


def test_allowed_origins_ignore_case_like_the_browser(client, monkeypatch):
    """브라우저는 Origin의 호스트를 소문자로 보낸다 — 컴퓨터 이름을 적힌 대로(`http://MyBox.Local:8000`) 넣으면 그 출처가 늘
    막혔다(화면의 분석 요청이 전부 403, reason=origin). 실행기의 안내도 그 꼴이었다. 받은 값도 같은 꼴로 맞춘다 — 적힌 값만
    맞추면(2026-12-05) 그 값을 그대로 보낸 요청(curl)이 403, 그 사전 확인은 계약의 403 JSON이 아닌 400 글자 응답이었다.
    사전 확인의 Access-Control-Allow-Origin은 받은 값 그대로다."""
    monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", "mybox.local")
    for listed in ("http://MyBox.Local:8000", "http://mybox.local:8000"):
        monkeypatch.setenv("PIXELCLEAN_CORS", listed)
        for origin in ("http://mybox.local:8000", "http://MyBox.Local:8000", "HTTP://MYBOX.LOCAL:8000"):   # 브라우저는 첫 꼴
            sent = {"host": "mybox.local:8000", "origin": origin}
            assert client.get("/health", headers=sent).status_code == 200, (listed, origin)
            assert client.post("/detect", files=upload(), headers=sent).status_code == 200, (listed, origin)
            pre = client.options("/detect", headers={**sent, "access-control-request-method": "POST"})
            assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == origin, (listed, origin)
    assert client.get("/health", headers={"host": "mybox.local", "origin": "http://other.local:8000"}).status_code == 403
    pre = client.options("/detect", headers={"host": "mybox.local", "origin": "http://other.local:8000",
                                             "access-control-request-method": "POST"})
    assert pre.status_code == 403 and pre.json()["detail"] == NOT_LOCAL


def test_default_ports_and_international_names_match_what_the_browser_sends(client, monkeypatch):
    """브라우저는 기본 포트(`:80`)를 Origin·Host에 쓰지 않고, 한글 같은 국제 도메인 이름은 punycode로 보낸다(Chrome 158 실측).
    예전에는 `http://mybox.local:80`·`사무실-PC.test`로 적으면 그 화면의 요청이 늘 막혔다(실행기도 그렇게 안내했다)."""
    monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", "mybox.local, 사무실-PC.test")
    monkeypatch.setenv("PIXELCLEAN_CORS", "http://mybox.local:80, http://사무실-PC.test:8000")
    for host, origin in (("mybox.local", "http://mybox.local"),
                         ("xn---pc-oc0nx2toqd.test:8000", "http://xn---pc-oc0nx2toqd.test:8000")):
        sent = {"host": host, "origin": origin}
        assert client.post("/detect", files=upload(), headers=sent).status_code == 200, origin
        pre = client.options("/detect", headers={**sent, "access-control-request-method": "POST"})
        assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == origin, origin
    assert client.get("/health", headers={"host": "mybox.local", "origin": "http://mybox.local:8000"}).status_code == 403


def test_the_handshake_filter_matches_the_installed_uvicorn():
    """거르개는 uvicorn의 핸드셰이크 줄 형식(`'%s - "WebSocket %s" …'`)에 기댄다 — 설치된 uvicorn의 형식이 바뀌면 여기서 알린다."""
    import uvicorn.protocols.websockets as ws
    lines = [line for path in Path(ws.__file__).parent.glob("*.py")
             for line in path.read_text(encoding="utf-8").splitlines() if '"WebSocket %s"' in line]
    assert lines and all("'%s - \"WebSocket %s\"" in line for line in lines)


def test_uvicorn_websocket_handshake_lines_never_reach_the_log():
    """웹소켓을 켠 채(--ws none 없이) 띄우면 uvicorn이 핸드셰이크마다 주소와 경로·쿼리(다른 사이트가 정한다)를 uvicorn.error에
    남겼다 — 막은 핸드셰이크도. 앱이 거르개를 건다. 접속 기록(주소·요청 줄)도 같다. --log-level debug·trace여도: 웹소켓
    라이브러리의 DEBUG 줄(핸드셰이크 요청 줄·머리말 — Cookie까지), uvicorn의 TRACE 줄(연결마다 주소), uvicorn.asgi(요청마다 주소·
    경로·쿼리). uvicorn 명령(로깅 설정 → 앱 import)과 uvicorn.run(앱 객체)(앱 import → 로깅 설정 — 접속 로거를 다시 켠다) 두
    순서 모두, 기동(lifespan) 전에도 남지 않고, 다른 uvicorn 줄은 그대로 나간다."""
    out = _python('''
        import logging, logging.config, os
        from uvicorn.config import LOGGING_CONFIG, TRACE_LOG_LEVEL
        names = ("uvicorn.error", "uvicorn.access", "uvicorn.asgi")

        def configure():   # uvicorn --log-level trace: 로깅 설정 뒤 세 로거를 TRACE로
            logging.config.dictConfig(LOGGING_CONFIG)
            for name in names:
                logging.getLogger(name).setLevel(TRACE_LOG_LEVEL)
        configure()                                          # uvicorn 명령: 로깅 설정이 먼저
        os.environ["PIXELCLEAN_TIMEOUT_S"] = "0"
        from fastapi.testclient import TestClient
        from pixelclean.server import app as server
        err, access, asgi = (logging.getLogger(name) for name in names)

        def shake():
            err.info('%s - "WebSocket %s" 403', "192.168.0.77:51515", "/ws?x=ZQX-ATTACKER")
            err.info('%s - "WebSocket %s" [accepted]', "192.168.0.77:51515", "/ws?x=ZQX-ATTACKER")
            err.info('%s - "WebSocket %s" %d', "192.168.0.77:51515", "/ws?x=ZQX-ATTACKER", 500)
            access.info('%s - "%s %s HTTP/%s" %d', "192.168.0.77:51515", "GET", "/?q=ZQX-ATTACKER", "1.1", 200)
            err.debug("< GET %s HTTP/1.1", "/ws?x=ZQX-ATTACKER")                  # 웹소켓 라이브러리(DEBUG)
            err.debug("< %s: %s", "cookie", "sess=ZQX-ATTACKER")
            err.log(TRACE_LOG_LEVEL, "%sHTTP connection made", "192.168.0.77:51515 - ")   # uvicorn(TRACE)
            asgi.log(TRACE_LOG_LEVEL, "%s - ASGI [%d] Started scope=%s", "192.168.0.77:51515", 3,
                     {"path": "/", "query_string": b"q=ZQX-ATTACKER"})
        shake()
        print("access-after-import", logging.getLogger("uvicorn.access").disabled)
        configure()                                          # uvicorn.run(앱 객체): 앱 import 뒤 로깅 설정
        shake()                                              # 기동 전(--lifespan off면 기동 처리가 없다)
        err.info("Started server process [%d]", 4242)
        err.warning("Invalid HTTP request received.")

        class Ocr:
            name = "stub"
            def recognize(self, image):
                return []
        server.load_engine = lambda name="auto": Ocr()
        with TestClient(server.app, base_url="http://localhost", client=("127.0.0.1", 1)):
            print("access-after-startup", logging.getLogger("uvicorn.access").disabled)
    ''')
    assert out.returncode == 0, out.stderr[-2000:]
    assert "ZQX-ATTACKER" not in out.stderr + out.stdout and "192.168" not in out.stderr + out.stdout
    assert "Started server process [4242]" in out.stderr and "Invalid HTTP request received." in out.stderr
    assert "access-after-import True" in out.stdout and "access-after-startup True" in out.stdout


def test_cross_site_websocket_handshakes_are_refused(client, caplog):
    """웹소켓에는 CORS가 적용되지 않는다 — 같은 검사로 막는다(이 앱에 웹소켓 경로는 없다)."""
    with caplog.at_level(logging.INFO, logger="pixelclean"):
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("ws://localhost/ws?x=ATTACKER_TEXT", headers={"origin": "https://evil.example"}):
                pass
    assert "blocked reason=origin" in caplog.text and "ATTACKER_TEXT" not in caplog.text


def test_duplicate_origin_headers_are_all_checked(client):
    """CORS는 첫 값을, dict는 마지막 값을 본다 — 하나라도 밖이면 막는다(브라우저는 둘을 보내지 않지만 다른 클라이언트는 보낸다)."""
    r = client.get("/health", headers=[("origin", "https://evil.example"), ("origin", "http://localhost:5173")])
    assert r.status_code == 403


def test_cors_preflights_from_outside_this_computer_get_the_same_403(monkeypatch, caplog):
    """CORS 사전 확인(OPTIONS)도 같은 검사를 먼저 거친다 — 예전에는 CORS가 먼저 답해, 다른 기기·DNS 리바인딩 Host에는 200(허용
    출처를 알려 주며), 다른 사이트에는 JSON이 아닌 400을 냈다(계약 2절의 403이 아니라)."""
    monkeypatch.delenv("PIXELCLEAN_ALLOWED_HOSTS", raising=False)
    ask = {"origin": "http://localhost:5173", "access-control-request-method": "POST"}
    with caplog.at_level(logging.INFO, logger="pixelclean"):
        for c, headers in ((local(peer=("192.168.0.77", 51515)), ask),           # 다른 기기
                           (local(), {**ask, "host": "rebind.example"}),         # DNS 리바인딩
                           (local(), {**ask, "origin": "https://evil.example"})):   # 다른 사이트
            r = c.options("/detect", headers=headers)
            assert r.status_code == 403 and "access-control-allow-origin" not in r.headers and r.json()["detail"]
    assert caplog.text.count("blocked reason=") == 3
    ok = local().options("/detect", headers=ask)   # 이 컴퓨터의 페이지는 그대로
    assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == "http://localhost:5173"


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://localhost:5174", "http://127.0.0.1:8000",
                                    "http://[::1]:8000"])
def test_local_pages_on_any_port_are_allowed(client, origin):
    assert client.post("/detect", files=upload(), headers={"origin": origin}).status_code == 200
    pre = client.options("/detect", headers={"origin": origin, "access-control-request-method": "POST"})
    assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == origin


def test_extra_hosts_and_origins_come_from_the_environment(client, monkeypatch):
    monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", "192.168.0.10")
    monkeypatch.setenv("PIXELCLEAN_CORS", "http://a.example, http://192.168.0.10:8000")   # 띄어쓰기가 있어도
    headers = {"host": "192.168.0.10:8000", "origin": "http://192.168.0.10:8000"}
    assert client.get("/health", headers=headers).status_code == 200
    assert cors_origins(" http://a , http://b ,") == ("http://a", "http://b")
    assert [host_name(h) for h in ("[::1]:8000", "LOCALHOST:8000", "127.0.0.1")] == ["::1", "localhost", "127.0.0.1"]


def test_batch_reports_each_file_and_keeps_going_past_a_bad_one(client):
    files = [("images", (f"{i}.png", png(), "image/png")) for i in range(2)]
    files.append(("images", ("bad.png", b"junk", "image/png")))
    body = client.post("/eval/batch", files=files, data={"mode": "rules+entropy"}).json()
    assert set(body["results"]) == {"0.png", "1.png"} and body["latency_ms"]["p95"] >= 0
    assert body["errors"] == {"bad.png": {"status": 400, "detail": UNREADABLE}}
    for r in body["results"].values():
        assert_wire(r)


def test_batch_refuses_duplicate_file_names(client):
    files = [("images", ("same.png", png(), "image/png"))] * 2
    assert client.post("/eval/batch", files=files).status_code == 400


def test_low_confidence_lines_come_back_as_review_regions(monkeypatch):
    """흐린 글씨처럼 OCR이 자신 없게 읽은 줄은 가리지 않고 review로 알린다 (2026-12-01)."""
    class BlurryOcr(StubOcr):
        def recognize(self, image):
            return [TextLine(text="DAtABASE_URL-postgresapp:Kq7mPz2Wn4x", box=(20, 20, 300, 14), confidence=0.72),
                    TextLine(text="export PATH=/usr/local/bin", box=(20, 50, 260, 20), confidence=0.99)]
    monkeypatch.setattr(server, "load_engine", lambda name="auto": BlurryOcr())
    monkeypatch.setenv("PIXELCLEAN_TIMEOUT_S", "0")
    with local() as c:
        body = DetectResponse.model_validate(c.post("/detect", files=upload()).json())
    assert [r.box for r in body.review] == [(20, 20, 300, 14)] and body.review[0].reason == "low_ocr_confidence"


def test_server_refuses_to_start_without_the_stage2_model(monkeypatch):
    """판별기 없이 뜨면 오탐이 몇 배로 늘어도 응답은 정상처럼 보인다 — 기동에서 막는다 (2026-12-01)."""
    import pixelclean.detect.filter as filt
    monkeypatch.setattr(server, "load_engine", lambda name="auto": StubOcr())
    monkeypatch.setenv("PIXELCLEAN_TIMEOUT_S", "0")
    monkeypatch.setattr(filt, "stage2_loaded", lambda: False)
    with pytest.raises(RuntimeError, match="판별기 모델이 없다"):
        with local():
            pass
    monkeypatch.setenv("PIXELCLEAN_ALLOW_NO_STAGE2", "1")   # 일부러 판별기 없이 띄울 때
    with local() as c:
        assert c.get("/health").status_code == 200


def test_worker_mode_serves_requests_and_replaces_a_worker_that_died_idle(monkeypatch):
    """기본 모드(시간 제한 = 작업 프로세스) 그대로 돈다. 쉬는 동안 죽은 작업 프로세스는 /health가 알리고, 다음 요청 전에 새로 뜬다."""
    monkeypatch.setenv("PIXELCLEAN_SCOPE", "all")
    monkeypatch.setenv("PIXELCLEAN_TIMEOUT_S", "60")
    monkeypatch.setattr(server, "_load", server_stub.load)   # 자식은 server_stub.load를 import해 스텁 OCR을 올린다
    from test_decode import png_header_only
    with local() as c:
        r = c.post("/detect", files=upload())
        assert r.status_code == 200 and sorted(b["type"] for b in r.json()["boxes"]) == ["phone", "token"]
        assert_wire(r.json())
        r = c.post("/detect", files=upload("x.png", b"not an image"))   # 자식이 돌려준 입력 오류가 그대로 나간다
        assert r.status_code == 400 and r.json()["detail"] == UNREADABLE
        r = c.post("/detect", files=upload("x.png", png_header_only(7000, 7000)))
        assert r.status_code == 413 and "해상도" in r.json()["detail"]
        worker = server.state["worker"]
        assert c.get("/health").json()["ok"] is True
        os.kill(worker._proc.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        deadline = time.monotonic() + 10
        while worker.alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert c.get("/health").json()["ok"] is False
        assert c.post("/detect", files=upload()).status_code == 200   # 예전에는 이 요청이 500이었다
        health = c.get("/health").json()
        assert health["ok"] is True and health["restarts"] == 1


def test_health_answers_while_an_analysis_is_running(monkeypatch):
    """/health는 앞 분석을 기다리지 않는다(async, 잠금 없음) — 긴 분석 중에 프론트가 '서버 꺼짐'으로 잘못 알리지 않게."""
    monkeypatch.setenv("PIXELCLEAN_TIMEOUT_S", "60")
    monkeypatch.setattr(server, "_load", server_stub.load_slow)   # 자식의 OCR이 한 건에 SLOW_S초
    with local() as c:
        result = {}
        busy = threading.Thread(target=lambda: result.update(r=c.post("/detect", files=upload())))
        busy.start()
        time.sleep(0.5)                  # 분석이 자식에서 도는 중
        t0 = time.perf_counter()
        health = c.get("/health")
        took, still_running = time.perf_counter() - t0, busy.is_alive()
        busy.join(30)
    assert health.status_code == 200 and health.json()["ok"] is True
    assert still_running and took < server_stub.SLOW_S / 2   # 분석을 기다렸다면 SLOW_S - 0.5초 이상 걸린다
    assert result["r"].status_code == 200


def test_the_server_closes_the_worker_off_the_event_loop(monkeypatch):
    """종료 처리는 작업 프로세스를 이벤트 루프 밖(스레드)에서 끝낸다 — 루프에서 잠금을 기다리면, 끊겼는지 루프에 묻는 대기열
    요청과 서로 기다리며 서버가 멈췄다(worker.py의 잠금 규칙)."""
    on_loop = []

    class Stub:
        def __init__(self, *a, **k):
            pass

        def start(self):
            return {"ocr": "stub", "stage1": False, "model_version": "x", "scope": "all"}

        def close(self):
            try:
                asyncio.get_running_loop()
                on_loop.append(True)
            except RuntimeError:
                on_loop.append(False)
    monkeypatch.setenv("PIXELCLEAN_TIMEOUT_S", "60")
    monkeypatch.setattr(server, "Worker", Stub)
    with local():
        pass
    assert on_loop == [False]


@pytest.fixture()
def reloaded_with_ui(tmp_path, monkeypatch):
    """PIXELCLEAN_WEB_DIR을 정하고 app 모듈을 다시 읽는다(화면은 import 때 붙는다). 끝나면 원래대로 다시 읽는다.
    이 컴퓨터의 형식 표가 `.js`를 text/plain으로 잡고 있는 경우(Windows 레지스트리의 흔한 설정 오류)를 흉내 낸다."""
    (tmp_path / "index.html").write_text("<!doctype html><title>PixelClean UI</title>", encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-abc.js").write_text("console.log(1)", encoding="utf-8")
    mimetypes.init()
    monkeypatch.setitem(mimetypes.types_map, ".js", "text/plain")
    monkeypatch.setenv("PIXELCLEAN_WEB_DIR", str(tmp_path))
    importlib.reload(server)
    try:
        yield server
    finally:
        monkeypatch.delenv("PIXELCLEAN_WEB_DIR")
        importlib.reload(server)


def test_the_built_ui_is_served_at_the_root_and_api_paths_still_win(reloaded_with_ui, monkeypatch):
    srv = reloaded_with_ui
    monkeypatch.setattr(srv, "load_engine", lambda name="auto": StubOcr())
    monkeypatch.setenv("PIXELCLEAN_TIMEOUT_S", "0")
    with local(srv.app) as c:
        page = c.get("/")
        assert page.status_code == 200 and "PixelClean UI" in page.text
        script = c.get("/assets/index-abc.js")   # 모듈 스크립트는 자바스크립트 형식이어야 브라우저가 돌린다
        assert script.status_code == 200 and script.headers["content-type"].startswith("text/javascript")
        assert c.get("/health").json()["ok"] and c.get("/api/health").json()["ok"]
        assert c.post("/api/detect", files=upload()).status_code == 200


def test_ui_paths_that_cannot_name_a_file_are_404_not_a_logged_500(reloaded_with_ui, monkeypatch, caplog):
    """파일 이름이 될 수 없는 경로는 404다. Windows는 `<>:"|?*`가 든 경로면 os.stat이 OSError(WinError 123)를 내서 Starlette가
    500을 냈고, uvicorn이 그 경로(요청한 쪽이 정한다 — 다른 사이트의 <img>도)와 화면 폴더의 절대 경로(사용자 이름)를 traceback째
    남겼다(계약 8절). 그 오류를 흉내 낸다. 널 바이트(%00)는 Starlette 1.10도 404로 답한다 — 같이 확인만 한다."""
    srv = reloaded_with_ui
    monkeypatch.setattr(srv, "load_engine", lambda name="auto": StubOcr())
    monkeypatch.setenv("PIXELCLEAN_TIMEOUT_S", "0")
    real_stat = os.stat

    def windows_stat(path, *args, **kwargs):   # Windows가 이 글자들에 내는 오류 — 메시지에 경로가 든다
        if any(ch in os.fspath(path) for ch in "<>|"):
            raise OSError(22, "The filename, directory name, or volume label syntax is incorrect", os.fspath(path))
        return real_stat(path, *args, **kwargs)
    monkeypatch.setattr(os, "stat", windows_stat)
    with caplog.at_level(logging.DEBUG), local(srv.app) as c:
        for path in ("/ZQX%3Cscript%3E.png", "/assets/ZQX%7Cx.js", "/ZQX%00.html"):
            assert c.get(path).status_code == 404, path
        assert c.get("/").status_code == 200   # 화면은 그대로
    server_side = [r for r in caplog.records if r.name != "httpx"]   # httpx는 테스트 쪽 클라이언트다
    assert server_side and not any("ZQX" in r.getMessage() or "ZQX" in (r.exc_text or "") for r in server_side)


def test_the_launcher_binds_loopback_without_an_access_log_or_websockets(monkeypatch):
    import uvicorn
    from pixelclean.server import __main__ as launcher
    seen = {}

    def fake_run(self):
        seen.update(app=self.config.app, host=self.config.host, port=self.config.port, access_log=self.config.access_log,
                    ws=self.config.ws, proxy_headers=self.config.proxy_headers)
        self.should_exit = True
    monkeypatch.setattr(uvicorn.Server, "run", fake_run)
    assert launcher.main([]) == launcher.STARTUP_FAILURE   # 가짜 run은 뜨지 않았다
    assert seen == {"app": "pixelclean.server.app:app", "host": "127.0.0.1", "port": 8000, "access_log": False,
                    "ws": "none", "proxy_headers": False}
    assert [launcher.url_for(h, 8000) for h in ("127.0.0.1", "::1", "0.0.0.0", "::")] == \
        ["http://127.0.0.1:8000/", "http://[::1]:8000/", "http://127.0.0.1:8000/", "http://[::1]:8000/"]


def test_a_stop_signal_also_stops_waiting_for_the_models(monkeypatch):
    """실행기의 신호 처리기(uvicorn이 server.run() 안에서 거는 handle_exit)는 작업 프로세스 기동도 멈추게 한다 — 서버 PID에만
    보낸 종료 신호(kill, IDE의 정지 버튼)는 자식에 닿지 않아, 예전에는 모델 로드(첫 실행이면 다운로드)가 끝날 때까지 기다렸다."""
    import uvicorn
    from pixelclean.server import __main__ as launcher
    seen = {}

    def fake_run(self):
        self.handle_exit(signal.SIGTERM, None)
        seen.update(stop=worker_module._stop.is_set(), should_exit=self.should_exit)
    monkeypatch.setattr(uvicorn.Server, "run", fake_run)
    monkeypatch.setattr(launcher, "_announce_when_ready", lambda *a: None)
    assert launcher.main([]) == launcher.STARTUP_FAILURE
    assert seen == {"stop": True, "should_exit": True}   # uvicorn 원래 처리(종료 표시)도 그대로


def test_a_second_ctrl_c_while_stopping_drops_the_running_analyses(monkeypatch):
    """끄는 중에 Ctrl+C를 한 번 더 누르면 uvicorn은 강제 종료로 바꾼다 — 실행기는 그때 작업 프로세스에도 알린다
    (request_stop(force=True)). asyncio 루프의 uvicorn(Windows — uvloop이 없다)은 강제 종료여도 열린 연결이 다 닫히기를 기다려,
    예전에는 돌던 분석과 줄 선 분석이 다 끝나야 꺼졌다. 종료 신호(SIGTERM)는 두 번 와도 uvicorn처럼 정상 종료다."""
    import uvicorn
    from pixelclean.server import __main__ as launcher
    signals, seen = [], []

    def fake_run(self):
        for sig in signals:
            self.handle_exit(sig, None)   # uvicorn이 server.run() 안에서 신호 처리기로 거는 것 — 진짜 uvicorn 처리를 감쌌다
            seen.append((worker_module._stop.is_set(), worker_module._force.is_set(), self.force_exit))
    monkeypatch.setattr(uvicorn.Server, "run", fake_run)
    monkeypatch.setattr(launcher, "_announce_when_ready", lambda *a: None)
    signals[:] = [signal.SIGINT, signal.SIGINT]
    launcher.main([])
    assert seen == [(True, False, False), (True, True, True)]   # 첫 번째는 정상 종료(받은 요청에 답한다)
    worker_module._stop.clear()
    worker_module._force.clear()
    signals[:], seen[:] = [signal.SIGTERM, signal.SIGTERM], []
    launcher.main([])
    assert seen == [(True, False, False), (True, False, False)]


def test_the_ready_line_uses_the_port_that_was_actually_bound(monkeypatch, capsys):
    """--port 0이면 운영체제가 포트를 고른다 — 예전에는 `:0`을 알리고 그 주소로 브라우저를 열었다."""
    from pixelclean.server import __main__ as launcher
    opened = []
    monkeypatch.setattr(launcher.webbrowser, "open", opened.append)

    class Sock:
        def getsockname(self):
            return ("127.0.0.1", 54321)

    class Listener:
        sockets = [Sock()]

    class Ready:
        started, should_exit, servers = True, False, [Listener()]
    launcher._announce_when_ready(Ready(), "127.0.0.1", 0, True)
    assert "http://127.0.0.1:54321/" in capsys.readouterr().err and opened == ["http://127.0.0.1:54321/"]
    assert launcher.bound_port(object(), "127.0.0.1", 8000) == 8000   # 소켓을 모르면 인자 그대로


def test_the_ready_line_uses_the_socket_of_the_announced_address_family():
    """주소가 둘로 풀리면(빈 주소 → 0.0.0.0·::, localhost → 127.0.0.1·::1) --port 0일 때 소켓마다 포트가 다르다 — 알리는 주소와
    같은 주소 체계의 소켓 포트를 알린다(어느 소켓이 먼저인지는 실행마다 다르다)."""
    from pixelclean.server import __main__ as launcher

    class V4:
        family = socket.AF_INET

        def getsockname(self):
            return ("0.0.0.0", 50001)

    class V6:
        family = socket.AF_INET6

        def getsockname(self):
            return ("::", 50002, 0, 0)

    class Both:
        servers = [type("Listener", (), {"sockets": [V6(), V4()]})()]
    assert launcher.url_for("", 0) == "http://127.0.0.1:0/" and launcher.bound_port(Both(), "", 0) == 50001
    assert launcher.bound_port(Both(), "localhost", 0) == 50001
    assert launcher.bound_port(Both(), "::", 0) == 50002


def test_no_ready_line_or_browser_once_shutdown_has_begun(monkeypatch, capsys):
    """뜨자마자 끄기 시작했으면(Ctrl+C가 준비 직후에 왔다) '준비됨'을 알리지도, 끄는 중인 서버로 브라우저를 열지도 않는다."""
    from pixelclean.server import __main__ as launcher
    opened = []
    monkeypatch.setattr(launcher.webbrowser, "open", opened.append)

    class Stopping:
        started, should_exit, servers = True, True, []
    launcher._announce_when_ready(Stopping(), "127.0.0.1", 8000, True)
    assert "준비됨" not in capsys.readouterr().err and opened == []


def test_binding_another_address_warns_and_opens_no_browser_that_would_be_refused(monkeypatch, tmp_path, capsys):
    """0.0.0.0이면 다른 기기 경고. 특정 LAN 주소에만 묶으면 이 컴퓨터의 브라우저도 그 주소로 연결해 막힌다 — 주소
    (PIXELCLEAN_ALLOWED_HOSTS)뿐 아니라, 화면의 분석 요청은 같은 출처여도 Origin을 붙이니 그 출처(PIXELCLEAN_CORS)도 있어야
    한다. 하나라도 없으면 열지 않고 무엇을 넣을지 알린다 — 예전에는 주소만 보고 열어, 화면은 떴지만 분석이 전부 403이었다."""
    import uvicorn
    from pixelclean.server import __main__ as launcher
    told, done = [], threading.Event()

    def announce(server, host, port, open_browser):
        told.append(open_browser)
        done.set()
    monkeypatch.setattr(launcher, "_announce_when_ready", announce)
    monkeypatch.setattr(uvicorn.Server, "run", lambda self: None)
    (tmp_path / "index.html").write_text("<!doctype html>", encoding="utf-8")
    monkeypatch.setenv("PIXELCLEAN_WEB_DIR", str(tmp_path))
    errs = []
    lan = ["--host", "192.168.0.10"]
    for argv, hosts, cors in ((["--host", "0.0.0.0"], None, None), (lan, None, None), (lan, "192.168.0.10", None),
                              (lan, "192.168.0.10", "http://localhost:5173, http://192.168.0.10:8000")):
        for name, value in (("PIXELCLEAN_ALLOWED_HOSTS", hosts), ("PIXELCLEAN_CORS", cors)):
            if value:
                monkeypatch.setenv(name, value)
            else:
                monkeypatch.delenv(name, raising=False)
        done.clear()
        launcher.main(["--open", *argv])
        assert done.wait(5)
        errs.append(capsys.readouterr().err)
    assert told == [True, False, False, True]
    assert "PIXELCLEAN_ALLOWED_HOSTS" in errs[0] and "인증 없이" in errs[0] and "넣어야 열린다" not in errs[0]
    assert "넣어야 열린다: PIXELCLEAN_ALLOWED_HOSTS에 192.168.0.10, PIXELCLEAN_CORS에 http://192.168.0.10:8000" in errs[1]
    assert "브라우저는 열지 않는다" in errs[1]
    assert "넣어야 열린다: PIXELCLEAN_CORS에 http://192.168.0.10:8000 (브라우저는 열지 않는다)" in errs[2]
    assert "넣어야 열린다" not in errs[3]
    monkeypatch.delenv("PIXELCLEAN_ALLOWED_HOSTS")
    monkeypatch.delenv("PIXELCLEAN_CORS")
    assert launcher.missing_for_this_browser("LocalHost", 8000) == [] and launcher.missing_for_this_browser("::", 0) == []
    assert launcher.missing_for_this_browser("127.0.0.2", 8000)   # 루프백이어도 Host 검사는 localhost·127.0.0.1·::1만 받는다
    assert launcher.missing_for_this_browser("0:0:0:0:0:0:0:1", 8000) == []   # ::1을 길게 쓴 것


def test_the_hint_names_the_host_and_origin_the_way_the_browser_sends_them(monkeypatch):
    """브라우저는 Host·Origin을 소문자로, IP는 줄인 꼴로, 국제 도메인은 punycode로, 기본 포트(80)는 빼고 보낸다(Chrome 158 실측).
    예전에는 `--host MyPC`를 친 그대로·`:80`을 붙여 안내·검사해, 안내대로 넣으면 실행기는 브라우저를 열고 분석은 전부
    403(reason=origin·host)이었고, 맞게 넣으면 빠졌다고 했다. 실행기는 서버와 같은 함수로 검사한다."""
    from pixelclean.server import __main__ as launcher
    monkeypatch.delenv("PIXELCLEAN_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("PIXELCLEAN_CORS", raising=False)
    assert launcher.missing_for_this_browser("MyPC.local", 8000) == \
        ["PIXELCLEAN_ALLOWED_HOSTS에 mypc.local", "PIXELCLEAN_CORS에 http://mypc.local:8000"]
    assert launcher.missing_for_this_browser("2001:DB8:0:0::10", 8000) == \
        ["PIXELCLEAN_ALLOWED_HOSTS에 2001:db8::10", "PIXELCLEAN_CORS에 http://[2001:db8::10]:8000"]
    assert launcher.missing_for_this_browser("MyPC.local", 80) == \
        ["PIXELCLEAN_ALLOWED_HOSTS에 mypc.local", "PIXELCLEAN_CORS에 http://mypc.local"]
    assert launcher.missing_for_this_browser("사무실-PC.test", 8000) == \
        ["PIXELCLEAN_ALLOWED_HOSTS에 xn---pc-oc0nx2toqd.test", "PIXELCLEAN_CORS에 http://xn---pc-oc0nx2toqd.test:8000"]
    assert launcher.url_for("MyPC.local", 8000) == "http://mypc.local:8000/"
    for typed in ("MyPC.local", "mypc.local"):   # 친 그대로 넣어도, 소문자로 넣어도 된다(서버도 같다 — 위 테스트)
        monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", typed)
        monkeypatch.setenv("PIXELCLEAN_CORS", f"http://{typed}:8000")
        assert launcher.missing_for_this_browser("MyPC.local", 8000) == [], typed
    for listed in ("http://mypc.local", "http://MyPC.local:80"):   # 기본 포트도 어느 쪽으로 적어도
        monkeypatch.setenv("PIXELCLEAN_CORS", listed)
        assert launcher.missing_for_this_browser("MyPC.local", 80) == [], listed
    monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", "사무실-PC.test")   # 한글 이름 그대로 적어도
    monkeypatch.setenv("PIXELCLEAN_CORS", "http://사무실-PC.test:8000")
    assert launcher.missing_for_this_browser("사무실-PC.test", 8000) == []


def test_names_the_idna_library_refuses_are_hinted_the_way_chrome_sends_them(monkeypatch):
    """`_`·기호가 든 국제 이름(`사무실_PC` 같은 Windows 컴퓨터 이름, `☕.test`)은 IDNA 2008 글자 검사(idna.encode)가 거절하지만 Chrome은
    punycode로 바꿔 연다(158 실측). 예전에는 바꾸지 못한 한글 값을 안내해, 안내대로 넣으면 브라우저를 열고 화면·분석이 403이었고,
    맞는 punycode 값을 넣으면 빠졌다고 했다. 이제 어느 쪽으로 적어도 같다."""
    from pixelclean.server import __main__ as launcher
    from pixelclean.server.guards import blocked
    monkeypatch.delenv("PIXELCLEAN_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("PIXELCLEAN_CORS", raising=False)
    assert launcher.missing_for_this_browser("사무실_PC.test", 8000) == \
        ["PIXELCLEAN_ALLOWED_HOSTS에 xn--_pc-oc0nx2toqd.test", "PIXELCLEAN_CORS에 http://xn--_pc-oc0nx2toqd.test:8000"]
    assert launcher.url_for("☕.test", 8000) == "http://xn--53h.test:8000/"
    sent = [(b"host", b"xn--_pc-oc0nx2toqd.test:8000"), (b"origin", b"http://xn--_pc-oc0nx2toqd.test:8000")]   # Chrome이 보내는 값
    for hosts, cors in (("사무실_PC.test", "http://사무실_PC.test:8000"),
                        ("xn--_pc-oc0nx2toqd.test", "http://xn--_pc-oc0nx2toqd.test:8000")):
        monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", hosts)
        monkeypatch.setenv("PIXELCLEAN_CORS", cors)
        assert launcher.missing_for_this_browser("사무실_PC.test", 8000) == [], hosts
        assert blocked({"type": "http", "headers": sent, "client": ("192.168.0.77", 1)}) is None, hosts


def test_with_port_0_a_lan_address_is_told_to_fix_the_port(monkeypatch, tmp_path, capsys):
    """--port 0이면 운영체제가 실행마다 포트를 고른다 — 특정 LAN 주소에 묶으면 그 출처를 PIXELCLEAN_CORS에 미리 넣어 둘 수 없어,
    이 컴퓨터의 브라우저로 연 화면의 분석은 늘 403이다. --open이 없어도 포트를 정하라고 알리고 브라우저는 열지 않는다. 예전에는
    맞출 수 없는 `PIXELCLEAN_CORS에 http://<주소>:0`을 안내했고, 그다음(2026-12-05)에는 --open일 때만 묶은 뒤에 알렸다."""
    import uvicorn
    from pixelclean.server import __main__ as launcher
    told, done = [], threading.Event()

    def announce(server, host, port, open_browser):
        told.append(open_browser)
        done.set()
    monkeypatch.setattr(launcher, "_announce_when_ready", announce)
    monkeypatch.setattr(uvicorn.Server, "run", lambda self: None)
    (tmp_path / "index.html").write_text("<!doctype html>", encoding="utf-8")
    monkeypatch.setenv("PIXELCLEAN_WEB_DIR", str(tmp_path))
    monkeypatch.delenv("PIXELCLEAN_CORS", raising=False)
    fix = "--port를 정하고 PIXELCLEAN_CORS에 http://192.168.0.10:<그 포트>(--port 0은 실행마다 포트가 바뀐다)"
    for hosts, extra in ((None, []), ("192.168.0.10", []), ("192.168.0.10", ["--open"]), (None, ["--open"])):
        if hosts:
            monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", hosts)
        else:
            monkeypatch.delenv("PIXELCLEAN_ALLOWED_HOSTS", raising=False)
        done.clear()
        launcher.main(["--host", "192.168.0.10", "--port", "0", *extra])
        assert done.wait(5)
        err = capsys.readouterr().err
        assert "403이다 — 넣어야 열린다: " in err and fix in err, err
        assert ("PIXELCLEAN_ALLOWED_HOSTS에 192.168.0.10, " in err) == (hosts is None), err
        assert ("(브라우저는 열지 않는다)" in err) == bool(extra), err
    assert told == [False] * 4
    for here in ("127.0.0.1", "localhost", "0.0.0.0", "::"):   # 이 컴퓨터 주소면 포트가 무엇이든 열린다(이 컴퓨터의 출처는 아무 포트나)
        assert launcher.missing_for_this_browser(here, 0) == [], here


def test_a_forced_quit_cuts_the_connections_still_open_after_a_moment(monkeypatch, caplog):
    """asyncio 루프(Windows, 파이썬 3.12 이상)의 uvicorn은 강제 종료여도 열린 연결이 다 닫히기를 기다린다 — 작업 프로세스를 기다리는
    연결은 request_stop(force=True)로 끝나지만, 올리다 멈춘 업로드는 본문 제한 시간(120초)까지, 응답을 읽지 않는 쪽은 끝없이
    붙잡았다. 실행기는 강제 종료 FORCE_GRACE_S 뒤 남은 연결을 끊는다(버린 분석의 500은 그 사이에 나간다). 정상 종료(첫
    Ctrl+C)는 끊지 않는다 — 받은 요청에 마저 답한다."""
    from pixelclean.server import __main__ as launcher
    monkeypatch.setattr(launcher, "FORCE_GRACE_S", 0.2)

    class Transport:
        aborted = 0

        def abort(self):
            self.aborted += 1

    class Conn:
        def __init__(self):
            self.transport = Transport()

    class Server:   # uvicorn.Server에서 실행기가 쓰는 것만
        should_exit = force_exit = False
        server_state = type("ServerState", (), {"connections": {Conn(), Conn()}})()

        def handle_exit(self, sig, frame):   # uvicorn과 같다 — 끄는 중의 SIGINT는 강제 종료
            if self.should_exit and sig == signal.SIGINT:
                self.force_exit = True
            else:
                self.should_exit = True
    srv = Server()
    stop = launcher._stop_handler(srv, srv.handle_exit)
    conns = list(srv.server_state.connections)

    async def presses():
        stop(signal.SIGINT, None)              # 정상 종료
        await asyncio.sleep(0.3)
        graceful = [c.transport.aborted for c in conns]
        stop(signal.SIGINT, None)              # 강제 종료
        await asyncio.sleep(0)                 # 신호 처리기가 넘긴 일(끊기 예약)이 돈다 — 끊기는 아직이다
        await asyncio.sleep(0)
        right_after = [c.transport.aborted for c in conns]
        await asyncio.sleep(0.6)
        return graceful, right_after, [c.transport.aborted for c in conns]
    with caplog.at_level(logging.WARNING, logger="pixelclean"):
        assert asyncio.run(presses()) == ([0, 0], [0, 0], [1, 1])
    assert "forced quit cut connections n=2" in caplog.text and worker_module._force.is_set()


def test_the_connection_cut_matches_the_installed_uvicorn():
    """실행기의 강제 종료는 uvicorn의 연결 목록(server.server_state.connections)과 연결의 transport에 기댄다 — 설치된 uvicorn의
    HTTP 프로토콜이 연결마다 그 둘을 채우는지 여기서 확인한다(바뀌면 끊지 못하고 기다리던 예전으로 돌아간다)."""
    import uvicorn
    from uvicorn.protocols.http.h11_impl import H11Protocol
    from pixelclean.server import __main__ as launcher

    async def app(scope, receive, send):
        pass

    class Transport:
        aborted = 0

        def get_extra_info(self, name, default=None):
            return default

        def abort(self):
            self.aborted += 1
    protocols = [H11Protocol]
    try:
        from uvicorn.protocols.http.httptools_impl import HttpToolsProtocol
        protocols.append(HttpToolsProtocol)
    except ImportError:   # httptools가 없으면 uvicorn은 h11을 쓴다
        pass

    async def connect():
        srv = uvicorn.Server(uvicorn.Config(app, log_config=None, lifespan="off"))
        transports = []
        for protocol in protocols:
            conn = protocol(config=srv.config, server_state=srv.server_state, app_state={})
            transports.append(Transport())
            conn.connection_made(transports[-1])
        launcher._cut_connections(srv)
        return [t.aborted for t in transports]
    assert asyncio.run(connect()) == [1] * len(protocols)


def test_ctrl_c_ends_the_launcher_quietly(monkeypatch):
    """uvicorn은 정리를 마친 뒤 받은 Ctrl+C를 다시 올린다 — traceback 없이 0으로 끝낸다."""
    import uvicorn
    from pixelclean.server import __main__ as launcher

    def interrupted(self):
        self.started = True
        raise KeyboardInterrupt
    monkeypatch.setattr(uvicorn.Server, "run", interrupted)
    monkeypatch.setattr(launcher, "_announce_when_ready", lambda *a: None)
    try:
        code = launcher.main([])
    except KeyboardInterrupt:   # 새어 나오면 pytest 전체가 멈춘다 — 이 테스트의 실패로 바꾼다
        pytest.fail("Ctrl+C가 실행기 밖으로 새어 나왔다")
    assert code == 0


def test_open_starts_a_browser_only_when_the_ui_is_built(monkeypatch, tmp_path):
    """화면이 없으면 --open이어도 브라우저를 열지 않는다 — 열면 404 페이지였다."""
    import uvicorn
    from pixelclean.server import __main__ as launcher
    told, done = [], threading.Event()

    def announce(server, host, port, open_browser):
        told.append(open_browser)
        done.set()
    monkeypatch.setattr(launcher, "_announce_when_ready", announce)
    monkeypatch.setattr(uvicorn.Server, "run", lambda self: None)
    monkeypatch.setenv("PIXELCLEAN_WEB_DIR", str(tmp_path))       # index.html 없음 = 빌드 안 됨
    for build in (False, True):
        if build:
            (tmp_path / "index.html").write_text("<!doctype html>", encoding="utf-8")
        done.clear()
        launcher.main(["--open"])
        assert done.wait(5)
    assert told == [False, True]


def _python(code: str, env_drop: tuple[str, ...] = ()) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in env_drop}
    return subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, env=env, capture_output=True,
                          text=True, timeout=120)


def test_importing_the_server_turns_off_onnxruntime_telemetry():
    """onnxruntime은 import하는 순간 기기 ID·세션 파일을 만들고 이벤트를 쌓는다 — 서버 패키지가 그 전에 끈다."""
    out = _python("import os, pixelclean.server; print(os.environ.get('ORT_DISABLE_TELEMETRY'))",
                  env_drop=("ORT_DISABLE_TELEMETRY",))
    assert out.returncode == 0 and out.stdout.strip() == "1", out.stderr[-2000:]


def test_the_server_starts_without_the_synth_extra():
    """README: 서버만 돌릴 때는 .[ocr,server]면 된다 — faker·playwright(synth)를 막고도 기동·분석한다."""
    out = _python('''
        import os, sys
        sys.modules["faker"] = None          # import faker → ImportError
        sys.modules["playwright"] = None
        os.environ["PIXELCLEAN_TIMEOUT_S"] = "0"
        from fastapi.testclient import TestClient
        from pixelclean.server import app as server

        class Ocr:
            name = "stub"
            def recognize(self, image):
                return []
        server.load_engine = lambda name="auto": Ocr()
        with TestClient(server.app, base_url="http://localhost", client=("127.0.0.1", 1)) as c:
            print(c.get("/health").status_code, c.get("/meta").status_code)
        print(sys.modules.get("faker"))
    ''')
    assert out.returncode == 0 and out.stdout.split() == ["200", "200", "None"], out.stderr[-2000:]
