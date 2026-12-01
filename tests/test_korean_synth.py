import re

import pytest

from pixelclean.data.synth.fakes import Fakes
from pixelclean.data.synth.korean import load_carriers, make_record
from pixelclean.data.synth.templates import assert_no_holdout
from pixelclean.schema import SECRET_TYPES

HANGUL = re.compile("[가-힣]")


def test_every_carrier_renders_and_secret_spans_exclude_particles():
    f = Fakes(1)
    for split in ("train", "holdout"):
        carriers = load_carriers(split=split)
        assert carriers
        for c in carriers:
            for _ in range(20):
                for b in make_record(c, f)["blocks"]:
                    for s, e, t in b["spans"]:
                        val = b["text"][s:e]
                        assert val and val.strip() == val
                        if t in SECRET_TYPES:  # 값만 — 조사·한글이 스팬에 붙으면 안 된다
                            assert not HANGUL.search(val), (c["id"], val)


def test_korean_holdout_is_blocked_from_training():
    f = Fakes(2)
    for c in load_carriers(split="train"):
        assert_no_holdout(make_record(c, f)["templates"])
    for c in load_carriers(split="holdout"):
        with pytest.raises(PermissionError):
            assert_no_holdout(make_record(c, f)["templates"])


def test_any_generators_mix_shapes():
    f = Fakes(3)
    pw = {f.password_any() for _ in range(300)}
    assert any(p.isdigit() for p in pw) and any(p.startswith(("dkssud", "tkfkd", "gksrmf")) for p in pw)
    assert any(f.token_any().startswith("glpat-") for _ in range(100))
    assert any(f.api_key_any().startswith("sk-proj-") for _ in range(100))
