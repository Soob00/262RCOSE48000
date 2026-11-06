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


def test_batch_endpoint_reports_latency_percentiles(client):
    files = [("images", (f"{i}.png", png(), "image/png")) for i in range(3)]
    body = client.post("/eval/batch", files=files, data={"mode": "rules+entropy"}).json()
    assert set(body["results"]) == {"0.png", "1.png", "2.png"} and body["latency_ms"]["p95"] >= 0
