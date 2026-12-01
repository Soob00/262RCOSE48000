"""미탐 단계 분해: 놓친 정답 값이 파이프라인의 어느 단계에서 떨어졌는지 화면마다 자동으로 가른다.

레드팀 미탐 48건을 사람이(분석 담당 세션) 단계별로 추적해 보니 절반이 후보 생성, 3분의 1이 OCR, 판별기는 1건이었다
(docs/MODEL_CARD.md §3-7). 그 분류를 평가 때마다 숫자로 내서 "어느 부품을 고칠 차례인가"를 추측하지 않게 한다.

단계 (위에서 먼저 걸리는 것):
  ocr_line        정답 박스 위에 OCR 줄이 없다 — 탐지기가 볼 글자가 없다
  wrap_tail       여러 줄 값에서 일부 줄은 가렸고 일부 줄이 샜다 (줄바꿈 꼬리)
  ocr_misread     OCR이 값을 틀리게 읽었다(공백은 빼고 비교). 규칙이 맞을 수 없었는지는 따로 봐야 한다
  no_candidate    값은 제대로 읽혔는데 후보 규칙 어느 것도 그 자리를 내지 않았다
  stage2_entropy  자리·형식 규칙은 못 냈고 엔트로피만 후보를 냈는데 판별기가 내렸다 (사실상 후보 생성의 빈틈)
  stage2          자리·형식 규칙이 낸 후보를 판별기가 예시값·해시로 내렸다
  policy          판별은 통과했는데 줄바꿈·출력 정책(범위, 공유 링크)에서 빠졌다
  narrow          가리긴 했는데 범위가 정답보다 좁다 (값의 일부만 후보가 됨, 박스가 어긋남)
"""
from __future__ import annotations

from pixelclean.blocks.backmap import _x_range
from pixelclean.detect.filter import stage2
from pixelclean.detect.pipeline import (_apply_policy, _canonical_pass, _normalize_block, _precise_rule, continue_wrapped_lines,
                                        extend_wrapped, merge_spans)
from pixelclean.detect.rules import find_pem_across_blocks, stage0
from pixelclean.detect.rules.structural import (find_chat_answer_candidates, find_chat_lone_candidates,
                                               find_layout_candidates, find_neighbor_context_candidates)
from pixelclean.eval.metrics import OVERLAP, box_iou
from pixelclean.schema import AUX_TYPES, SECRET_TYPES, Block, Span

STAGES = ("ocr_line", "wrap_tail", "ocr_misread", "no_candidate", "stage2_entropy", "stage2", "policy", "narrow")
LABELS = {"ocr_line": "OCR 줄 미검출", "wrap_tail": "줄바꿈 꼬리", "ocr_misread": "OCR 오독", "no_candidate": "후보 없음",
          "stage2_entropy": "엔트로피 후보만 → 판별기 탈락", "stage2": "판별기 탈락", "policy": "정책에서 빠짐", "narrow": "범위가 좁음"}
_WEAK_RULES = (None, "entropy", "generic-api-key")   # 자리·형식 증거가 없는 후보


def trace(blocks: list[Block], preset: str = "balanced", scope: str = "mvp") -> dict[str, list[Span]]:
    """제품 경로(mode=full, Stage 1 없음)를 단계별로 다시 밟아 중간 산출물을 돌려준다: raw(병합 전 후보) · judged(판별 뒤) · final.
    pipeline.detect와 같은 순서여야 한다 — tests/test_attrib.py가 final이 detect의 출력과 같은지 확인한다."""
    blocks = [_normalize_block(b) for b in blocks]
    texts = [b.text for b in blocks]
    cross = (find_pem_across_blocks(texts) + find_layout_candidates(blocks) + find_neighbor_context_candidates(blocks)
             + find_chat_lone_candidates(blocks) + find_chat_answer_candidates(blocks))
    raw: list[Span] = []
    judged: list[Span] = []
    wrapped: list[Span] = []
    for i, text in enumerate(texts):
        cands = stage0(text, block=i, use_entropy=True, use_struct=True) + [sp for sp in cross if sp.block == i]
        raw += cands
        kept = stage2(text, merge_spans(cands), preset)
        # OCR 잡음을 되돌린 뷰(canon.py)에서 다시 뽑은 후보 — 원문이 못 덮은 자리만 채운다(pipeline.detect와 같은 조건)
        view = _canonical_pass(text, i, "full", preset, True)
        raw += view
        kept = merge_spans(kept + [c for c in view if not any(r.type not in AUX_TYPES and r.start <= c.start and c.end <= r.end
                                                              and (_precise_rule(r) or not _precise_rule(c)) for r in kept)])
        judged += kept
        wrapped += extend_wrapped(text, kept, next_line=False)
    wrapped = continue_wrapped_lines(list(blocks), wrapped, preset, scope)
    return {"raw": raw, "judged": judged, "final": _apply_policy(texts, wrapped, scope, share_links=True)}


def gold_range(blocks: list[Block], box: tuple[float, float, float, float]) -> tuple[int, int, int] | None:
    """정답 박스가 덮는 글자 구간 (블록, 시작, 끝). 박스와 가장 많이 겹치는 줄에서, 글자 가운데가 박스 x 범위 안인 글자들."""
    gx, gy, gw, gh = box
    best = None
    for bi, b in enumerate(blocks):
        for ln, off in zip(b.lines, b.line_offsets()):
            iou = box_iou(ln.box, box)
            if iou <= 0:
                continue
            idx = [i for i in range(len(ln.text))
                   if gx <= sum(_x_range(ln, i, i + 1)) / 2 <= gx + gw]
            if idx and (best is None or iou > best[0]):
                best = (iou, bi, off + idx[0], off + idx[-1] + 1)
    return best[1:] if best else None


def _cover(rng: tuple[int, int, int], spans: list[Span]) -> float:
    bi, a, b = rng
    hit = set()
    for s in spans:
        if s.block == bi:
            hit.update(range(max(a, s.start), min(b, s.end)))
    return len(hit) / max(1, b - a)


def attribute(blocks: list[Block], tr: dict[str, list[Span]], boxes: list[dict], cover: list[float],
              read: tuple[bool, bool, int, int] | None) -> tuple[str, str]:
    """놓친 값 하나의 (단계, 근거). boxes = 그 값의 정답 박스들, cover = 박스별로 마스킹 박스가 덮은 비율,
    read = evalset.ocr_read의 결과(줄 검출, 무오류, 편집거리, 길이) 또는 None."""
    leaked = [tuple(b["box"]) for b, c in zip(boxes, cover) if c < OVERLAP]
    ranges = [gold_range(blocks, g) for g in leaked]
    if any(r is None for r in ranges):
        return "ocr_line", f"박스 {len(leaked)}개 중 {sum(r is None for r in ranges)}개 위에 OCR 줄 없음"
    if len(boxes) >= 2 and len(leaked) < len(boxes):
        return "wrap_tail", f"박스 {len(boxes)}개 중 {len(leaked)}개가 샘"
    if read is not None and not read[1]:
        return "ocr_misread", f"편집거리 {read[2]}/{read[3]}"
    secret = lambda spans: [s for s in spans if s.type in SECRET_TYPES]
    worst = min(ranges, key=lambda r: _cover(r, secret(tr["final"])))   # 가장 덜 가려진 박스로 판단
    over = [s for s in tr["raw"] if s.block == worst[0] and s.start < worst[2] and s.end > worst[1]]
    rules = sorted({s.rule_id or "?" for s in over})
    if _cover(worst, tr["raw"]) < 0.5:
        return "no_candidate", "겹친 후보 " + (", ".join(rules) if rules else "없음")
    if _cover(worst, secret(tr["judged"])) < 0.5:
        strong = [s for s in over if s.rule_id not in _WEAK_RULES]
        return ("stage2" if strong else "stage2_entropy"), "후보 " + ", ".join(rules)
    if _cover(worst, secret(tr["final"])) < 0.5:
        return "policy", "후보 " + ", ".join(rules)
    return "narrow", f"글자 덮임 {_cover(worst, secret(tr['final'])):.0%} · 후보 " + ", ".join(rules)
