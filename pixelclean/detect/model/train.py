"""Stage 1 학습: KoELECTRA-base 문자 단위 BIO 토큰분류 (HF Trainer). GPU 환경(학교 GPU·Colab)에서 실행한다.

    python -m pixelclean.detect.model.train --train data/synth_v1.jsonl --out models/stage1 \
        --model monologg/koelectra-base-v3-discriminator --epochs 5
    # 비교군: --model xlm-roberta-base

학습 데이터는 build.py가 만든 JSONL(블록 text + spans). KDPII·SPY·평가셋은 --train에 넣을 수 없다(loaders.check_role).
"""
from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import Dataset
from transformers import (AutoModelForTokenClassification, AutoTokenizer, DataCollatorForTokenClassification,
                          Trainer, TrainingArguments)

from pixelclean.data.augment import ocr_noise
from pixelclean.data.loaders import check_role
from pixelclean.data.synth.templates import assert_no_holdout
from pixelclean.data.to_char_bio import bio_to_spans, spans_to_bio
from pixelclean.detect.model.chars import to_words, windows
from pixelclean.eval.metrics import Counts
from pixelclean.schema import NL_TOKEN, bio_labels

LABELS = bio_labels()
LABEL2ID = {l: i for i, l in enumerate(LABELS)}
ENTITY_LOSS_WEIGHT = 3.0  # B/I 손실 가중 — recall 우선


def use_fp16() -> bool:
    """Tensor Core가 있는 GPU(Volta 이상, compute capability 7.0+)에서만 fp16을 쓴다.

    학교 서버의 TITAN Xp는 Pascal(6.1)이라 Tensor Core가 없고 fp16 연산이 fp32의 1/64 속도다.
    켜면 메모리는 줄지만 학습이 오히려 느려진다. bf16은 Ampere 이상에서만 동작하므로 쓰지 않는다.
    """
    return torch.cuda.is_available() and torch.cuda.get_device_capability()[0] >= 7


Row = tuple[str, list[str]]


def read_jsonl(path: str, dataset: str, purpose: str, noise: float = 0.0) -> list[list[Row]]:
    """화면별 [(블록 텍스트, 문자 태그)] — 윈도우로 자른 뒤. 분할은 화면 단위로 해야 같은 화면의 윈도우가 양쪽에 안 들어간다."""
    check_role(dataset, purpose)  # 평가 전용 데이터가 학습에 섞이는 것을 코드로 막는다
    screens = []
    # splitlines()는  ·\x1c 같은 유니코드 구분자에서도 끊어 실제 이슈 텍스트(MSR) 레코드를 쪼갠다 → "\n"만으로 나눈다
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").split("\n")):
        if not line.strip():
            continue
        rec = json.loads(line)
        if dataset == "synth":
            if "templates" not in rec:
                raise ValueError(f"{path}: templates 필드가 없다 — HOLDOUT 포함 여부를 알 수 없으니 "
                                 "build --split train으로 다시 만들 것")
            assert_no_holdout(rec["templates"])
        rows = []
        for block in rec["blocks"]:
            text = block["text"]
            tags = spans_to_bio(text, [tuple(s) for s in block["spans"]])
            if noise:
                text = ocr_noise(text, noise, seed=i)  # 길이 보존 → 태그 그대로
            for a, b in windows(len(text)):
                rows.append((text[a:b], tags[a:b]))
        screens.append(rows)
    return screens


class CharDataset(Dataset):
    def __init__(self, rows: list[tuple[str, list[str]]], tokenizer):
        self.rows, self.tok = rows, tokenizer

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, i: int) -> dict:
        text, tags = self.rows[i]
        enc = self.tok(to_words(text), is_split_into_words=True, truncation=True, max_length=512)
        labels, seen = [], set()
        for wid in enc.word_ids():
            # 문자의 첫 서브워드만 학습하고 나머지·특수 토큰은 -100
            labels.append(LABEL2ID[tags[wid]] if wid is not None and wid not in seen else -100)
            seen.add(wid)
        enc["labels"] = labels
        return enc


class WeightedTrainer(Trainer):
    def compute_loss(self, model, inputs, return_outputs=False, **kwargs):
        labels = inputs.pop("labels")
        outputs = model(**inputs)
        weight = torch.full((len(LABELS),), ENTITY_LOSS_WEIGHT, device=outputs.logits.device)
        weight[0] = 1.0
        loss = torch.nn.functional.cross_entropy(outputs.logits.view(-1, len(LABELS)), labels.view(-1),
                                                 weight=weight, ignore_index=-100)
        return (loss, outputs) if return_outputs else loss


def span_metrics(eval_pred) -> dict:
    """문자 단위 예측을 스팬으로 묶어 프로젝트 공통 지표(80% 겹침)로 잰다."""
    logits, labels = eval_pred
    counts = Counts()
    for pred_row, gold_row in zip(np.argmax(logits, axis=-1), labels):
        keep = gold_row != -100
        counts.add(bio_to_spans([LABELS[i] for i in gold_row[keep]]), bio_to_spans([LABELS[i] for i in pred_row[keep]]))
    s = counts.summary()
    return {"recall": s["recall"], "precision": s["precision"], "zero_leak": s["zero_leak_rate"]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", required=True)
    ap.add_argument("--train-dataset", default="synth", help="loaders.ROLES의 데이터셋 이름 (역할 검사용)")
    ap.add_argument("--out", default="models/stage1")
    ap.add_argument("--model", default="monologg/koelectra-base-v3-discriminator")
    ap.add_argument("--epochs", type=float, default=5)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--lr", type=float, default=5e-5)
    ap.add_argument("--noise", type=float, default=0.0, help="OCR을 안 거친 텍스트에만 >0")
    ap.add_argument("--max-rows", type=int, default=0)
    ap.add_argument("--seed", type=int, default=13)
    args = ap.parse_args()

    screens = read_jsonl(args.train, args.train_dataset, "train", args.noise)
    random.Random(args.seed).shuffle(screens)
    n_dev = max(1, len(screens) // 10)
    # dev는 학습 템플릿 안의 인도메인 — 조기 종료용일 뿐. 보고 수치는 HOLDOUT 템플릿(ablation --split holdout)에서 낸다
    dev_rows = [r for s in screens[:n_dev] for r in s]
    train_rows = [r for s in screens[n_dev:] for r in s]
    if args.max_rows:
        train_rows = train_rows[:args.max_rows]
    print(f"screens train={len(screens) - n_dev} dev={n_dev}  windows train={len(train_rows)} dev={len(dev_rows)}")

    tok = AutoTokenizer.from_pretrained(args.model)
    tok.add_special_tokens({"additional_special_tokens": [NL_TOKEN]})
    model = AutoModelForTokenClassification.from_pretrained(
        args.model, num_labels=len(LABELS), id2label=dict(enumerate(LABELS)), label2id=LABEL2ID)
    model.resize_token_embeddings(len(tok))

    # warmup_ratio는 transformers 5에서 없어졌다 — 스텝 수로 직접 준다
    warmup = int(0.1 * args.epochs * math.ceil(len(train_rows) / args.batch))
    trainer = WeightedTrainer(
        model=model,
        args=TrainingArguments(
            output_dir=args.out, num_train_epochs=args.epochs, per_device_train_batch_size=args.batch,
            per_device_eval_batch_size=args.batch * 2, learning_rate=args.lr, warmup_steps=warmup, weight_decay=0.01,
            eval_strategy="epoch", save_strategy="epoch", save_total_limit=1, load_best_model_at_end=True,
            metric_for_best_model="recall", fp16=use_fp16(), seed=args.seed, report_to=[],
            logging_steps=50),
        train_dataset=CharDataset(train_rows, tok), eval_dataset=CharDataset(dev_rows, tok),
        data_collator=DataCollatorForTokenClassification(tok), compute_metrics=span_metrics)
    trainer.train()
    print(trainer.evaluate())
    trainer.save_model(args.out)
    tok.save_pretrained(args.out)


if __name__ == "__main__":
    main()
