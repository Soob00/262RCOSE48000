"""프리셋 로더. 임계값은 presets.yaml에만 있다."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

PRESETS_PATH = Path(__file__).with_name("presets.yaml")


@lru_cache(maxsize=1)
def _load() -> dict:
    return yaml.safe_load(PRESETS_PATH.read_text(encoding="utf-8"))


def preset_names() -> list[str]:
    return list(_load()["presets"])


def default_preset() -> str:
    return _load()["default"]


def threshold(preset: str, key: str) -> float:
    return float(_load()["presets"][preset][key])
