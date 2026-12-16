"""업로드 디코드(server/decode.py): 브라우저가 보여 주는 그림과 같은 방향·같은 글자 대비로 OCR에 넣는다."""
import io
import logging
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import numpy as np
import pytest
from PIL import ExifTags, Image, ImageOps

from pixelclean.server.decode import UNREADABLE, UNSUPPORTED_PNG, Rejected, _gray_to_8bit, decode, first_jpeg_exif

LIMIT = 40_000_000
ROOT = Path(__file__).resolve().parents[1]
SIGNATURE = b"\x89PNG\r\n\x1a\n"


def chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def png_header_only(width: int, height: int) -> bytes:
    """머리말(IHDR)만 크고 픽셀 데이터는 없는 PNG — 해상도 검사가 픽셀을 풀기 전에 도는지 본다."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"\x00")) + chunk(b"IEND", b"")


def encode(img: Image.Image, fmt: str, **kw) -> bytes:
    buf = io.BytesIO()
    img.save(buf, fmt, **kw)
    return buf.getvalue()


def exif_bytes(orientation: int) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = orientation
    return exif.tobytes()


def handmade_png(width: int, height: int, depth: int, color: int, rows: bytes, *before_idat: bytes) -> bytes:
    """Pillow가 쓰지 못하는 PNG(16비트 색, 1·2·4비트 회색 + tRNS)를 손으로 만든다. rows: 필터 바이트가 붙은 줄들."""
    ihdr = struct.pack(">IIBBBBB", width, height, depth, color, 0, 0, 0)
    return (SIGNATURE + chunk(b"IHDR", ihdr) + b"".join(before_idat) + chunk(b"IDAT", zlib.compress(rows))
            + chunk(b"IEND", b""))


def gray_rows(pixels: np.ndarray, depth: int) -> bytes:
    """원래 깊이의 회색 값 → 줄마다 필터 바이트(0) + 비트를 채운 바이트."""
    per = 8 // depth
    out = bytearray()
    for row in pixels:
        out.append(0)
        for i in range(0, len(row), per):
            byte = 0
            for j in range(per):
                byte = (byte << depth) | (int(row[i + j]) if i + j < len(row) else 0)
            out.append(byte)
    return bytes(out)


def tiff_exif(tag_type: int, count: int, value: bytes, order: bytes = b"II") -> bytes:
    """방향 태그 하나만 든 EXIF(TIFF IFD0). value: 4바이트 값 칸 그대로."""
    e = "<" if order == b"II" else ">"
    entry = struct.pack(e + "HHI", 0x0112, tag_type, count) + value
    return order + struct.pack(e + "HI", 42, 8) + struct.pack(e + "H", 1) + entry + struct.pack(e + "I", 0)


def marked(size=(40, 20)) -> Image.Image:
    """방향을 알아볼 수 있게 왼쪽 위만 빨간 그림."""
    img = Image.new("RGB", size, "white")
    img.paste((255, 0, 0), (0, 0, 10, 5))
    return img


def red_corner(out: np.ndarray) -> str:
    """디코드한 그림에서 빨간 표시가 있는 모서리(TL·TR·BL·BR)와 크기 — 크기가 같은 뒤집기·180도도 가려낸다."""
    red = (out[..., 0] > 180) & (out[..., 1] < 120) & (out[..., 2] < 120)
    ys, xs = np.nonzero(red)
    h, w = red.shape
    return f"{w}x{h}:" + ("T" if ys.mean() < h / 2 else "B") + ("L" if xs.mean() < w / 2 else "R")


def ifd_body(entries, order: bytes = b"II") -> bytes:
    """IFD 하나: 항목 수 + 항목들 + 다음 IFD(0). entries: (태그, 형식, 개수, 값) — 값은 SHORT면 정수(값 칸 4바이트 중 앞
    2바이트), 아니면 4바이트 그대로."""
    e = "<" if order == b"II" else ">"
    out = struct.pack(e + "H", len(entries))
    for tag, kind, count, value in entries:
        cell = struct.pack(e + "HH", value, 0) if isinstance(value, int) else value
        out += struct.pack(e + "HHI", tag, kind, count) + cell
    return out + struct.pack(e + "I", 0)


def ifd(entries, order: bytes = b"II", cut: int = 0) -> bytes:
    """IFD0 하나만 든 TIFF(항목은 ifd_body와 같은 꼴). cut: 끝에서 잘라 낼 바이트 수(잘린 항목)."""
    e = "<" if order == b"II" else ">"
    out = order + struct.pack(e + "HI", 42, 8) + ifd_body(entries, order)
    return out[:len(out) - cut]


def pointer(where: int, tag: int = 0x8769, kind: int = 4, order: bytes = b"II"):
    """다른 IFD를 가리키는 항목. 기본은 Exif IFD 포인터(0x8769, LONG 하나). 0x8825는 GPS IFD."""
    e = "<" if order == b"II" else ">"
    return (tag, kind, 1, struct.pack(e + "HH", where, 0) if kind == 3 else struct.pack(e + "I", where))


def two_ifds(first, second, order: bytes = b"II") -> bytes:
    """IFD0과 바로 뒤의 IFD 하나. first: 뒤 IFD의 위치 → IFD0의 항목들(그 위치를 가리키는 포인터를 넣는다)."""
    e = "<" if order == b"II" else ">"
    at = 8 + len(ifd_body(first(0), order))
    return order + struct.pack(e + "HI", 42, 8) + ifd_body(first(at), order) + ifd_body(second, order)


def pillow_exif_ifd(orientation: int) -> bytes:
    """Pillow의 Exif API로 방향을 Exif IFD에 쓴 EXIF(`exif.get_ifd(IFD.Exif)[Orientation] = v`) — IFD0에는 방향이 없다."""
    exif = Image.Exif()
    exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.Orientation] = orientation
    exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.DateTimeOriginal] = "2026:12:04 10:00:00"
    return exif.tobytes()


def orient(value: int, kind: int = 3, count: int = 1, order: bytes = b"II"):
    if kind == 4:   # LONG
        return (0x0112, 4, count, struct.pack("<I" if order == b"II" else ">I", value))
    return (0x0112, kind, count, value)


DESCRIPTION = (0x010E, 2, 4, b"abc\x00")   # 방향이 아닌 태그(ImageDescription)


def app1(payload: bytes) -> bytes:
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def jpeg_with_app1(*payloads: bytes) -> bytes:
    """EXIF 없는 JPEG의 SOI 바로 뒤에 APP1들을 차례로 넣는다(Pillow는 `Exif\\0\\0`으로 시작하는 것만, 그것도 이어 붙여 읽는다)."""
    plain = encode(marked(), "JPEG", quality=95)
    return plain[:2] + b"".join(app1(p) for p in payloads) + plain[2:]


def jpeg_after_app0(*parts: bytes, app0_delta: int = 0) -> bytes:
    """EXIF 없는 JPEG의 APP0(JFIF) 바로 뒤에 바이트를 그대로 넣는다 — 표지 사이의 군더더기·FF00·길이가 2보다 작은 표지.
    app0_delta: APP0의 길이를 그만큼 틀리게 적는다(버그 있는 기록기)."""
    plain = encode(marked(), "JPEG", quality=95)
    assert plain[2:4] == b"\xff\xe0"
    length = struct.unpack(">H", plain[4:6])[0]
    end = 4 + length
    return plain[:4] + struct.pack(">H", length + app0_delta) + plain[6:end] + b"".join(parts) + plain[end:]


def png_with_exif(content: bytes) -> bytes:
    """IDAT 앞에 eXIf 청크 하나(내용 그대로 — Pillow로 쓰면 `Exif\\0\\0` 머리를 떼 버린다)."""
    plain = encode(marked(), "PNG")
    at = plain.index(b"IDAT") - 4
    return plain[:at] + chunk(b"eXIf", content) + plain[at:]


EXIF = b"Exif\x00\x00"
O3 = EXIF + ifd([orient(3)])   # 맞는 EXIF APP1 내용 — 180도(크기가 같아 박스만 엉뚱한 곳에 찍힌다)
O6 = EXIF + ifd([orient(6)])
# (이름, 파일, Chrome 158이 그린 모양) — 모양은 Chrome의 <img>·createImageBitmap 둘 다로 확인한 값(2026-12-04·05)
BROWSER_ORIENTATION_CASES = [
    ("png eXIf with a JPEG-style header, o3", lambda: png_with_exif(EXIF + ifd([orient(3)], b"MM")), "40x20:TL"),
    ("png eXIf with a JPEG-style header, o6", lambda: png_with_exif(EXIF + ifd([orient(6)], b"MM")), "40x20:TL"),
    ("png eXIf bare TIFF, o3", lambda: png_with_exif(ifd([orient(3)], b"MM")), "40x20:BR"),
    ("jpeg APP1 Exif\\0\\xff, o3", lambda: jpeg_with_app1(b"Exif\x00\xff" + ifd([orient(3)])), "40x20:BR"),
    ("jpeg APP1 Exif\\0\\xff, o6", lambda: jpeg_with_app1(b"Exif\x00\xff" + ifd([orient(6)])), "20x40:TR"),
    ("jpeg first Exif\\0\\xff o6, then Exif\\0\\0 o1",
     lambda: jpeg_with_app1(b"Exif\x00\xff" + ifd([orient(6)]), EXIF + ifd([orient(1)])), "20x40:TR"),
    ("jpeg first Exif\\0\\0 o1, then Exif\\0\\xff o6",
     lambda: jpeg_with_app1(EXIF + ifd([orient(1)]), b"Exif\x00\xff" + ifd([orient(6)])), "40x20:TL"),
    ("jpeg first EXIF has no orientation — the second is not read",
     lambda: jpeg_with_app1(EXIF + ifd([DESCRIPTION]), b"Exif\x00\xff" + ifd([orient(6)])), "40x20:TL"),
    ("jpeg an XMP APP1 first, then EXIF o6",
     lambda: jpeg_with_app1(b"http://ns.adobe.com/xap/1.0/\x00<x/>", EXIF + ifd([orient(6)])), "20x40:TR"),
    ("jpeg lowercase exif\\0\\0, o6", lambda: jpeg_with_app1(b"exif\x00\x00" + ifd([orient(6)])), "40x20:TL"),
    ("jpeg LONG o6 then SHORT o6", lambda: jpeg_with_app1(EXIF + ifd([orient(6, kind=4), orient(6)])), "20x40:TR"),
    ("jpeg SHORT o9 then SHORT o6", lambda: jpeg_with_app1(EXIF + ifd([orient(9), orient(6)])), "20x40:TR"),
    ("jpeg SHORT count 2 then SHORT o6", lambda: jpeg_with_app1(EXIF + ifd([orient(6, count=2), orient(6)])), "20x40:TR"),
    ("jpeg SHORT o1 then SHORT o6", lambda: jpeg_with_app1(EXIF + ifd([orient(1), orient(6)])), "40x20:TL"),
    ("jpeg orientation entry cut to 10 bytes", lambda: jpeg_with_app1(EXIF + ifd([orient(6)], cut=6)), "40x20:TL"),
    ("png orientation entry cut to 10 bytes", lambda: png_with_exif(ifd([orient(6)], cut=6)), "40x20:TL"),
    ("png LONG o6 then SHORT o6", lambda: png_with_exif(ifd([orient(6, kind=4), orient(6)])), "20x40:TR"),
    # 2026-12-05 — Exif IFD의 방향: IFD0의 첫 Exif 포인터(LONG 하나)를 만난 자리에서 한 단계 본다(Pillow의 Exif API가 쓰는 꼴)
    ("jpeg Pillow Exif API, o3 in the Exif IFD",
     lambda: encode(marked(), "JPEG", quality=95, exif=pillow_exif_ifd(3)), "40x20:BR"),
    ("png Pillow Exif API, o3 in the Exif IFD", lambda: encode(marked(), "PNG", exif=pillow_exif_ifd(3)), "40x20:BR"),
    ("jpeg Pillow Exif API, o6 in the Exif IFD",
     lambda: encode(marked(), "JPEG", quality=95, exif=pillow_exif_ifd(6)), "20x40:TR"),
    ("jpeg SHORT o9, then Exif IFD with o3",
     lambda: jpeg_with_app1(EXIF + two_ifds(lambda at: [orient(9), pointer(at)], [orient(3)])), "40x20:BR"),
    ("png MM LONG o6, then Exif IFD with o3", lambda: png_with_exif(two_ifds(
        lambda at: [orient(6, kind=4, order=b"MM"), pointer(at, order=b"MM")], [orient(3)], b"MM")), "40x20:BR"),
    ("jpeg SHORT o1 before the Exif IFD with o3",
     lambda: jpeg_with_app1(EXIF + two_ifds(lambda at: [orient(1), pointer(at)], [orient(3)])), "40x20:TL"),
    ("jpeg Exif IFD without an orientation, then SHORT o3 in IFD0",
     lambda: jpeg_with_app1(EXIF + two_ifds(lambda at: [pointer(at), orient(3)], [DESCRIPTION])), "40x20:BR"),
    ("jpeg Exif IFD pointer out of range, then SHORT o3 in IFD0",
     lambda: jpeg_with_app1(EXIF + ifd([pointer(0xFFFF), orient(3)])), "40x20:BR"),
    ("jpeg only the first Exif IFD pointer is followed",
     lambda: jpeg_with_app1(EXIF + two_ifds(lambda at: [pointer(0xFFFF), pointer(at)], [orient(3)])), "40x20:TL"),
    ("jpeg a SHORT-typed Exif IFD pointer is not followed",
     lambda: jpeg_with_app1(EXIF + two_ifds(lambda at: [pointer(at, kind=3)], [orient(3)])), "40x20:TL"),
    ("jpeg a SHORT-typed pointer does not use up the first pointer",
     lambda: jpeg_with_app1(EXIF + two_ifds(lambda at: [pointer(at, kind=3), pointer(at)], [orient(3)])), "40x20:BR"),
    ("jpeg Exif IFD pointer back to IFD0 is visited once", lambda: jpeg_with_app1(EXIF + ifd([pointer(8), orient(3)])),
     "40x20:BR"),
    ("png MM GPS IFD is not visited", lambda: png_with_exif(two_ifds(
        lambda at: [pointer(at, tag=0x8825, order=b"MM")], [orient(3)], b"MM")), "40x20:TL"),
    # 표지 사이의 군더더기·FF00·길이가 2보다 작은 표지 — libjpeg(Chrome)는 건너뛰고 뒤 APP1의 방향을 쓴다
    ("jpeg junk bytes after APP0, then APP1 o3", lambda: jpeg_after_app0(b"\x00\x00\x00", app1(O3)), "40x20:BR"),
    ("jpeg junk bytes after APP0, then APP1 o6", lambda: jpeg_after_app0(b"abc", app1(O6)), "20x40:TR"),
    ("jpeg FF00 after APP0, then APP1 o3", lambda: jpeg_after_app0(b"\xff\x00", app1(O3)), "40x20:BR"),
    ("jpeg RST0 after APP0, then APP1 o3", lambda: jpeg_after_app0(b"\xff\xd0", app1(O3)), "40x20:BR"),
    ("jpeg APP3 with length 0, then APP1 o3", lambda: jpeg_after_app0(b"\xff\xe3\x00\x00", app1(O3)), "40x20:BR"),
    ("jpeg APP1 with length 1, then APP1 o3", lambda: jpeg_after_app0(b"\xff\xe1\x00\x01", app1(O3)), "40x20:BR"),
    ("jpeg APP0 length 2 too small, then APP1 o3", lambda: jpeg_after_app0(app1(O3), app0_delta=-2), "40x20:BR"),
    ("jpeg APP0 length 2 too large swallows the APP1 marker",
     lambda: jpeg_after_app0(app1(O3), app0_delta=2), "40x20:TL"),
    # 6바이트 이하의 `Exif\0` APP1은 없는 것으로 본다 — 뒤 EXIF가 정한다(7바이트부터는 첫 것이 정한다, 위)
    ("jpeg first APP1 Exif\\0 (5 bytes), then o3", lambda: jpeg_with_app1(b"Exif\x00", O3), "40x20:BR"),
    ("jpeg first APP1 Exif\\0\\0 (6 bytes), then o3", lambda: jpeg_with_app1(EXIF, O3), "40x20:BR"),
    ("jpeg first APP1 Exif\\0A (6 bytes), then o3", lambda: jpeg_with_app1(b"Exif\x00A", O3), "40x20:BR"),
    ("jpeg first APP1 Exif\\0\\0 + 1 byte, then o3", lambda: jpeg_with_app1(EXIF + b"I", O3), "40x20:TL"),
]


def test_opaque_images_decode_exactly_as_before():
    """EXIF 방향이 없는 불투명 8비트 그림(평가셋·합성 화면의 앱 창 PNG)은 예전 convert("RGB")와 비트 단위로 같다 —
    탐지 수치가 바뀌지 않는다. 받는 세 형식과 흔한 모드를 다 본다."""
    rng = np.random.default_rng(1)
    rgb = Image.fromarray(rng.integers(0, 256, (30, 50, 3), dtype=np.uint8))
    palette = Image.fromarray(rng.integers(0, 100, (30, 50), dtype=np.uint8), "P")   # 0~99번 색만 쓴다
    palette.putpalette(rng.integers(0, 256, 768, dtype=np.uint8).tobytes())
    cases = {
        "PNG": encode(rgb, "PNG"), "JPEG": encode(rgb, "JPEG", quality=90),
        "gray PNG": encode(rgb.convert("L"), "PNG"), "gray JPEG": encode(rgb.convert("L"), "JPEG"),
        "opaque RGBA PNG": encode(rgb.convert("RGBA"), "PNG"),   # 알파가 있어도 전부 불투명이면 그대로
        "opaque LA PNG": encode(rgb.convert("LA"), "PNG"), "1-bit PNG": encode(rgb.convert("1"), "PNG"),
        "palette PNG": encode(palette, "PNG"),                    # pngquant·TinyPNG 출력
        "palette PNG, unused clear index": encode(palette, "PNG", transparency=200),
        "CMYK JPEG": encode(rgb.convert("CMYK"), "JPEG"),
        "lossless WebP": encode(rgb, "WEBP", lossless=True), "lossy WebP": encode(rgb, "WEBP", quality=80),
        "opaque RGBA WebP": encode(rgb.convert("RGBA"), "WEBP", lossless=True),
    }
    for name, data in cases.items():
        want = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))
        assert np.array_equal(decode(data, LIMIT), want), name


def test_dark_text_on_a_transparent_background_stays_readable():
    """투명 픽셀에 저장된 색(검정)이 드러나 검은 글자가 묻히던 문제 — 보이는 내용이 어두우면 흰 바탕에 합성한다."""
    a = np.zeros((20, 60, 4), dtype=np.uint8)   # 투명한 검정
    a[5:15, 10:50] = (0, 0, 0, 255)               # 불투명한 검은 글자
    data = encode(Image.fromarray(a, "RGBA"), "PNG")
    assert np.asarray(Image.open(io.BytesIO(data)).convert("RGB")).max() == 0   # 예전: 전부 검정
    out = decode(data, LIMIT)
    assert (out[0, 0] == 255).all() and (out[10, 20] == 0).all()


def test_light_text_on_a_transparent_background_gets_a_dark_backdrop():
    a = np.zeros((20, 60, 4), dtype=np.uint8)
    a[..., :3] = 255                              # 투명한 흰색
    a[5:15, 10:50] = (255, 255, 255, 255)         # 불투명한 흰 글자
    out = decode(encode(Image.fromarray(a, "RGBA"), "PNG"), LIMIT)
    assert (out[0, 0] == 0).all() and (out[10, 20] == 255).all()


def test_palette_transparency_is_flattened_too():
    p = Image.new("P", (60, 20), 0)
    p.putpalette([0, 0, 0, 0, 0, 0] + [0] * 762)
    p.paste(1, (10, 5, 50, 15))
    out = decode(encode(p, "PNG", transparency=0), LIMIT)
    assert (out[0, 0] == 255).all() and (out[10, 20] == 0).all()


def test_sixteen_bit_gray_is_scaled_not_clipped():
    """16비트 회색을 그냥 바꾸면 255에서 잘려 밝은 글자와 바탕이 같은 흰색이 됐다."""
    a = np.array([[0, 30000, 65535]], dtype=np.uint16)
    out = decode(encode(Image.fromarray(a), "PNG"), LIMIT)
    assert out[0, :, 0].tolist() == [0, 30000 >> 8, 255]


def test_gray_with_alpha_is_flattened_too():
    a = np.zeros((20, 60, 2), dtype=np.uint8)    # 투명한 검정
    a[5:15, 10:50] = (0, 255)                      # 불투명한 검은 글자
    out = decode(encode(Image.fromarray(a, "LA"), "PNG"), LIMIT)
    assert (out[0, 0] == 255).all() and (out[10, 20] == 0).all()


@pytest.mark.parametrize("depth", [2, 4])
def test_low_bit_gray_transparency_is_matched_at_its_own_depth(depth):
    """1·2·4비트 회색의 tRNS 값은 원래 깊이의 값인데 Pillow는 픽셀만 8비트로 늘린다(2비트 1 → 85). 같은 배율로 맞춘다 —
    예전에는 투명색이 어느 픽셀과도 맞지 않아 투명한 바탕이 저장된 회색(85·17)으로 남았다."""
    a = np.ones((20, 64), dtype=np.uint8)        # 바탕: 값 1(어두운 회색으로 저장), 투명
    a[5:15, 8:56] = 0                              # 글자: 검정, 불투명
    data = handmade_png(64, 20, depth, 0, gray_rows(a, depth), chunk(b"tRNS", struct.pack(">H", 1)))
    out = decode(data, LIMIT)
    assert (out[0, 0] == 255).all() and (out[10, 20] == 0).all()


def test_one_bit_gray_transparency_is_flattened():
    a = np.zeros((4, 16), dtype=np.uint8)        # 바탕: 투명한 검정
    a[1:3, 4:12] = 1                               # 글자: 흰색
    out = decode(handmade_png(16, 4, 1, 0, gray_rows(a, 1), chunk(b"tRNS", struct.pack(">H", 0))), LIMIT)
    assert (out[0, 0] == 0).all() and (out[2, 6] == 255).all()   # 밝은 글자 → 검은 바탕


def test_sixteen_bit_color_with_a_transparent_color_is_refused():
    """Pillow는 16비트 색을 8비트로 줄여 열면서 tRNS는 16비트 값 그대로 둔다 — 비교가 어긋나 그림이 엉뚱하게 투명해졌다.
    스크린샷 도구가 쓰지 않는 형식이라 400으로 받지 않는다(투명색이 없으면 그대로 읽는다)."""
    rows = b"".join(b"\x00" + struct.pack(">HHH", 0xFFFF, 0xFFFF, 0xFFFF) * 8 for _ in range(4))
    plain = decode(handmade_png(8, 4, 16, 2, rows), LIMIT)
    assert plain.shape == (4, 8, 3) and (plain == 255).all()
    with pytest.raises(Rejected) as e:
        decode(handmade_png(8, 4, 16, 2, rows, chunk(b"tRNS", struct.pack(">HHH", 0, 0, 0))), LIMIT)
    assert e.value.status == 400 and e.value.detail == UNSUPPORTED_PNG


def test_an_apng_with_a_separate_default_image_is_refused():
    """브라우저는 APNG의 첫 애니메이션 프레임을 보여 준다. 기본 그림(IDAT)이 애니메이션 밖에 따로 있으면 Pillow는 그것을
    읽었다 — 박스를 다른 그림에 찍었다. 기본 그림이 첫 프레임인 흔한 APNG는 첫 프레임 그대로 읽는다."""
    shown = Image.new("RGB", (40, 20), "black")
    with pytest.raises(Rejected) as e:
        decode(encode(marked(), "PNG", save_all=True, append_images=[shown], default_image=True), LIMIT)
    assert e.value.status == 400 and e.value.detail == UNSUPPORTED_PNG
    first_frame = encode(marked(), "PNG", save_all=True, append_images=[shown])
    assert np.array_equal(decode(first_frame, LIMIT), np.asarray(marked()))


def test_wide_gray_is_clipped_to_sixteen_bits_and_scaled():
    """32비트 회색(mode I)은 16비트 범위로 자른 뒤 줄인다. 8비트 범위 값뿐이면 그대로 둔다."""
    wide = Image.fromarray(np.array([[-5, 0, 200, 30000, 70000]], dtype=np.int32))
    assert wide.mode == "I" and np.asarray(_gray_to_8bit(wide)).tolist() == [[0, 0, 0, 117, 255]]
    narrow = Image.fromarray(np.array([[0, 100, 255]], dtype=np.int32))
    assert np.asarray(_gray_to_8bit(narrow)).tolist() == [[0, 100, 255]]


def test_sixteen_bit_gray_transparency_is_flattened_too():
    """16비트 회색의 tRNS 투명색. 투명한 바탕(0)과 어두운 글자(0x00FF)가 8비트로 줄면 둘 다 0 — 그대로면 전부 검정이었다."""
    a = np.zeros((20, 60), dtype=np.uint16)
    a[5:15, 10:50] = 0x00FF
    data = encode(Image.fromarray(a), "PNG", transparency=0)
    assert Image.open(io.BytesIO(data)).info.get("transparency") == 0
    out = decode(data, LIMIT)
    assert (out[0, 0] == 255).all() and (out[10, 20] == 0).all()


def test_pillow_never_logs_upload_metadata(caplog):
    """루트 로거를 DEBUG로 올려도 Pillow가 EXIF 값(설명·작성자·GPS 등)을 로그에 찍지 않는다(계약 8절)."""
    exif = Image.Exif()
    exif[0x0112] = 1
    exif[0x010E] = "ZQXMARKER-description"        # ImageDescription
    for fmt in ("PNG", "JPEG"):
        data = encode(marked(), fmt, exif=exif.tobytes())
        with caplog.at_level(logging.DEBUG):
            decode(data, LIMIT)
    assert "ZQXMARKER" not in caplog.text


def test_the_pillow_size_warning_never_reaches_the_console():
    """Pillow는 서버 상한보다 큰 그림에 픽셀 수 경고를 stderr로 찍는다(로그 허용 목록 밖). 413은 decode가 낸다.
    pytest는 경고 필터를 테스트마다 갈아 끼우므로 새 프로세스에서 본다."""
    code = ("import sys; sys.path.insert(0, 'tests'); from test_decode import png_header_only\n"
            "from pixelclean.server.decode import Rejected, decode\n"
            "try:\n    decode(png_header_only(10000, 10000), 40_000_000)\n"
            "except Rejected as e:\n    print(e.status)\n")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert out.stdout.strip() == "413" and "DecompressionBomb" not in out.stderr, out.stderr[-2000:]


def test_pillow_exif_warnings_never_reach_the_console():
    """깨진 EXIF가 든 JPEG를 열면 Pillow가 UserWarning(`Truncated File Read`, `Corrupt EXIF data…` — 바이트 수·태그 번호)을
    업로드마다 stderr에 찍었다(로그 허용 목록 밖). 위처럼 새 프로세스에서 본다."""
    code = ("import struct, sys; sys.path.insert(0, 'tests')\n"
            "from test_decode import DESCRIPTION, EXIF, app1, ifd, jpeg_after_app0, orient\n"
            "from pixelclean.server.decode import decode\n"
            "far = (0x011A, 5, 1, struct.pack('<I', 0xFFF0))   # XResolution 값이 파일 밖\n"
            "for payload in (EXIF + ifd([far, orient(1)]), EXIF + ifd([orient(1), DESCRIPTION], cut=6)):\n"
            "    print(decode(jpeg_after_app0(app1(payload)), 40_000_000).shape)\n")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert out.stdout.split() == ["(20,", "40,", "3)"] * 2 and "Warning" not in out.stderr, out.stdout + out.stderr[-2000:]


@pytest.mark.parametrize("orientation", range(1, 9))
def test_jpeg_exif_orientation_matches_the_browser(orientation):
    """브라우저는 JPEG의 EXIF 방향대로 돌려 보여 주고 프론트는 그 그림 위에 박스를 그린다 — 같은 좌표계여야 한다."""
    data = encode(marked(), "JPEG", quality=95, exif=exif_bytes(orientation))
    want = np.asarray(ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB"))
    out = decode(data, LIMIT)
    assert out.shape == want.shape and np.array_equal(out, want)
    assert out.shape[:2] == ((40, 20) if orientation >= 5 else (20, 40))


def test_png_exif_orientation_counts_only_before_the_pixels():
    """PNG eXIf는 픽셀 데이터(IDAT) 앞에 있을 때만 브라우저가 적용한다."""
    before = encode(marked(), "PNG", exif=exif_bytes(6))
    assert decode(before, LIMIT).shape[:2] == (40, 20)
    plain = encode(marked(), "PNG")
    after = plain[:-12] + chunk(b"eXIf", exif_bytes(6)[6:]) + plain[-12:]   # IEND 바로 앞
    assert decode(after, LIMIT).shape[:2] == (20, 40)


@pytest.mark.parametrize("order", [b"II", b"MM"])
@pytest.mark.parametrize("tag_type, count, value, turned", [
    (3, 1, 6, True),     # SHORT 하나 — 브라우저가 돌린다
    (4, 1, 6, False),    # LONG — Pillow는 읽지만 Chrome은 무시한다
    (3, 2, 6, False),    # 값이 둘
    (3, 1, 9, False),    # 1~8 밖
])
def test_only_an_orientation_the_browser_trusts_is_applied(order, tag_type, count, value, turned):
    """Chrome은 IFD0의 방향 태그가 SHORT 하나이고 1~8일 때만 돌린다. 좌우·상하 뒤집기·180도는 크기가 같아 테스트·로그로는
    안 보이고 박스만 엉뚱한 곳에 찍힌다 — 형식이 다른 태그는 브라우저처럼 무시한다."""
    e = "<" if order == b"II" else ">"
    cell = struct.pack(e + "HH", value, value if count == 2 else 0) if tag_type == 3 else struct.pack(e + "I", value)
    raw = tiff_exif(tag_type, count, cell, order)
    for fmt in ("JPEG", "PNG"):
        out = decode(encode(marked(), fmt, exif=b"Exif\x00\x00" + raw), LIMIT)
        assert out.shape[:2] == ((40, 20) if turned else (20, 40)), fmt


def test_png_uses_the_first_exif_like_the_browser():
    """eXIf가 둘이면 Chrome은 첫 것을, Pillow는 마지막 것을 쓴다 — 브라우저를 따른다."""
    plain = encode(marked(), "PNG")
    at = plain.index(b"IDAT") - 4
    one, six = exif_bytes(1)[6:], exif_bytes(6)[6:]
    assert decode(plain[:at] + chunk(b"eXIf", six) + chunk(b"eXIf", one) + plain[at:], LIMIT).shape[:2] == (40, 20)
    assert decode(plain[:at] + chunk(b"eXIf", one) + chunk(b"eXIf", six) + plain[at:], LIMIT).shape[:2] == (20, 40)


@pytest.mark.parametrize("name, build, browser", BROWSER_ORIENTATION_CASES, ids=[c[0] for c in BROWSER_ORIENTATION_CASES])
def test_the_exif_the_browser_reads_decides_the_orientation(name, build, browser):
    """어느 EXIF를 보고 그 안의 어느 항목을 믿는지가 Chrome과 같다. 크기가 같은 뒤집기·180도는 테스트·로그로는 안 보이고
    박스만 엉뚱한 곳에 찍혀 시크릿이 드러난다. 기대값은 같은 파일을 Chrome 158의 <img>와 createImageBitmap(프론트가 칠해
    내보내는 그림)에 그려 얻었다 — 예전 서버는 처음 17개 중 11개(머리 붙은 PNG eXIf, 여섯째 바이트가 0이 아닌 APP1, 건너뛸 항목,
    잘린 항목)에서, 직전 서버는 2026-12-05에 더한 25개 중 15개(Exif IFD의 방향, 표지 사이 군더더기·FF00·작은 길이, 6바이트
    이하 Exif APP1)에서 달랐다."""
    assert red_corner(decode(build(), LIMIT)) == browser


@pytest.mark.parametrize("marker", [0xF0, 0xF7, 0xFD, 0xC8, 0xC5, 0xCF, 0xDE, 0xDF, 0x02, 0x40, 0xBF])
def test_the_walk_stops_at_a_marker_libjpeg_cannot_open(marker):
    """libjpeg(Chrome·Pillow 둘 다 쓴다)는 픽셀 데이터 앞의 JPGn·지원하지 않는 SOF·RESn 등을 만나면 그림을 열지 못한다 — Chrome은
    깨진 그림, 서버는 400이다. EXIF 찾기도 거기서 그만둔다 — 예전에는 그 표지 뒤 두 바이트를 길이로 읽고 건너뛰어 뒤 APP1을
    찾거나 픽셀 데이터 끝까지 훑었다."""
    data = jpeg_after_app0(bytes([0xFF, marker]) + b"\x00\x04\x00\x00", app1(O6))
    assert first_jpeg_exif(data) is None
    with pytest.raises(Rejected) as e:
        decode(data, LIMIT)
    assert e.value.status == 400


@pytest.mark.parametrize("filler", [b"\xff\x00", b"\xff\x01", b"\xff\xd0", b"\xff\xd7", b"\xff\xff\xff\x01", b"\xff\x01\xff\xd3"])
def test_markers_without_a_length_are_passed_over_like_libjpeg(filler):
    """FF00(채운 0)·TEM(FF01)·RST(FFD0~D7)은 libjpeg가 길이 없이 지나간다 — 뒤 두 바이트를 길이로 읽으면 바로 뒤 APP1을 건너뛴다."""
    assert first_jpeg_exif(jpeg_after_app0(filler, app1(O6))) == O6[6:]


def test_a_long_filler_run_or_a_bad_marker_does_not_make_the_walk_long(monkeypatch):
    """조작한 업로드로 EXIF 찾기를 오래 붙잡지 못한다(분석은 한 번에 한 건이라 뒤 요청이 기다린다): 찾기는 군더더기 바이트 수가
    아니라 구간 수만큼 돈다. 예전에는 FF00·RST 쌍마다 한 번 돌았고(15MB에 약 0.6초), JPGn 표지 뒤를 길이로 건너뛰면 픽셀 데이터
    끝까지 훑었다(약 1초). 시간 대신 찾은 횟수를 센다 — 느린 기기에서도 같은 결과다."""
    import pixelclean.server.decode as decoding

    class Counted:
        def __init__(self, pattern):
            self.pattern, self.calls = pattern, 0

        def search(self, data, pos):
            self.calls += 1
            return self.pattern.search(data, pos)
    filler = b"\xff\x00" * 50_000 + b"\xff\xd0" * 50_000
    for data, found in ((jpeg_after_app0(filler, app1(O6)), True),                 # 군더더기 뒤의 APP1을 찾는다
                        (jpeg_after_app0(b"\xff\xf0\x04\x00", filler), False)):   # JPGn에서 그만둔다
        counted = Counted(decoding._JPEG_MARKER)
        monkeypatch.setattr(decoding, "_JPEG_MARKER", counted)
        assert (first_jpeg_exif(data) is not None) is found
        assert counted.calls <= 3, counted.calls


def test_webp_exif_orientation_is_ignored_like_the_browser():
    data = encode(marked(), "WEBP", lossless=True, exif=exif_bytes(6))
    if "exif" not in Image.open(io.BytesIO(data)).info:
        pytest.skip("이 Pillow의 WebP는 EXIF를 쓰지 않는다")
    assert decode(data, LIMIT).shape[:2] == (20, 40)


@pytest.mark.parametrize("fmt", ["GIF", "BMP", "TIFF", "ICO", "PPM"])
def test_other_formats_are_refused(fmt):
    with pytest.raises(Rejected) as e:
        decode(encode(Image.new("RGB", (16, 16), "white"), fmt), LIMIT)
    assert e.value.status == 400 and e.value.detail == UNREADABLE


def test_damaged_and_huge_images():
    with pytest.raises(Rejected) as e:
        decode(encode(marked(), "PNG")[:60], LIMIT)    # 잘린 파일
    assert e.value.status == 400
    for size in ((7000, 7000), (20000, 20000)):        # 서버 상한 / Pillow 자체 상한(DecompressionBombError)
        with pytest.raises(Rejected) as e:
            decode(png_header_only(*size), LIMIT)
        assert e.value.status == 413
