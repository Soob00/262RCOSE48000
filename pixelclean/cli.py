"""명령행 도구: 스크린샷의 시크릿을 단색 박스로 가린 새 PNG를 만든다. 서버·프론트 없이 로컬에서 바로 쓴다.

    python -m pixelclean.cli mask shot.png                 # → shot.masked.png
    python -m pixelclean.cli mask shot.png -o out.png --preset strict
    python -m pixelclean.cli scan shot.png                 # 박스 목록(JSON) — 값은 출력하지 않는다

원칙(CLAUDE.md): 단색 박스만(블러·모자이크 금지), 새 캔버스에 재인코딩(원본 메타데이터·잘린 영역 미보존),
이미지·OCR 텍스트는 디스크·로그에 남기지 않는다(출력 PNG만 쓴다).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


def analyze(path: Path, preset: str, mode: str = "full"):
    from pixelclean.blocks.backmap import spans_to_boxes
    from pixelclean.blocks.merge import merge_lines
    from pixelclean.detect.pipeline import detect
    from pixelclean.ocr.engine import load_engine, run_ocr
    img = Image.open(path).convert("RGB")
    arr = np.asarray(img)
    engine = load_engine()
    detect(["warmup GITHUB_TOKEN=ghp_" + "a1B2" * 9], mode=mode)   # 모델·규칙 로드를 시간 측정에서 뺀다(서버는 기동 때 데운다)
    t0 = time.perf_counter()
    lines = run_ocr(engine, arr)
    t1 = time.perf_counter()
    blocks = merge_lines(lines)
    boxes = spans_to_boxes(blocks, detect(blocks, mode=mode, preset=preset), img.size)
    t2 = time.perf_counter()
    return img, boxes, {"ocr": round((t1 - t0) * 1e3), "detect": round((t2 - t1) * 1e3), "total": round((t2 - t0) * 1e3)}


def render_masked(img: Image.Image, boxes, color: str = "#000000") -> Image.Image:
    """새 캔버스에 원본 픽셀만 복사한 뒤 단색 박스를 칠한다(EXIF·ICC·텍스트 청크를 가져가지 않는다)."""
    out = Image.new("RGB", img.size)
    out.paste(img)
    draw = ImageDraw.Draw(out)
    for b in boxes:
        if b.masked_by_default:
            x, y, w, h = b.box
            draw.rectangle([x, y, x + w, y + h], fill=color)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pixelclean", description="스크린샷 속 API 키·토큰·비밀번호·접속 문자열·개인 키를 단색 박스로 가린다")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("mask", "scan"):
        p = sub.add_parser(name)
        p.add_argument("image", type=Path)
        p.add_argument("--preset", default="balanced", choices=["strict", "balanced", "relaxed"])
        if name == "mask":
            p.add_argument("-o", "--out", type=Path)
            p.add_argument("--color", default="#000000")
    args = ap.parse_args(argv)
    img, boxes, ms = analyze(args.image, args.preset)
    masked = [b for b in boxes if b.masked_by_default]
    if args.cmd == "scan":
        from pixelclean.detect.filter import model_version
        json.dump({"image_size": img.size, "latency_ms": ms, "model_version": model_version(),
                   "boxes": [{"type": b.type, "confidence": b.confidence, "box": b.box, "masked_by_default": b.masked_by_default,
                              "reason": b.reason}
                             for b in boxes]}, sys.stdout, ensure_ascii=False, indent=1)
        print()
        return 0
    out = args.out or args.image.with_name(f"{args.image.stem}.masked.png")
    render_masked(img, boxes, args.color).save(out, format="PNG")
    kinds = {}
    for b in masked:
        kinds[b.type] = kinds.get(b.type, 0) + 1
    print(f"{out}  가린 박스 {len(masked)}개 {kinds}  ({ms['total']} ms: OCR {ms['ocr']} + 탐지 {ms['detect']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
