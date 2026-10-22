"""Stage 2 오탐 필터: 후보를 genuine / placeholder / irrelevant 로 나눈다.

LightGBM 모델 파일이 있으면 그것을, 없으면 같은 피처 위의 휴리스틱을 쓴다(데이터 승인 전에도 파이프라인이 돌도록).
"""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

from pixelclean.config.presets import threshold
from pixelclean.detect.filter.features import FEATURE_NAMES, extract
from pixelclean.detect.rules import pem_ranges
from pixelclean.schema import SECRET_TYPES, Span

LABELS = ("genuine", "placeholder", "irrelevant")
DEFAULT_MODEL = Path(os.environ.get("PIXELCLEAN_STAGE2_MODEL", "models/stage2_lgbm.txt"))
# cross-encoder(detect/filter/cross.py)가 있으면 P(genuine)은 그쪽이 내고, placeholder/irrelevant 구분만 LightGBM이 한다.
# MSR test F1 0.914 vs LightGBM 0.849 (2026-10-11). CPU에서는 후보당 수십 ms라 기본은 꺼 둔다.
CROSS_MODEL = os.environ.get("PIXELCLEAN_STAGE2_CROSS")

_PLACEHOLDER_PII = re.compile(
    r"@(?:example|test|sample|domain)\.|^0?10[-\s.]?(?:0000|1234|1111|xxxx)[-\s.]?(?:0000|5678|1111|xxxx)$"
    r"|^0{6}-?0{7}$|^1234[-\s]?5678[-\s]?9012[-\s]?3456$", re.I)


@lru_cache(maxsize=2)
def _load_booster(path: Path):
    if not path.exists():
        return None
    import lightgbm as lgb
    return lgb.Booster(model_file=str(path))


@lru_cache(maxsize=1)
def _load_cross(path: str):
    """(score fn, 임계값). 임계값은 학습 때 MSR val에서 고른 값(msr_eval.json), 없으면 0.5."""
    import json
    from pixelclean.detect.filter.cross import load_cross
    meta = Path(path, "msr_eval.json")
    thr = json.loads(meta.read_text(encoding="utf-8"))["threshold"] if meta.exists() else 0.5
    return load_cross(path), float(thr)


def _heuristic_proba(f: dict[str, float]) -> tuple[float, float, float]:
    if f["placeholder_shape"] or f["value_equals_key"]:
        return 0.05, 0.9, 0.05
    if f["placeholder_word"] or (f["sequential"] and f["entropy"] < 3.0) or f["max_run"] >= 6:
        return 0.2, 0.7, 0.1
    if f["is_hash_or_id"] and f["dist_secret_kw"] > 40:
        return 0.15, 0.05, 0.8
    if f["dist_id_kw"] < f["dist_secret_kw"] and f["dist_id_kw"] < 24 and f["is_hex"]:
        return 0.2, 0.05, 0.75
    return 0.85, 0.05, 0.1


def classify(text: str, start: int, end: int, model_path: Path | None = None) -> tuple[float, float, float]:
    """(P(genuine), P(placeholder), P(irrelevant))"""
    feats = extract(text, start, end)
    booster = _load_booster(model_path or DEFAULT_MODEL)
    if booster is None:
        return _heuristic_proba(dict(zip(FEATURE_NAMES, feats)))
    p = booster.predict([feats])[0]
    return float(p[0]), float(p[1]), float(p[2])


def stage2(text: str, spans: list[Span], preset: str = "balanced", model_path: Path | None = None,
           genuine_threshold: float | None = None) -> list[Span]:
    """탈락 대신 보조 클래스로 재분류한다 — 검수 UI에서 사용자가 되살릴 수 있게. genuine_threshold는 스윕용 덮어쓰기."""
    thr = genuine_threshold if genuine_threshold is not None else threshold(preset, "stage2_genuine_threshold")
    cross = _load_cross(CROSS_MODEL) if CROSS_MODEL else None
    if cross is not None:
        # 일반 경로로 갈 후보를 한 배치로 채점해 둔다 (스팬마다 모델을 부르면 느리다)
        score, cross_thr = cross
        general = [sp for sp in spans if sp.type in SECRET_TYPES]
        cross_p = dict(zip((id(sp) for sp in general), score([(text, sp.start, sp.end) for sp in general])))
        if genuine_threshold is None:
            thr = cross_thr
    pems = pem_ranges(text)
    out = []
    for sp in spans:
        cand = text[sp.start:sp.end]
        if sp.type not in SECRET_TYPES:
            if sp.type in ("phone", "email", "rrn", "card") and _PLACEHOLDER_PII.search(cand):
                sp = sp.model_copy(update={"type": "placeholder"})
            out.append(sp)
            continue
        # PEM은 룰이 헤더를 봤거나 근처에 "PRIVATE KEY" 헤더가 있을 때만 면제한다. 모델이 헤더 없이 찍은 private_key는
        # 홀드아웃 오탐의 최대 단일 출처(81/253)였다 — 아래 일반 경로로 보내 base64 덩어리인지 판별한다.
        # 개인 키는 BEGIN~END 블록 안에만 있다. 블록 밖의 private_key 예측은 모델이 base64 비슷한 긴 토큰이나 PEM 옆 줄
        # ("kind: Secret", "stringData:")을 본문으로 착각한 것 — 본학습 KoELECTRA 홀드아웃 오탐의 76%(986/1300)가 이거였다.
        # "헤더가 ±200자 안에 있나"로는 옆 줄이 통과해서(50건 잔존) 블록 범위와 실제로 겹치는지로 본다.
        pem_evidence = sp.rule_id == "pem-block" or any(min(sp.end, e) > max(sp.start, s) for s, e in pems)
        if sp.type == "private_key" and not pem_evidence:
            # LightGBM에 보내면 엔트로피가 높아 "진짜"로 통과하므로 여기서 바로 보조 클래스로 내린다(검수 UI에서 되살릴 수는 있다).
            out.append(sp.model_copy(update={"type": "hash_or_id", "confidence": round(min(sp.confidence, 0.5), 4)}))
            continue
        # conn-string(scheme://user:pass@host)은 형식 자체가 증거인데 신뢰도 0.9라 일반 경로로 가서 MSR 판별기가
        # hash_or_id로 뒤집었다(시연 이미지·홀드아웃 접속 문자열 0.75의 원인) → 공급자 규칙과 같은 면제 경로로
        if sp.type == "private_key" or sp.rule_id == "conn-string" or (
                sp.rule_id and sp.rule_id not in ("generic-api-key", "entropy")
                and sp.source != "model" and sp.confidence >= 0.95):
            # 접두어가 고정된 공급자 규칙은 형식 자체가 증거 — placeholder 여부만 본다
            g, p, _ = classify(text, sp.start, sp.end, model_path)
            out.append(sp.model_copy(update={"type": "placeholder"}) if p > 0.8 else sp)
            continue
        g, p, i = classify(text, sp.start, sp.end, model_path)
        if cross is not None:
            g = cross_p[id(sp)]  # 진위는 cross-encoder가, 보조 클래스 구분은 LightGBM이
        if g >= thr:
            out.append(sp.model_copy(update={"confidence": round(min(sp.confidence, max(g, 0.05)), 4)}))
        elif p >= i:
            out.append(sp.model_copy(update={"type": "placeholder", "confidence": round(p, 4)}))
        else:
            out.append(sp.model_copy(update={"type": "hash_or_id", "confidence": round(i, 4)}))
    return out
