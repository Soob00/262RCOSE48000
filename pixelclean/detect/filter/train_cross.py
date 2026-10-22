"""Stage 2 cross-encoder 학습: MSR 2026 train(실제 텍스트) + 합성 후보로 (후보, 문맥) → genuine/not 이진 분류.

    PIXELCLEAN_MSR_DIR=<Data> CUDA_VISIBLE_DEVICES=0 python -m pixelclean.detect.filter.train_cross \
        --model models/koelectra-base --with-synth 2000 --out models/stage2_cross

끝나면 MSR val로 임계값을 고르고 test·wild(+OCR 노이즈 3%)에서 LightGBM(eval/msr.py)과 같은 지표를 찍는다.
MSR test·wild는 ROLES가 학습을 막는다. 후보·본문 값은 출력하지 않는다. fp16은 Pascal에서 자동으로 꺼진다.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import Dataset
from transformers import (AutoModelForSequenceClassification, AutoTokenizer, DataCollatorWithPadding, Trainer,
                          TrainingArguments)

from pixelclean.data.augment import ocr_noise
from pixelclean.data.loaders.msr import Candidate, load_split
from pixelclean.detect.filter.cross import CAND_CLOSE, CAND_OPEN, build_input, load_cross
from pixelclean.detect.filter.train import candidates
from pixelclean.detect.model.train import use_fp16
from pixelclean.eval.msr import prf


class PairDataset(Dataset):
    def __init__(self, items: list[tuple[str, int]], tok):
        self.items, self.tok = items, tok

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, i: int) -> dict:
        text, label = self.items[i]
        enc = self.tok(text, truncation=True, max_length=256)
        enc["labels"] = label
        return enc


class WeightedTrainer(Trainer):
    """genuine이 11%뿐이라 양성 손실에 가중치를 준다 — recall 우선(놓치면 마스킹이 안 된다)."""
    pos_weight = 3.0

    def compute_loss(self, model, inputs, return_outputs=False, **kwargs):
        labels = inputs.pop("labels")
        outputs = model(**inputs)
        weight = torch.tensor([1.0, self.pos_weight], device=outputs.logits.device)
        loss = torch.nn.functional.cross_entropy(outputs.logits, labels, weight=weight)
        return (loss, outputs) if return_outputs else loss


def binary_metrics(eval_pred) -> dict:
    logits, labels = eval_pred
    pred = np.argmax(logits, axis=-1)
    r = prf(list(zip(pred.tolist(), labels.tolist())))
    return {"precision": r["precision"], "recall": r["recall"], "f1": r["f1"]}


def to_items(cands: list[Candidate]) -> list[tuple[str, int]]:
    return [(build_input(c.text, c.start, c.end), c.label) for c in cands]


def synth_items(n_screens: int) -> list[tuple[str, int]]:
    # filter/train.py의 3-class 라벨: 0=genuine, 1=placeholder, 2=irrelevant → 이진
    return [(build_input(t, s, e), int(y == 0)) for t, s, e, y in candidates(n_screens, seed=1, split="train")]


def evaluate_split(score, split: str, noise: float = 0.0, threshold: float = 0.5, limit: int = 0) -> dict:
    cands, unlocated = load_split(split, "evaluate", limit)
    if noise:
        cands = [Candidate(ocr_noise(c.text, noise, seed=i), c.start, c.end, c.label, c.secret_type)
                 for i, c in enumerate(cands)]
    probs = score([(c.text, c.start, c.end) for c in cands])
    r = prf([(int(p >= threshold), c.label) for p, c in zip(probs, cands)])
    return {"split": split, "noise": noise, "threshold": threshold, "n": len(cands), "unlocated": unlocated, **r}


def pick_threshold(score, limit: int = 0) -> float:
    """MSR val에서 recall ≥ 0.9를 지키는 범위에서 F1이 가장 높은 임계값."""
    cands, _ = load_split("val", "validate", limit)
    probs = np.array(score([(c.text, c.start, c.end) for c in cands]))
    labels = [c.label for c in cands]
    best, best_f1 = 0.5, -1.0
    for thr in np.arange(0.1, 0.95, 0.05):
        r = prf([(int(p >= thr), y) for p, y in zip(probs, labels)])
        if r["recall"] >= 0.9 and r["f1"] > best_f1:
            best, best_f1 = float(thr), r["f1"]
    return round(best, 2)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="monologg/koelectra-base-v3-discriminator",
                    help="서버에서는 models/koelectra-base (safetensors 변환본). 비교군: microsoft/codebert-base")
    ap.add_argument("--out", default="models/stage2_cross")
    ap.add_argument("--epochs", type=float, default=2)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--lr", type=float, default=3e-5)
    ap.add_argument("--n", type=int, default=0, help="MSR train 상한 (0=전체 40k)")
    ap.add_argument("--with-synth", type=int, default=2000, help="섞을 합성 화면 수 (0=안 섞음)")
    ap.add_argument("--eval-limit", type=int, default=0, help="평가 분할 상한 (빠른 확인용)")
    ap.add_argument("--seed", type=int, default=13)
    args = ap.parse_args()

    train, _ = load_split("train", "train", args.n)
    val, _ = load_split("val", "validate", args.eval_limit)
    items = to_items(train) + (synth_items(args.with_synth) if args.with_synth else [])
    print(f"train items={len(items)} (msr={len(train)}, genuine={sum(y for _, y in items)})  val={len(val)}")

    tok = AutoTokenizer.from_pretrained(args.model)
    tok.add_special_tokens({"additional_special_tokens": [CAND_OPEN, CAND_CLOSE, "⏎"]})
    model = AutoModelForSequenceClassification.from_pretrained(args.model, num_labels=2)
    model.resize_token_embeddings(len(tok))

    warmup = int(0.1 * args.epochs * math.ceil(len(items) / args.batch))
    trainer = WeightedTrainer(
        model=model,
        args=TrainingArguments(
            output_dir=args.out, num_train_epochs=args.epochs, per_device_train_batch_size=args.batch,
            per_device_eval_batch_size=args.batch * 2, learning_rate=args.lr, warmup_steps=warmup, weight_decay=0.01,
            eval_strategy="epoch", save_strategy="epoch", save_total_limit=1, load_best_model_at_end=True,
            metric_for_best_model="f1", fp16=use_fp16(), seed=args.seed, report_to=[], logging_steps=50),
        train_dataset=PairDataset(items, tok), eval_dataset=PairDataset(to_items(val), tok),
        data_collator=DataCollatorWithPadding(tok), compute_metrics=binary_metrics)
    trainer.train()
    trainer.save_model(args.out)
    tok.save_pretrained(args.out)

    score = load_cross(args.out)
    thr = pick_threshold(score, args.eval_limit)
    results = [evaluate_split(score, "test", 0.0, thr, args.eval_limit),
               evaluate_split(score, "test", 0.03, thr, args.eval_limit),
               evaluate_split(score, "wild", 0.0, thr, args.eval_limit)]
    print(f"\nthreshold(val, recall≥0.9 중 F1 최대) = {thr}")
    print("| split | noise | precision | recall | F1 | FPR | n |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for r in results:
        print(f"| {r['split']} | {r['noise']} | {r['precision']:.3f} | {r['recall']:.3f} | {r['f1']:.3f} | "
              f"{r['fpr']:.3f} | {r['n']} |")
    Path(args.out, "msr_eval.json").write_text(json.dumps({"threshold": thr, "results": results}, indent=1),
                                               encoding="utf-8")
    print(f"saved → {args.out}  (비교: LightGBM stage2_msr_synth = test F1 0.849 / noise 0.833 / wild FPR 0.084)")


if __name__ == "__main__":
    main()
