"""평가 지표. 스팬은 문자 오프셋이 정답의 80% 이상 겹치면 정답. 보조 클래스(placeholder, hash_or_id)는 마스킹 대상이 아니다."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Sequence

from pixelclean.schema import AUX_TYPES

SpanT = tuple[int, int, str]  # start, end, type
BoxT = tuple[float, float, float, float]  # x, y, w, h
OVERLAP = 0.8


def _maskable(spans: Sequence[SpanT]) -> list[SpanT]:
    return [s for s in spans if s[2] not in AUX_TYPES]


def covered_ratio(gold: SpanT, preds: Sequence[SpanT]) -> float:
    """정답 스팬의 문자 중 예측 스팬들(합집합)이 덮은 비율. 과대 마스킹은 벌점이 없다."""
    covered = set()
    for s, e, _ in preds:
        covered.update(range(max(s, gold[0]), min(e, gold[1])))
    return len(covered) / max(1, gold[1] - gold[0])


@dataclass
class Counts:
    gold: Counter = field(default_factory=Counter)      # 타입별 정답 수
    missed: Counter = field(default_factory=Counter)    # 타입별 미탐
    pred: int = 0
    false_pos: int = 0
    typed_correct: int = 0
    images: int = 0
    zero_leak_images: int = 0
    fp_by_gold_type: Counter = field(default_factory=Counter)  # 오탐이 덮은 보조 클래스(placeholder/hash_or_id) 집계
    fp_by_pred_type: Counter = field(default_factory=Counter)  # 오탐을 무슨 타입으로 찍었나 — 어느 클래스가 긁는지 본다

    def add(self, gold: Sequence[SpanT], pred: Sequence[SpanT]) -> None:
        g_mask, p_mask = _maskable(gold), _maskable(pred)
        leaks = 0
        for g in g_mask:
            self.gold[g[2]] += 1
            if covered_ratio(g, p_mask) < OVERLAP:   # 타입이 틀려도 가려졌으면 누출은 아니다
                self.missed[g[2]] += 1
                leaks += 1
            elif any(p[2] == g[2] and min(p[1], g[1]) > max(p[0], g[0]) for p in p_mask):
                self.typed_correct += 1
        for p in p_mask:
            self.pred += 1
            if not any(min(p[1], g[1]) > max(p[0], g[0]) for g in g_mask):
                self.false_pos += 1
                hit = next((g[2] for g in gold if g[2] in AUX_TYPES and min(p[1], g[1]) > max(p[0], g[0])), "other")
                self.fp_by_gold_type[hit] += 1
                self.fp_by_pred_type[p[2]] += 1
        self.images += 1
        self.zero_leak_images += leaks == 0

    def summary(self) -> dict:
        n_gold = sum(self.gold.values())
        n_miss = sum(self.missed.values())
        return {
            "n_gold": n_gold, "n_pred": self.pred,
            "miss_rate": n_miss / max(1, n_gold), "recall": 1 - n_miss / max(1, n_gold),
            "fp_rate": self.false_pos / max(1, self.pred),   # 오탐률 = 마스킹 예측 중 정답과 안 겹치는 비율
            "precision": 1 - self.false_pos / max(1, self.pred),
            "type_accuracy": self.typed_correct / max(1, n_gold - n_miss),
            "zero_leak_rate": self.zero_leak_images / max(1, self.images),
            "per_class_recall": {t: 1 - self.missed[t] / n for t, n in sorted(self.gold.items())},
            "fp_sources": dict(self.fp_by_gold_type),
            "fp_by_pred_type": dict(self.fp_by_pred_type.most_common()),
        }


def box_iou(a: BoxT, b: BoxT) -> float:
    ix = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / max(1e-9, a[2] * a[3] + b[2] * b[3] - inter)


def box_coverage(gold: BoxT, preds: Sequence[BoxT], grid: int = 24) -> float:
    """정답 박스 면적 중 예측 박스 합집합이 덮은 비율(격자 근사). 픽셀 기준 누출 판정에 쓴다."""
    hit = 0
    for i in range(grid):
        for j in range(grid):
            px, py = gold[0] + gold[2] * (i + 0.5) / grid, gold[1] + gold[3] * (j + 0.5) / grid
            hit += any(p[0] <= px <= p[0] + p[2] and p[1] <= py <= p[1] + p[3] for p in preds)
    return hit / (grid * grid)


def pixel_scores(gold: Sequence[BoxT], preds: Sequence[BoxT]) -> dict:
    """정답 박스별 최고 IoU(목표 ≥0.3)와 덮임 비율."""
    ious = [max((box_iou(g, p) for p in preds), default=0.0) for g in gold]
    cov = [box_coverage(g, preds) for g in gold]
    n = max(1, len(gold))
    return {"mean_iou": sum(ious) / n, "iou_ge_0.3": sum(i >= 0.3 for i in ious) / n,
            "covered_ge_0.8": sum(c >= OVERLAP for c in cov) / n, "n_gold_boxes": len(gold)}


def cohen_kappa(a: Sequence[str], b: Sequence[str]) -> float:
    """두 평가자의 항목별 레이블(예: 문자 단위 태그) 일치도."""
    if len(a) != len(b) or not a:
        raise ValueError("두 라벨 시퀀스의 길이가 같아야 한다")
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in ca) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def ablation_table(rows: dict[str, dict], classes: Sequence[str]) -> str:
    """행 = 모드, 열 = 전체 지표 + 클래스별 recall 인 마크다운 표."""
    head = ["mode", "recall", "fp_rate", "zero_leak"] + list(classes)
    lines = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    for mode, s in rows.items():
        cells = [mode, f"{s['recall']:.3f}", f"{s['fp_rate']:.3f}", f"{s['zero_leak_rate']:.3f}"]
        cells += [f"{s['per_class_recall'][c]:.2f}" if c in s["per_class_recall"] else "-" for c in classes]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def percentile(values: Sequence[float], q: float) -> float:
    v = sorted(values)
    if not v:
        return 0.0
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)
