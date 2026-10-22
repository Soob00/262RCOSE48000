"""헤드리스 브라우저(Playwright) 렌더 + 정답 박스 추출 + 열화(JPEG 재압축·리사이즈)."""
from __future__ import annotations

import io
import os
import random
from contextlib import contextmanager

import numpy as np
from PIL import Image

_RECTS_JS = """() => [...document.querySelectorAll('.pc')].map(el => ({
  id: +el.dataset.id, type: el.dataset.type,
  rects: [...el.getClientRects()].map(r => [r.x, r.y, r.width, r.height]) }))"""


@contextmanager
def browser():
    """PIXELCLEAN_BROWSER_CHANNEL(기본 msedge)로 설치된 브라우저를 쓴다. 'chromium'이면 playwright 내장 브라우저."""
    from playwright.sync_api import sync_playwright

    channel = os.environ.get("PIXELCLEAN_BROWSER_CHANNEL", "msedge")
    with sync_playwright() as p:
        b = p.chromium.launch(channel=None if channel == "chromium" else channel)
        try:
            yield b
        finally:
            b.close()


def render(b, doc: str, width: int, dpr: float) -> tuple[np.ndarray, list[dict]]:
    """(RGB 이미지, 정답 박스 [{id, type, box:[x,y,w,h]}]) — 박스는 스크린샷 픽셀 기준(CSS px × DPR)."""
    ctx = b.new_context(viewport={"width": width, "height": 600}, device_scale_factor=dpr)
    try:
        page = ctx.new_page()
        page.set_content(doc, wait_until="load")
        raw = page.evaluate(_RECTS_JS)
        png = page.screenshot(full_page=True, type="png")
    finally:
        ctx.close()
    image = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
    boxes = [{"id": e["id"], "type": e["type"], "box": [v * dpr for v in rect]}
             for e in raw for rect in e["rects"] if rect[2] > 0 and rect[3] > 0]  # 줄바꿈되면 rect가 여러 개
    return image, boxes


def degrade(image: np.ndarray, boxes: list[dict], r: random.Random) -> tuple[np.ndarray, list[dict]]:
    """메신저 전송·재캡처를 흉내 낸다: 무작위 리사이즈 후 JPEG 재압축. 박스도 같은 배율로 옮긴다."""
    img = Image.fromarray(image)
    scale = r.choice((1.0, 1.0, 0.85, 0.7, 1.15))
    if scale != 1.0:
        img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.BICUBIC)
        boxes = [{**b, "box": [v * scale for v in b["box"]]} for b in boxes]
    if r.random() < 0.7:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=r.randint(35, 90))
        img = Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
    return np.asarray(img), boxes
