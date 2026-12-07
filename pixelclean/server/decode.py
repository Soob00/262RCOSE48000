"""업로드 바이트 → OCR에 넣을 RGB 배열. 브라우저가 화면에 보여 주는 그림과 같은 방향·같은 글자 대비로 맞춘다.

프론트는 브라우저가 디코드한 그림 위에 박스를 그리고 그 그림에 칠해 내보낸다. 서버가 다른 그림을 읽으면 가림이 샌다:
EXIF 회전이면 박스가 엉뚱한 곳에 찍히고, 투명 배경·16비트 회색이면 글자를 못 읽어 가림 없이 200이 나간다.

- 형식: PNG·JPEG·WebP만 연다(계약·프론트와 같다). 다른 디코더에는 닿지 않게 한다 — EPS는 업로드를 임시 파일로 쓰고
  Ghostscript를 돌린다(무저장 위반).
- 방향: JPEG·PNG의 EXIF 방향을 브라우저처럼 적용한다(Chrome 158 실측) — 어느 EXIF를 보는지와 어느 태그를 믿는지가 다
  Pillow와 다르다:
  - JPEG: 픽셀 데이터(SOS) 앞에서 내용이 `Exif\\0`으로 시작하고 7바이트 이상인 첫 APP1 하나(여섯째 바이트는 아무 값이나
    된다 — 일부 카메라). 그 EXIF에 방향이 없거나 깨졌어도 뒤 APP1은 보지 않는다(6바이트 이하는 없는 것으로 보고 다음을 본다).
    표지는 libjpeg(Chrome)처럼 찾는다 — 표지 사이의 군더더기 바이트·FF00은 건너뛰고, 2보다 작은 길이는 '내용 없음'이다.
    libjpeg가 그림을 열지 못하는 표지(JPGn 등)를 만나면 그만둔다 — Chrome도 못 그리는 파일이고 서버도 받지 않는다(400 또는 413).
  - PNG: 픽셀 데이터(IDAT) 앞의 첫 eXIf, 그것도 TIFF 머리(`II`·`MM`)로 바로 시작할 때만 — JPEG식 `Exif\\0\\0` 머리가 붙은
    eXIf(실제로 있는 잘못된 파일)는 Chrome이 무시한다.
  - TIFF 안: IFD0의 항목을 차례로 보며 방향 태그가 SHORT 하나(형식 3, 개수 1)이고 1~8이며 12바이트가 다 있는 첫 항목. 아닌
    항목은 건너뛴다. IFD0의 첫 Exif 포인터(0x8769, LONG 하나)를 만나면 그 자리에서 Exif IFD도 한 단계만 본다(Pillow의 Exif
    API로 쓰면 방향이 거기 들어간다). 뒤 포인터·GPS·IFD1은 보지 않는다.
  WebP의 EXIF, XMP 방향, IDAT 뒤의 eXIf는 브라우저처럼 무시한다.
- 투명: 보이는 내용과 대비가 나는 단색 위에 합성한다 — 보이는 픽셀이 어두우면 흰 바탕, 밝으면 검은 바탕.
  한계: 투명 바탕 위에 밝은 글자와 어두운 글자가 섞여 있으면 한쪽만 잘 읽힌다.
- 16비트 회색: 255로 잘라 버리지 않고 8비트로 줄인다(tRNS 투명색도 위처럼 합성한다). 1·2·4비트 회색의 tRNS도 합성한다.
- 받지 않는 것(400): 16비트 색(truecolor)에 tRNS 투명색이 있는 PNG — Pillow가 픽셀을 8비트로 줄인 뒤 16비트 투명색과 비교해
  그림이 통째로 투명(빈 그림)이 됐다. 첫 애니메이션 프레임이 아닌 기본 그림이 따로 있는 APNG — 브라우저는 첫 프레임을 보여
  주는데 서버는 기본 그림을 읽었다. 둘 다 스크린샷 도구가 쓰지 않는 형식이다.
EXIF 방향이 없는 불투명 8비트 그림(평가셋·합성 화면은 앱 창 PNG라 대개 이것)은 예전(`convert("RGB")`)과 비트 단위로 같은 배열이 나온다.
방향이 있거나 투명·16비트인 그림은 위 규칙대로 달라진다 — 평가·라벨 도구(`eval/evalset.py`·`data/evalset_label.py`)와
CLI(`cli.py`)는 아직 예전 방식이다.

Pillow가 업로드 내용을 서버 출력에 흘리지 않게 이 모듈을 import할 때 셋을 끈다(계약 8절 — 서버와 작업 프로세스 둘 다 이 모듈을 쓴다):
- `PIL` 로거의 DEBUG: EXIF를 읽으며 태그 값(설명·작성자·GPS 등)을 그대로 찍는다. 루트 로거를 DEBUG로 올려도 INFO에 둔다.
- DecompressionBombWarning: 픽셀 수를 stderr에 찍는다. 그 크기는 아래 해상도 검사가 413으로 거절한다.
- Pillow의 UserWarning: 깨진 EXIF(`Corrupt EXIF data…`, `Truncated File Read`)를 업로드마다 stderr에 찍는다(바이트 수·태그 번호).
  catch_warnings가 아니라 모듈 거르개다 — 시간 제한을 끈 모드는 여러 스레드에서 디코드하고 catch_warnings는 스레드에 안전하지 않다.
"""
from __future__ import annotations

import io
import logging
import re
import struct
import warnings

import numpy as np
from PIL import Image

logging.getLogger("PIL").setLevel(logging.INFO)
warnings.filterwarnings("ignore", category=Image.DecompressionBombWarning)
warnings.filterwarnings("ignore", category=UserWarning, module=r"PIL\.")

FORMATS = ("PNG", "JPEG", "WEBP")
UNREADABLE = "이미지를 읽을 수 없습니다 (PNG·JPEG·WebP만 받습니다)"
UNSUPPORTED_PNG = "이 PNG 형식은 받지 않습니다 — 일반 PNG(8비트, 정지 화면)로 저장해 다시 보내 주세요"
ORIENTATION_TAG = 0x0112
EXIF_IFD_TAG = 0x8769
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# 표지: FF(채움 FF가 앞에 더 있어도 된다) 다음의 바이트. 앞의 군더더기는 search가 건너뛴다. FF00(채운 0)·FF01(TEM)·FFD0~D7(RST)은
# libjpeg가 길이 없이 지나가는 것이라 표지로 잡지 않는다 — 그런 바이트가 길게 이어져도 정규식 안에서 지나간다(예전에는 한 쌍마다
# 파이썬 반복을 돌아 15MB 업로드에 1초 남짓). `\xff+`로 쓰면 끝없는 FF 줄(조작한 업로드)에서 되짚기가 제곱으로 늘어난다
_JPEG_MARKER = re.compile(rb"\xff([^\x00\x01\xd0-\xd7\xff])")
# 찾기를 그만두는 표지: 픽셀 데이터(SOS)·끝(EOI)·두 번째 SOI, 그리고 libjpeg가 픽셀 데이터 앞에서 만나면 그림을 열지 못하는 표지
# (jdmarker.c read_markers의 오류 — 지원하지 않는 SOF5~7·SOF13~15, JPG, DHP, EXP, JPGn, RESn). 그런 파일은 Chrome도 그리지 못하고
# 서버도 받지 않는다(400 또는 413 — Pillow가 그 머리말을 어디까지 읽는지에 달렸다. Pillow가 모르는 RESn은 400) — 예전에는 그
# 표지 뒤 두 바이트를 길이로 읽고 건너뛰어 픽셀 데이터 끝까지 훑었다
_JPEG_WALK_ENDS = frozenset([0xD8, 0xD9, 0xDA, 0xC5, 0xC6, 0xC7, 0xC8, 0xCD, 0xCE, 0xCF, 0xDE, 0xDF,
                             *range(0x02, 0xC0), *range(0xF0, 0xFE)])
_TRANSPOSE = {
    2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_90,
}
_SIXTEEN_BIT = ("I;16", "I;16L", "I;16B", "I;16N")
_ALPHA_MODES = ("RGBA", "LA", "PA")
_SAMPLE_PIXELS = 1_000_000   # 바탕색을 정할 때 보는 픽셀 수 상한(평균만 본다)


class Rejected(Exception):
    """받지 않는 이미지. status·detail이 그대로 HTTP 응답이 된다(detail에 이미지 내용은 들어가지 않는다)."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def too_many_pixels(max_pixels: int) -> str:
    return f"이미지 해상도가 너무 큽니다 (최대 {max_pixels:,}픽셀)"


def decode(data: bytes, max_pixels: int) -> np.ndarray:
    """RGB uint8 (H, W, 3). 받지 않으면 Rejected — 400(형식·손상), 413(해상도)."""
    try:
        img = Image.open(io.BytesIO(data), formats=FORMATS)
    except Image.DecompressionBombError:   # Pillow 자체 상한(약 1.8억 픽셀)도 해상도 문제다
        raise Rejected(413, too_many_pixels(max_pixels)) from None
    except Exception:
        raise Rejected(400, UNREADABLE) from None
    if img.width * img.height > max_pixels:   # 픽셀을 풀기 전에 머리말의 크기로 거른다
        raise Rejected(413, too_many_pixels(max_pixels))
    ihdr = png_ihdr(data) if img.format == "PNG" else None
    if ihdr is not None and _unsupported_png(img, ihdr):
        raise Rejected(400, UNSUPPORTED_PNG)
    try:
        orientation = display_orientation(img, data)   # 픽셀을 풀기 전에 — IDAT 뒤의 eXIf는 브라우저처럼 보지 않는다
        rgb = to_rgb(img, ihdr)
    except Exception:
        raise Rejected(400, UNREADABLE) from None
    if orientation in _TRANSPOSE:
        rgb = rgb.transpose(_TRANSPOSE[orientation])
    return np.asarray(rgb)


def png_ihdr(data: bytes) -> tuple[int, int] | None:
    """PNG 머리말의 (비트 깊이, 색 형식). Pillow는 16비트 색을 8비트로 줄여 열어서 원래 깊이를 알 수 없다."""
    if len(data) < 26 or data[:8] != _PNG_SIGNATURE or data[12:16] != b"IHDR":
        return None
    return data[24], data[25]


def _unsupported_png(img: Image.Image, ihdr: tuple[int, int]) -> bool:
    depth, color = ihdr
    if depth == 16 and color == 2 and "transparency" in img.info:   # 16비트 RGB + tRNS
        return True
    return bool(img.info.get("default_image"))   # APNG의 기본 그림이 첫 프레임이 아니다 — 브라우저는 첫 프레임을 보여 준다


def display_orientation(img: Image.Image, data: bytes) -> int:
    """브라우저(Chrome)가 적용하는 EXIF 방향(1~8). JPEG·PNG만, 그것도 픽셀 데이터를 풀기 전에 있는 EXIF만 원본 바이트에서 찾는다
    (모듈 설명). Pillow의 EXIF(img.info["exif"])는 쓰지 않는다 — PNG는 마지막 eXIf를, JPEG는 `Exif\\0\\0`으로 시작하는 APP1만
    골라 뒤 APP1까지 이어 붙여서 브라우저와 다른 방향이 나왔다(크기가 같은 뒤집기·180도는 박스만 엉뚱한 곳에 찍힌다)."""
    if img.format not in ("JPEG", "MPO", "PNG"):
        return 1
    try:
        tiff = first_png_exif(data) if img.format == "PNG" else first_jpeg_exif(data)
        return exif_orientation(tiff) if tiff else 1
    except (struct.error, IndexError, ValueError):   # 깨진 EXIF — 브라우저도 방향을 못 읽는다
        return 1


def first_png_exif(data: bytes) -> bytes | None:
    """IDAT 앞의 첫 eXIf 청크 내용(TIFF 그대로 — 머리를 떼지 않는다)."""
    at = len(_PNG_SIGNATURE)
    while at + 8 <= len(data):
        length = struct.unpack_from(">I", data, at)[0]
        kind = data[at + 4:at + 8]
        if kind in (b"IDAT", b"IEND"):
            return None
        if kind == b"eXIf":
            return data[at + 8:at + 8 + length]
        at += 12 + length
    return None


def first_jpeg_exif(data: bytes) -> bytes | None:
    """픽셀 데이터(SOS) 앞에서 내용이 `Exif\\0`으로 시작하고 7바이트 이상인 첫 APP1의 TIFF 부분(내용의 일곱째 바이트부터).
    표지는 libjpeg의 next_marker처럼 찾는다(Chrome이 쓴다): 표지 사이의 군더더기 바이트는 건너뛰고, FF00·TEM·RST는 길이 없이
    지나가며, 길이가 2보다 작으면 내용 없이 길이 두 바이트 뒤로 넘어간다. 예전에는 군더더기·FF00·작은 길이에서 찾기를 그만둬,
    Chrome은 뒤 APP1의 방향대로 돌려 보여 주는데 서버는 돌리지 않았다(같은 크기의 뒤집기·180도면 박스가 엉뚱한 곳에 찍힌다).
    libjpeg가 그림을 열지 못하는 표지에서는 그만둔다(_JPEG_WALK_ENDS) — 그 파일은 어차피 받지 않는다(400 또는 413)."""
    at = 2   # SOI(FFD8) 다음
    while True:
        found = _JPEG_MARKER.search(data, at)
        if found is None:
            return None
        marker, at = found.group(1)[0], found.end()
        if marker in _JPEG_WALK_ENDS:
            return None
        if at + 2 > len(data):
            return None
        length = max(struct.unpack_from(">H", data, at)[0] - 2, 0)
        payload = data[at + 2:at + 2 + length]
        if marker == 0xE1 and len(payload) >= 7 and payload[:5] == b"Exif\x00":
            return payload[6:]
        at += 2 + length


def exif_orientation(tiff: bytes) -> int:
    """TIFF의 방향. Chrome처럼 IFD0의 항목을 차례로 보며 방향 태그가 SHORT 하나(형식 3, 개수 1)이고 1~8이며 항목 12바이트가
    다 있는 첫 항목을 믿는다 — 아닌 항목은 건너뛰고 다음을 본다(1도 맞는 값이라 거기서 끝난다). 첫 Exif 포인터는 그 자리에서
    한 단계 들어가 본다(_ifd_orientation). Pillow는 LONG이나 개수 2도 읽고 Exif IFD는 보지 않아서 브라우저와 다르게 돌렸다."""
    if len(tiff) < 8 or tiff[:2] not in (b"II", b"MM"):
        return 1
    order = "<" if tiff[:2] == b"II" else ">"
    if struct.unpack_from(order + "H", tiff, 2)[0] != 42:
        return 1
    return _ifd_orientation(tiff, order, struct.unpack_from(order + "I", tiff, 4)[0], root=True) or 1


def _ifd_orientation(tiff: bytes, order: str, ifd: int, root: bool) -> int | None:
    """IFD 하나에서 믿을 방향(없으면 None). root(IFD0)에서는 첫 Exif 포인터(0x8769, LONG 하나)를 만난 자리에서 그 IFD를 한
    단계만 본다 — 거기서 못 찾았거나 포인터가 엉뚱한 곳을 가리켜도 IFD0의 나머지를 계속 보고, 뒤 포인터는 따라가지 않는다(Chrome
    158 실측). 범위는 여기서 다 확인한다 — 예외로 빠지면 IFD0의 뒤 항목을 못 본다."""
    if ifd + 2 > len(tiff):
        return None
    followed = not root
    for i in range(struct.unpack_from(order + "H", tiff, ifd)[0]):
        at = ifd + 2 + 12 * i
        if at + 12 > len(tiff):   # 잘린 항목 — 여기서 끝이다
            break
        tag, kind, n = struct.unpack_from(order + "HHI", tiff, at)
        if tag == ORIENTATION_TAG and kind == 3 and n == 1:
            value = struct.unpack_from(order + "H", tiff, at + 8)[0]
            if value in _TRANSPOSE or value == 1:
                return value
        elif tag == EXIF_IFD_TAG and kind == 4 and n == 1 and not followed:
            followed = True
            value = _ifd_orientation(tiff, order, struct.unpack_from(order + "I", tiff, at + 8)[0], root=False)
            if value:
                return value
    return None


def to_rgb(img: Image.Image, ihdr: tuple[int, int] | None = None) -> Image.Image:
    """화면에 보이는 대로 읽히는 RGB 그림. ihdr: PNG면 (비트 깊이, 색 형식) — 1·2·4비트 회색의 투명색을 맞추는 데 쓴다."""
    if img.mode in _SIXTEEN_BIT or img.mode == "I":
        gray = _gray_to_8bit(img)
        clear = img.info.get("transparency")
        if not isinstance(clear, int):
            return gray.convert("RGB")
        # 16비트 회색의 tRNS: 이 값인 픽셀이 투명이다. 8비트로 줄이기 전 값으로 맞춘다 — 그대로 두면 투명한 바탕에 저장된 색이
        # 드러나 글자와 같은 색이 될 수 있었다(검은 바탕에 검은 글자)
        return _with_clear_value(gray, np.asarray(img) == clear)
    clear = img.info.get("transparency")
    if ihdr is not None and ihdr[1] == 0 and ihdr[0] in (1, 2, 4) and isinstance(clear, int):
        # 1·2·4비트 회색의 tRNS는 원래 깊이의 값인데 Pillow는 픽셀만 8비트로 늘린다(2비트 1 → 85). 같은 배율로 맞춘다 —
        # 그대로 두면 투명색이 어느 픽셀과도 맞지 않아 투명한 바탕이 회색(85·17)으로 남았다
        gray = img.convert("L")
        return _with_clear_value(gray, np.asarray(gray) == clear * (255 // ((1 << ihdr[0]) - 1)))
    if img.mode in _ALPHA_MODES or "transparency" in img.info:
        return _opaque_or_flattened(img.convert("RGBA"))
    return img.convert("RGB")


def _with_clear_value(gray: Image.Image, clear: np.ndarray) -> Image.Image:
    alpha = Image.fromarray(np.where(clear, np.uint8(0), np.uint8(255)), "L")
    return _opaque_or_flattened(Image.merge("LA", (gray, alpha)).convert("RGBA"))


def _opaque_or_flattened(rgba: Image.Image) -> Image.Image:
    if rgba.getextrema()[3][0] == 255:   # 전부 불투명 — 예전과 같은 결과
        return rgba.convert("RGB")
    return _flatten(rgba)


def _gray_to_8bit(img: Image.Image) -> Image.Image:
    """8비트 회색(L) 그림. 16비트 값은 위 8비트만 남긴다(그냥 바꾸면 255에서 잘려 글자가 뭉개진다).
    원래 자료형 그대로 계산한다 — int64로 넓히면 4천만 픽셀(압축하면 100KB도 안 된다)에서 사본마다 320MB씩 들었다."""
    a = np.asarray(img)
    if img.mode == "I":   # 32비트 정수 — 16비트 범위로 자른 뒤
        a = np.clip(a, 0, 65535)
        if a.max(initial=0) <= 255:
            return Image.fromarray(a.astype(np.uint8), "L")
    return Image.fromarray((a >> 8).astype(np.uint8), "L")


def _flatten(rgba: Image.Image) -> Image.Image:
    """투명한 곳을 보이는 내용과 대비가 나는 단색으로 채운다. 그냥 알파를 버리면 투명 픽셀에 저장된 색(흔히 검정)이 드러나
    검은 글자가 검은 바탕에 묻힌다 — OCR이 빈 그림으로 읽고 가림 없이 200이 나갔다."""
    w, h = rgba.size
    step = max(1, int((w * h / _SAMPLE_PIXELS) ** 0.5))
    sample = rgba.resize((max(1, w // step), max(1, h // step)), Image.Resampling.NEAREST) if step > 1 else rgba
    s = np.asarray(sample, dtype=np.float32)
    weight = s[..., 3]
    total = float(weight.sum())
    luma = s[..., 0] * 0.299 + s[..., 1] * 0.587 + s[..., 2] * 0.114
    mean = float((luma * weight).sum() / total) if total > 0 else 0.0
    bg = 255 if mean < 128 else 0
    return Image.alpha_composite(Image.new("RGBA", rgba.size, (bg, bg, bg, 255)), rgba).convert("RGB")
