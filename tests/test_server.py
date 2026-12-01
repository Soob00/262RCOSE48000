"""/detect 계약과 무저장 원칙. OCR은 고정 라인을 돌려주는 스텁으로 바꿔 모델 다운로드 없이 돈다."""
import io
import logging

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from pixelclean.data.synth.fakes import Fakes
from pixelclean.schema import DetectResponse, TextLine
from pixelclean.server import app as server
from pixelclean.server.worker import WorkerCrashed, WorkerTimeout

f = Fakes(7)
PAT, PHONE = f.github_pat(), "010-5555-0199"
LINES = [f"export GITHUB_TOKEN={PAT}", f"담당자 연락처 {PHONE}"]


class StubOcr:
    name = "stub"

    def recognize(self, image: np.ndarray) -> list[TextLine]:
        return [TextLine(text=t, box=(20, 20 + i * 30, len(t) * 10, 20)) for i, t in enumerate(LINES)]


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(server, "load_engine", lambda name="auto": StubOcr())
    monkeypatch.setenv("PIXELCLEAN_SCOPE", "all")   # 개인정보(전화번호)까지 계약을 확인한다 — 기본 mvp 범위는 test_policy.py
    monkeypatch.setenv("PIXELCLEAN_TIMEOUT_S", "0")  # 서버 프로세스 안에서 돈다 — 스텁 OCR은 작업 프로세스로 못 넘어간다
    with TestClient(server.app) as c:
        yield c


def png(size=(800, 120)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, "PNG")
    return buf.getvalue()


def test_detect_contract(client):
    r = client.post("/detect", files={"image": ("s.png", png(), "image/png")}, data={"mode": "rules"})
    assert r.status_code == 200
    body = DetectResponse.model_validate(r.json())
    assert sorted(b.type for b in body.boxes) == ["phone", "token"]
    assert body.image_size == (800, 120)
    for b in body.boxes:
        x, y, w, h = b.box
        assert 0 <= x and x + w <= 800 and 0 <= y and y + h <= 120 and b.masked_by_default
    assert body.latency_ms.total >= body.latency_ms.detect >= 0


def test_logs_carry_no_text_or_secrets(client, caplog):
    with caplog.at_level(logging.DEBUG):
        client.post("/detect", files={"image": ("s.png", png(), "image/png")})
    logged = " ".join(rec.getMessage() for rec in caplog.records)
    assert "n=2" in logged and "total_ms" in logged
    assert PAT not in logged and PHONE not in logged and "담당자" not in logged


def test_bad_inputs(client):
    assert client.post("/detect", files={"image": ("x.png", b"not an image", "image/png")}).status_code == 400
    r = client.post("/detect", files={"image": ("s.png", png(), "image/png")}, data={"preset": "paranoid"})
    assert r.status_code == 422


class StubWorker:
    timeout_s = 20.0

    def __init__(self, outcome):
        self.outcome = outcome

    def call(self, req):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome

    def close(self):
        pass


@pytest.mark.parametrize("outcome, status", [
    (WorkerTimeout(), 504),                      # 제한 시간 초과
    (WorkerCrashed("ValueError x.py:1"), 500),   # 작업 프로세스가 죽었거나 예외
    ((400, "이미지를 읽을 수 없습니다"), 400),    # 작업 프로세스가 돌려준 입력 오류는 그대로
])
def test_worker_outcomes_map_to_http_status(client, monkeypatch, caplog, outcome, status):
    monkeypatch.setitem(server.state, "worker", StubWorker(outcome))
    with caplog.at_level(logging.DEBUG):
        r = client.post("/detect", files={"image": ("s.png", png(), "image/png")})
    assert r.status_code == status and "detail" in r.json()
    assert PAT not in " ".join(rec.getMessage() for rec in caplog.records)


def test_oversized_upload_is_rejected_before_reaching_the_worker(client, monkeypatch):
    monkeypatch.setitem(server.state, "worker", StubWorker(AssertionError("작업 프로세스까지 가면 안 된다")))
    monkeypatch.setattr(server, "MAX_BYTES", 10)
    assert client.post("/detect", files={"image": ("s.png", png(), "image/png")}).status_code == 413


def test_health_reports_the_time_limit(client):
    body = client.get("/health").json()
    assert body["ok"] and body["ocr"] == "stub" and body["scope"] == "all" and body["timeout_s"] == 0


def test_batch_endpoint_reports_latency_percentiles(client):
    files = [("images", (f"{i}.png", png(), "image/png")) for i in range(3)]
    body = client.post("/eval/batch", files=files, data={"mode": "rules+entropy"}).json()
    assert set(body["results"]) == {"0.png", "1.png", "2.png"} and body["latency_ms"]["p95"] >= 0


def test_low_confidence_lines_come_back_as_review_regions(monkeypatch):
    """흐린 글씨처럼 OCR이 자신 없게 읽은 줄은 가리지 않고 review로 알린다 (2026-12-01)."""
    class BlurryOcr(StubOcr):
        def recognize(self, image):
            return [TextLine(text="DAtABASE_URL-postgresapp:Kq7mPz2Wn4x", box=(20, 20, 300, 14), confidence=0.72),
                    TextLine(text="export PATH=/usr/local/bin", box=(20, 50, 260, 20), confidence=0.99)]
    monkeypatch.setattr(server, "load_engine", lambda name="auto": BlurryOcr())
    monkeypatch.setenv("PIXELCLEAN_TIMEOUT_S", "0")
    with TestClient(server.app) as c:
        body = DetectResponse.model_validate(c.post("/detect", files={"image": ("s.png", png(), "image/png")}).json())
    assert [r.box for r in body.review] == [(20, 20, 300, 14)] and body.review[0].reason == "low_ocr_confidence"


def test_server_refuses_to_start_without_the_stage2_model(monkeypatch):
    """판별기 없이 뜨면 오탐이 몇 배로 늘어도 응답은 정상처럼 보인다 — 기동에서 막는다 (2026-12-01)."""
    import pixelclean.detect.filter as filt
    monkeypatch.setattr(server, "load_engine", lambda name="auto": StubOcr())
    monkeypatch.setenv("PIXELCLEAN_TIMEOUT_S", "0")
    monkeypatch.setattr(filt, "stage2_loaded", lambda: False)
    with pytest.raises(RuntimeError, match="판별기 모델이 없다"):
        with TestClient(server.app):
            pass
    monkeypatch.setenv("PIXELCLEAN_ALLOW_NO_STAGE2", "1")   # 일부러 판별기 없이 띄울 때
    with TestClient(server.app) as c:
        assert c.get("/health").status_code == 200
