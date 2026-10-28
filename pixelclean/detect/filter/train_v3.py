"""Stage 2 v3 학습: MSR 2026 train(실제 이슈 텍스트) + 절차적 합성(v3 생성기) + 템플릿 합성(v1), 실측 보정 OCR 노이즈.

    PIXELCLEAN_MSR_WINDOWS=<창 파일 폴더> python -m pixelclean.detect.filter.train_v3 --out models/stage2_v3.txt

v2(train_msr.py)와 다른 점
1. **학습 분포 = 추론 분포.** MSR 후보에도 우리 후보 생성기(stage0 + 구조 후보)를 돌려, MSR이 라벨을 단 위치를 우리 규칙이 잡으면
   그 rule_id와 경계로 바꾼다. 합성도 정답 스팬만이 아니라 파이프라인이 실제로 뿌리는 후보(쓰레기 포함)에 라벨을 단다.
2. **절차적 합성**(data/synth/procedural.py): 키 이름·표기법·값 형식 조합, 해시류·코드 식·플레이스홀더 음성. 실화면 평가셋과 독립.
3. **노이즈**: v1 dev 실측 혼동(대소문자·유니코드 기호·@→a·공백 삽입/삭제). MSR 30%도 노이즈 사본을 더한다.
4. 검증: MSR val + 절차적 합성 holdout(학습에 없던 키 이름·표기법). 최종 보고는 MSR test(평가 전용)와 실화면 평가셋.

라벨: 0 genuine / 1 placeholder / 2 irrelevant (detect/filter/__init__.py::LABELS와 같은 순서).
"""
from __future__ import annotations

import argparse
import json
import random
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from pixelclean.schema import SECRET_TYPES

LABELS = ("genuine", "placeholder", "irrelevant")


def _label_of(gold_type: str | None) -> int:
    if gold_type == "placeholder":
        return 1
    return 0 if gold_type in SECRET_TYPES else 2


def _match(s: int, e: int, spans: list[tuple[int, int, str]]) -> str | None:
    """후보 [s, e)와 가장 많이 겹치는 정답 타입. 짧은 쪽 길이의 절반 이상 겹쳐야 같은 것으로 본다."""
    best, best_ov = None, 0
    for a, b, t in spans:
        ov = min(e, b) - max(s, a)
        if ov > 0 and ov >= 0.5 * min(e - s, b - a) and ov > best_ov:
            best, best_ov = t, ov
    return best


def pipeline_candidates(text: str, gold: list[tuple[int, int, str]], include_gold: bool = True
                        ) -> list[tuple[str, int, int, str, int]]:
    """(text, start, end, rule_id, label). 파이프라인 후보(merge_spans 후, 시크릿·해시 타입) + 정답 스팬 자체."""
    from pixelclean.detect.pipeline import merge_spans
    from pixelclean.detect.rules import stage0
    out = []
    cands = merge_spans(stage0(text, use_entropy=True, use_struct=True))
    covered = []
    for sp in cands:
        if sp.type not in SECRET_TYPES and sp.type not in ("hash_or_id", "placeholder"):
            continue
        g = _match(sp.start, sp.end, gold)
        out.append((text, sp.start, sp.end, sp.rule_id or "", _label_of(g)))
        covered.append((sp.start, sp.end, sp.rule_id or ""))
    if include_gold:
        for a, b, t in gold:
            if t not in SECRET_TYPES and t not in ("placeholder", "hash_or_id"):
                continue
            rid = next((r for s, e, r in covered if min(e, b) - max(s, a) > 0), "")
            out.append((text, a, b, rid, _label_of(t)))
    return out


# ---- 소스별 행 만들기 (프로세스 풀에서 돈다) ----
def _procedural_rows(args: tuple[int, int, str, float]) -> list[tuple]:
    from pixelclean.data.synth.procedural import ProceduralGenerator, ocr_noise_tracked
    seed, n, split, noise = args
    g = ProceduralGenerator(seed=seed, split=split)
    r = random.Random(seed * 7 + 1)
    rows = []
    for _ in range(n):
        s = g.sample()
        rate = noise * r.choice((0.0, 0.5, 1.0, 1.0, 1.5))
        text, spans = ocr_noise_tracked(s.text, s.spans, rate, r, space_rate=0.004 if rate else 0.0)
        rows += pipeline_candidates(text, spans)
    return rows


def _template_rows(args: tuple[int, int, str, float]) -> list[tuple]:
    from pixelclean.data.synth.fakes import Fakes
    from pixelclean.data.synth.procedural import ocr_noise_tracked
    from pixelclean.data.synth.templates import make_sample
    seed, n, split, noise = args
    f = Fakes(seed)
    r = random.Random(seed * 11 + 3)
    rows = []
    for _ in range(n):
        s = make_sample(f, split=split)
        text, spans = ocr_noise_tracked(s.text, s.spans, noise * r.choice((0.0, 1.0, 1.5)), r, space_rate=0.002)
        rows += pipeline_candidates(text, spans)
    return rows


def _msr_rows(args: tuple[list[tuple[str, int, int, int]], int, float]) -> list[tuple]:
    """MSR 후보 → 우리 후보 생성기 경계·rule_id. 겹치는 후보가 없으면 MSR 경계 그대로(rule '')."""
    from pixelclean.data.synth.procedural import ocr_noise_tracked
    from pixelclean.detect.filter.train_msr import _PLACEHOLDER_IDX
    from pixelclean.detect.filter.features import extract as extract_v2
    from pixelclean.detect.pipeline import merge_spans
    from pixelclean.detect.rules import stage0
    cands, seed, noise = args
    r = random.Random(seed)
    rows = []
    for text, s, e, lab in cands:
        if noise:
            text, moved = ocr_noise_tracked(text, [(s, e, "x")], noise, r, space_rate=0.003)
            if not moved:
                continue
            s, e, _ = moved[0]
        if lab == 1:
            y = 0
        else:
            f = extract_v2(text, s, e)
            y = 1 if any(f[i] for i in _PLACEHOLDER_IDX) else 2
        best, best_iou = None, 0.0
        for sp in merge_spans(stage0(text, use_entropy=True, use_struct=True)):
            inter = min(e, sp.end) - max(s, sp.start)
            if inter <= 0:
                continue
            iou = inter / (max(e, sp.end) - min(s, sp.start))
            if iou > best_iou:
                best, best_iou = sp, iou
        if best is not None and best_iou >= 0.5:
            rows.append((text, best.start, best.end, best.rule_id or "", y))
        else:
            rows.append((text, s, e, "", y))
    return rows


def _featurize(rows: list[tuple]) -> np.ndarray:
    from pixelclean.detect.filter.features_v3 import extract
    return np.array([extract(t, a, b, rid) for t, a, b, rid, _ in rows], dtype=np.float32)


def _parallel(fn, jobs, workers: int) -> list:
    out = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for part in ex.map(fn, jobs):
            out += part
    return out


def _chunks(seq: list, k: int) -> list[list]:
    n = max(1, len(seq) // k + 1)
    return [seq[i:i + n] for i in range(0, len(seq), n)]


def build(source: str, n: int, split: str, noise: float, seed: int, workers: int, msr_dir: Path | None = None,
          purpose: str = "train") -> tuple[np.ndarray, np.ndarray, list[str]]:
    """(X, y, rule_ids)"""
    if source == "procedural":
        per = max(1, n // (workers * 4))
        rows = _parallel(_procedural_rows, [(seed + i, per, split, noise) for i in range(max(1, n // per))], workers)
    elif source == "templates":
        per = max(1, n // (workers * 4))
        rows = _parallel(_template_rows, [(seed + i, per, split, noise) for i in range(max(1, n // per))], workers)
    else:   # msr:<split>
        from pixelclean.data.loaders.msr import load_windows
        cands = [(c.text, c.start, c.end, c.label) for c in load_windows(source.split(":")[1], purpose, msr_dir, n)]
        rows = _parallel(_msr_rows, [(ch, seed + i, noise) for i, ch in enumerate(_chunks(cands, workers * 4))], workers)
    x = np.vstack([_featurize(ch) for ch in _chunks(rows, 1)]) if rows else np.zeros((0, 0))
    return x, np.array([r[4] for r in rows]), [r[3] for r in rows]


def binary_report(p_genuine: np.ndarray, y: np.ndarray, thr: float) -> dict:
    pred, true = p_genuine >= thr, y == 0
    tp = int((pred & true).sum())
    fp = int((pred & ~true).sum())
    fn = int((~pred & true).sum())
    prec, rec = tp / max(1, tp + fp), tp / max(1, tp + fn)
    return {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(2 * prec * rec / max(1e-9, prec + rec), 4),
            "fpr": round(fp / max(1, int((~true).sum())), 4), "n": int(len(y)), "pos": int(true.sum())}


def main() -> None:
    import lightgbm as lgb
    from pixelclean.detect.filter.features_v3 import FEATURE_NAMES

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="models/stage2_v3.txt")
    ap.add_argument("--msr-dir", type=Path, default=None)
    ap.add_argument("--n-proc", type=int, default=30000, help="절차적 합성 샘플 수(블록)")
    ap.add_argument("--n-tpl", type=int, default=3000, help="템플릿 합성 화면 수")
    ap.add_argument("--noise", type=float, default=0.03)
    ap.add_argument("--msr-noisy-frac", type=float, default=0.3)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--cache", type=Path, default=None, help="피처 행렬 캐시(npz) — 하이퍼파라미터만 바꿔 다시 돌릴 때")
    ap.add_argument("--num-leaves", type=int, default=63)
    ap.add_argument("--lr", type=float, default=0.05)
    ap.add_argument("--max-rounds", type=int, default=2000)
    args = ap.parse_args()
    t0 = time.time()
    if args.cache and args.cache.exists():
        z = np.load(args.cache, allow_pickle=True)
        parts = {k: (z[f"{k}_x"], z[f"{k}_y"], list(z[f"{k}_r"])) for k in z["names"]}
    else:
        parts = {
            "msr_train": build("msr:train", 0, "", 0.0, 1, args.workers, args.msr_dir),
            "msr_train_noisy": build("msr:train", 0, "", args.noise, 2, args.workers, args.msr_dir),
            "proc_train": build("procedural", args.n_proc, "train", args.noise, 1000, args.workers),
            "tpl_train": build("templates", args.n_tpl, "train", args.noise, 5000, args.workers),
            "msr_val": build("msr:val", 0, "", 0.0, 3, args.workers, args.msr_dir),
            "proc_holdout": build("procedural", max(2000, args.n_proc // 8), "holdout", args.noise, 900_000, args.workers),
            "tpl_holdout": build("templates", 600, "holdout", args.noise, 950_000, args.workers),
        }
        if args.cache:
            np.savez_compressed(args.cache, names=np.array(list(parts)),
                                **{f"{k}_x": v[0] for k, v in parts.items()}, **{f"{k}_y": v[1] for k, v in parts.items()},
                                **{f"{k}_r": np.array(v[2], dtype=object) for k, v in parts.items()})
    for k, (x, y, _) in parts.items():
        print(f"{k:16s} n={len(y):6d} genuine={int((y == 0).sum()):6d} placeholder={int((y == 1).sum()):5d}"
              f" irrelevant={int((y == 2).sum()):6d}", flush=True)
    print(f"build {time.time() - t0:.0f}s", flush=True)

    # MSR 노이즈 사본은 일부만 쓴다
    rng = np.random.default_rng(0)
    xn, yn, _ = parts["msr_train_noisy"]
    keep = rng.random(len(yn)) < args.msr_noisy_frac
    train_keys = ("msr_train", "proc_train", "tpl_train")
    xs = [parts[k][0] for k in train_keys] + [xn[keep]]
    ys = [parts[k][1] for k in train_keys] + [yn[keep]]
    # 출처 균형: 합성 전체 가중치 합 = MSR 전체 가중치 합
    n_msr = len(parts["msr_train"][1]) + int(keep.sum())
    n_syn = len(parts["proc_train"][1]) + len(parts["tpl_train"][1])
    w_syn = n_msr / max(1, n_syn)
    ws = [np.ones(len(parts["msr_train"][1])), np.full(len(parts["proc_train"][1]), w_syn),
          np.full(len(parts["tpl_train"][1]), w_syn), np.ones(int(keep.sum()))]
    x_tr, y_tr, w_tr = np.vstack(xs), np.concatenate(ys), np.concatenate(ws)
    # 클래스 균형 (genuine이 소수)
    for c in range(3):
        m = y_tr == c
        w_tr[m] *= len(y_tr) / (3 * max(1, m.sum()))
    x_va = np.vstack([parts["msr_val"][0], parts["proc_holdout"][0]])
    y_va = np.concatenate([parts["msr_val"][1], parts["proc_holdout"][1]])

    ds = lgb.Dataset(x_tr, y_tr, weight=w_tr, feature_name=FEATURE_NAMES, free_raw_data=False)
    dv = lgb.Dataset(x_va, y_va, reference=ds)
    params = {"objective": "multiclass", "num_class": 3, "learning_rate": args.lr, "num_leaves": args.num_leaves,
              "min_data_in_leaf": 30, "feature_fraction": 0.8, "bagging_fraction": 0.8, "bagging_freq": 1,
              "lambda_l2": 1.0, "verbose": -1, "num_threads": args.workers, "seed": 7}
    booster = lgb.train(params, ds, num_boost_round=args.max_rounds, valid_sets=[dv],
                        callbacks=[lgb.early_stopping(100, verbose=False), lgb.log_evaluation(200)])
    print(f"best_iteration={booster.best_iteration}  train {time.time() - t0:.0f}s", flush=True)

    report = {}
    for k in ("msr_val", "proc_holdout", "tpl_holdout"):
        x, y, _ = parts[k]
        p = booster.predict(x, num_iteration=booster.best_iteration)[:, 0]
        report[k] = {str(t): binary_report(p, y, t) for t in (0.2, 0.3, 0.4, 0.5)}
        print(k, json.dumps(report[k]["0.4"]), flush=True)
    imp = sorted(zip(booster.feature_importance("gain"), FEATURE_NAMES), reverse=True)[:20]
    print("top gain:", ", ".join(f"{n}={v:.0f}" for v, n in imp))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    booster.save_model(args.out, num_iteration=booster.best_iteration)
    Path(args.out).with_suffix(".json").write_text(json.dumps({
        "features": "v3", "n_features": len(FEATURE_NAMES), "best_iteration": booster.best_iteration,
        "train_sizes": {k: int(len(parts[k][1])) for k in parts}, "msr_noisy_used": int(keep.sum()),
        "noise": args.noise, "params": params, "report": report, "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "data": "MSR 2026 train(CC BY 4.0) + procedural synth(train split) + templates synth(train split)",
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"saved → {args.out}  ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
