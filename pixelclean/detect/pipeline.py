"""판별 모듈 진입점: 텍스트 블록 리스트 → 스팬 리스트. OCR·이미지에 의존하지 않는 순수 함수."""
from __future__ import annotations

import re
from typing import Callable, Optional, Sequence, Union

from pixelclean.detect.filter import stage2
from pixelclean.detect.rules import find_pem_across_blocks, stage0
from pixelclean.schema import AUX_TYPES, SECRET_TYPES, Block, Mode, Preset, Span

# Stage 1 추론기 시그니처: (블록 텍스트 리스트, preset) → 블록별 스팬. 가중치가 없으면 None으로 두면 된다.
Stage1Fn = Callable[[list[str], str], list[list[Span]]]


def _precise_rule(s: Span) -> bool:
    return s.source == "rule" and s.rule_id not in (None, "entropy", "generic-api-key")


def merge_spans(spans: list[Span]) -> list[Span]:
    """겹치는 후보를 합집합으로 합친다. 룰과 모델이 같이 잡았으면 source=both."""
    merged: list[Span] = []
    leftovers: list[Span] = []  # 정확한 룰 스팬이 이겼을 때 잘려 나간 다른 스팬의 조각 — 한 번 더 병합한다
    for sp in sorted(spans, key=lambda s: (s.start, -s.end)):
        last = merged[-1] if merged else None
        if last is None or sp.start >= last.end:
            merged.append(sp)
            continue
        # 마스킹 대상 클래스가 보조 클래스를 이기고, 형식이 고정된 룰(공급자·PEM·접속 문자열)이 모델을 이기고,
        # 같은 급이면 신뢰도 높은 쪽의 타입을 따른다
        key = lambda s: (s.type not in AUX_TYPES, _precise_rule(s), s.confidence)
        best = max(last, sp, key=key)
        source = last.source if last.source == sp.source else "both"
        if _precise_rule(best):
            # 룰 경계가 정확하다. 모델 스팬과 합집합을 내면 옆 단어까지 번져 Stage 2가 딴 문자열을 판별하게 된다
            # (홀드아웃에서 접속 문자열 0.90 → 0.25로 떨어진 원인)
            other = sp if best is last else last
            merged[-1] = best.model_copy(update={"source": source})
            # 단, 다른 스팬이 룰 경계 밖까지 뻗어 있으면 그 나머지는 버리지 않고 따로 남긴다 — 한 줄에 시크릿이 둘인데
            # 모델이 둘을 한 스팬으로 덮었을 때 룰이 하나만 잡으면 다른 하나가 사라졌다(Stage 1을 켜면 recall이 떨어진 원인)
            for a, b in ((other.start, best.start), (best.end, other.end)):
                if b - a >= 4:
                    leftovers.append(other.model_copy(update={"start": a, "end": b}))
        else:
            merged[-1] = best.model_copy(update={
                "start": last.start, "end": max(last.end, sp.end), "source": source,
                "confidence": max(last.confidence, sp.confidence)})
    if leftovers:
        # 조각은 룰 스팬과 더 이상 겹치지 않는 부분만 남기고 다시 병합한다 (재귀는 조각이 룰 안으로 들어오면 끝난다)
        pieces = [p for p in leftovers if not any(min(p.end, m.end) > max(p.start, m.start) for m in merged)]
        if pieces:
            return sorted(merged + merge_spans(pieces), key=lambda s: s.start)
    return merged


def detect(blocks: Sequence[Union[Block, str]], mode: Mode = "full", preset: Preset = "balanced",
           stage1: Optional[Stage1Fn] = None) -> list[Span]:
    """mode가 ablation 플래그다: rules | rules+entropy | rules+struct | rules+ai | full(= 전부 + Stage 2)."""
    texts = [b if isinstance(b, str) else b.text for b in blocks]
    use_entropy = mode in ("rules+entropy", "full")
    use_struct = mode in ("rules+struct", "full")
    use_ai = mode in ("rules+ai", "full") and stage1 is not None
    model_spans = stage1(texts, preset) if use_ai else [[] for _ in texts]

    cross_block = find_pem_across_blocks(texts)
    result: list[Span] = []
    for i, text in enumerate(texts):
        # Stage 0과 Stage 1 중 하나만 잡아도 후보 (미탐 최소화)
        candidates = merge_spans(stage0(text, block=i, use_entropy=use_entropy, use_struct=use_struct)
                                 + list(model_spans[i])
                                 + [sp for sp in cross_block if sp.block == i])
        if mode == "full":
            candidates = stage2(text, candidates, preset)
        result += extend_wrapped(text, candidates)
    return result


# OCR은 긴 토큰 안의 '_'를 공백으로 읽고(JWT 서명부 `L9WXuHM_G1cON` → `L9WXuHM G1cON`), 줄바꿈된 값은 다음 줄로 넘어간다.
# 정규식은 거기서 멈춰 꼬리가 화면에 남는다(2026-10-22 시연 이미지). 판별이 끝난 시크릿 스팬만, 같은 줄의 값 조각과 다음 줄 앞머리까지 넓힌다.
_TAIL_PIECE = re.compile(r" +([A-Za-z0-9_\-+/=]{4,})")
_NEXT_LINE_HEAD = re.compile(r"[A-Za-z0-9_\-+/=.:@%]{3,}")
_MIN_SPAN_FOR_EXTEND = 20  # 짧은 비밀번호는 넓히지 않는다 — "pw=abc123 --verbose" 같은 줄에서 옵션을 삼키지 않게


def _valueish(piece: str) -> bool:
    """값 조각처럼 보이나: 숫자가 있거나 대소문자가 섞임. `--verbose` 같은 CLI 옵션(대시로 시작, 숫자 없음)은 제외 —
    base64url 서명은 `-`로 시작할 수 있으므로 대시만으로 거르지 않는다."""
    has_digit = any(c.isdigit() for c in piece)
    if piece.startswith("-") and not has_digit:
        return False
    return has_digit or (any(c.islower() for c in piece) and any(c.isupper() for c in piece))


def extend_wrapped(text: str, spans: list[Span]) -> list[Span]:
    out = sorted(spans, key=lambda s: s.start)
    for k, sp in enumerate(out):
        if sp.type not in SECRET_TYPES or sp.end - sp.start < _MIN_SPAN_FOR_EXTEND:
            continue
        limit = out[k + 1].start if k + 1 < len(out) else len(text)
        end = sp.end
        # 1) 줄바꿈 직후의 값 조각 (접속 문자열 `…:3` ↵ `306/app`)
        if end < len(text) and text[end] == "\n":
            m = _NEXT_LINE_HEAD.match(text, end + 1)
            if m and m.end() <= limit:
                end = m.end()
        # 2) 같은 줄 끝까지 이어지는 값 조각들 (`nPsPW23C L9WXuHM G1cON`)
        line_end = text.find("\n", end)
        line_end = len(text) if line_end == -1 else line_end
        pos = end
        while pos < min(line_end, limit):
            m = _TAIL_PIECE.match(text, pos)
            if not m or m.end() > limit or not _valueish(m.group(1)):
                break
            pos = m.end()
        if pos > end and text[pos:line_end].strip() == "":
            end = pos
        if end != sp.end:
            out[k] = sp.model_copy(update={"end": end})
    return out
