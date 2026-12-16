"""명령행 도구(cli.py)의 출력 불변식: 단색 박스, 새 캔버스(원본 메타데이터를 가져가지 않는다), scan은 값을 출력하지 않는다."""
import io
import json

import numpy as np
from PIL import Image, PngImagePlugin

from pixelclean import cli
from pixelclean.data.synth.fakes import Fakes
from pixelclean.schema import DetectedBox

PAT = Fakes(5).github_pat()
BG = (200, 210, 220)
BOXES = [DetectedBox(type="token", confidence=0.9, box=(10, 10, 30, 10), source="rule", masked_by_default=True),
         DetectedBox(type="hash_or_id", confidence=0.9, box=(50, 10, 30, 10), source="rule", masked_by_default=False)]


def source_with_metadata(tmp_path):
    """텍스트 청크(가짜 값)와 EXIF가 붙은 원본."""
    info = PngImagePlugin.PngInfo()
    info.add_text("Comment", PAT)
    exif = Image.Exif()
    exif[0x010E] = PAT   # ImageDescription
    path = tmp_path / "shot.png"
    Image.new("RGB", (100, 50), BG).save(path, pnginfo=info, exif=exif.tobytes())
    img = Image.open(path)
    assert img.info.get("Comment") == PAT and "exif" in img.info
    return path, img


def test_render_masked_paints_solid_boxes_on_a_fresh_canvas(tmp_path):
    _, img = source_with_metadata(tmp_path)
    out = cli.render_masked(img.convert("RGB"), BOXES)
    a = np.asarray(out)
    assert (a[10:21, 10:41] == 0).all()                    # 가리는 박스: 단색으로 꽉 찬다(경계 포함)
    assert (a[10:21, 50:81] == BG).all()                   # 안 가리는 박스(hash_or_id)는 그대로
    assert out.info == {}
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    raw = buf.getvalue()
    assert PAT.encode() not in raw
    for kind in (b"tEXt", b"iTXt", b"zTXt", b"iCCP", b"eXIf"):
        assert kind not in raw


def test_mask_writes_only_the_masked_png_and_scan_prints_no_values(tmp_path, monkeypatch, capsys):
    path, img = source_with_metadata(tmp_path)
    monkeypatch.setattr(cli, "analyze", lambda p, preset, mode="full": (img.convert("RGB"), BOXES,
                                                                         {"ocr": 1, "detect": 1, "total": 2}, []))
    assert cli.main(["mask", str(path)]) == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["shot.masked.png", "shot.png"]
    assert PAT not in capsys.readouterr().out
    assert cli.main(["scan", str(path)]) == 0
    out = capsys.readouterr().out
    body = json.loads(out)
    assert {k for b in body["boxes"] for k in b} == {"type", "confidence", "box", "masked_by_default", "reason"}
    assert PAT not in out
