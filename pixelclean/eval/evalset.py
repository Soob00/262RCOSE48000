"""실제 화면 평가셋(evalset/*.png + 같은 이름 .json) E2E 평가: OCR → 탐지 → 박스를 정답 박스와 비교.

    python -m pixelclean.eval.evalset --dir evalset            # 개발용(dev) 분할만 — 평소에는 이것만 본다
    python -m pixelclean.eval.evalset --dir evalset --split test   # 잠금 테스트 분할 — 발표 직전 한 번
    python -m pixelclean.eval.evalset --dir redteam/R1/real --split all --dump out/r1.jsonl --ocr-cache out/r1_ocr.json

누출 판정은 e2e.py와 같다: 정답 박스 면적의 80% 이상이 마스킹 박스로 덮이지 않으면 그 값(span_id)은 미탐.
줄바꿈된 값은 박스 중 하나라도 새면 미탐. 집계는 MVP 5종(SECRET_TYPES)만.

OCR 통계(정답 값 `text`가 있는 라벨만): 줄 검출(정답 박스 위에 OCR 줄이 있나) · 무오류(값이 그대로 읽혔나) · 글자 오류율.
탐지기가 보는 텍스트(조각을 이은 줄)로 잰다. "OCR 기준 미탐" = 무오류로 읽힌 값만 분모로 한 미탐률(주 KPI).
미탐 단계(마지막 모드가 full일 때): 놓친 값이 OCR·후보 생성·판별기·정책·줄바꿈 가운데 어디서 떨어졌는지 — eval/attrib.py.
--dump는 화면·값 단위 결과를 남긴다(짝 비교·미탐 검수용, 값 글자는 쓰지 않는다).
--ocr-cache에는 화면의 OCR 텍스트가 그대로 들어간다(평가셋은 가짜 값) — git이 무시하는 경로(out/, 저장소 밖)에만 둔다.
--out은 값마다 한 줄인 TSV다: 정답 글자와 그 자리의 OCR 글자가 들어간다 — 미탐이 OCR 손실인지 탐지 누락인지, 오탐이 어떤 줄인지
사람이 나눌 때 쓴다. 값 글자가 파일로 남으므로 --ocr-cache와 같은 경로 규칙을 따른다(추적 경로면 실행을 거부한다).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

from pixelclean.blocks.backmap import span_to_boxes, spans_to_boxes
from pixelclean.blocks.merge import merge_lines
from pixelclean.detect.filter import model_version
from pixelclean.detect.pipeline import default_scope, detect, normalize_ocr_text
from pixelclean.eval.attrib import LABELS, STAGES, attribute, trace
from pixelclean.eval.metrics import OVERLAP, box_coverage, box_iou, masked_area, percentile, substring_edit_distance, wilson
from pixelclean.ocr.engine import load_engine, run_ocr
from pixelclean.schema import AUX_TYPES, SECRET_TYPES, TextLine

CACHE_FORMAT = "pixelclean-ocr-cache"


def _squash(s: str) -> str:
    return "".join(normalize_ocr_text(s).split())


def _reading_order(items: list, box=lambda it: it.box) -> list:
    """위→아래, 같은 행 안에서는 왼쪽→오른쪽. 행 = 세로 중심이 줄 높이 절반 안에서 겹치는 것(1px 어긋난 조각이 뒤바뀌지 않게)."""
    rows: list[list] = []
    for it in sorted(items, key=lambda it: box(it)[1] + box(it)[3] / 2):
        cy, h = box(it)[1] + box(it)[3] / 2, box(it)[3]
        if rows and abs(cy - (box(rows[-1][0])[1] + box(rows[-1][0])[3] / 2)) < 0.5 * max(h, box(rows[-1][0])[3]):
            rows[-1].append(it)
        else:
            rows.append([it])
    return [it for row in rows for it in sorted(row, key=lambda it: box(it)[0])]


def ocr_read(lines: list, boxes: list[dict]) -> tuple[bool, bool, int, int] | None:
    """한 정답 값(span)의 OCR 상태: (줄 검출, 무오류, 편집거리, 값 길이). 값이 비었으면 None. 공백은 빼고 비교한다.
    lines는 탐지기가 보는 줄(merge_lines 뒤)이다. 줄바꿈된 값은 박스마다 값 전체가 적혀 있고(전부 같은 text → 한 번만),
    PEM은 줄마다 그 줄의 글자가 적혀 있다(읽는 순서대로 전부 잇는다 — 글자가 같은 줄도 지우지 않는다)."""
    texts = [_squash(b["text"]) for b in _reading_order(boxes, box=lambda b: b["box"])]
    gold = texts[0] if len(set(texts)) == 1 else "".join(texts)
    if not gold:
        return None
    hit = [[box_iou(ln.box, tuple(b["box"])) > 0 for ln in lines] for b in boxes]
    found = all(any(row) for row in hit)
    over = [ln for i, ln in enumerate(lines) if any(row[i] for row in hit)]
    dist = substring_edit_distance(gold, "".join(_squash(ln.text) for ln in _reading_order(over)))
    return found, dist == 0, dist, len(gold)


def load_cache(path: Path, want: dict) -> tuple[dict, dict[str, list[TextLine]]]:
    """OCR 캐시(JSON)를 읽는다. 키는 이미지 내용 해시라 폴더·파일 이름이 달라도 섞이지 않는다.
    만든 OCR 설정(want의 키들)이 지금 요청과 다르면 멈춘다 — 한국어 모델 캐시가 '영문 모델 결과'로 집계되는 것을 막는다."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("format") != CACHE_FORMAT:
        raise SystemExit(f"{path}: OCR 캐시 형식이 아니다")
    meta = doc["meta"]
    diff = {k: (meta.get(k), v) for k, v in want.items() if meta.get(k) != v}
    if diff:
        raise SystemExit(f"{path}: 다른 OCR 설정으로 만든 캐시다 (캐시, 요청) {diff} — 설정마다 캐시 파일을 따로 쓴다")
    return meta, {k: [TextLine.model_validate(d) for d in v] for k, v in doc["images"].items()}


def save_cache(path: Path, meta: dict, images: dict[str, list[TextLine]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"format": CACHE_FORMAT, "meta": meta,
                                "images": {k: [ln.model_dump() for ln in v] for k, v in images.items()}},
                               ensure_ascii=False), encoding="utf-8")


def _git(*a: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *a], capture_output=True, text=True, timeout=5)


def _git_commit() -> str:
    """탐지 코드 기준 커밋. 탐지 코드(pixelclean/detect·blocks·ocr)나 기본 모델이 커밋과 다르면 +dirty."""
    try:
        head = _git("rev-parse", "--short", "HEAD")
        if head.returncode != 0 or not head.stdout.strip():
            return "unknown"
        dirty = _git("status", "--porcelain", "--", "pixelclean/detect", "pixelclean/blocks", "pixelclean/ocr", "models")
        return head.stdout.strip() + ("+dirty" if dirty.stdout.strip() else "")
    except Exception:
        return "unknown"


def _refuse_tracked(path: Path) -> None:
    """OCR 캐시와 값별 TSV는 화면 텍스트를 담는다 — 저장소 안인데 git이 무시하지 않는 경로면 멈춘다(실수로 커밋되지 않게)."""
    try:
        if _git("check-ignore", "-q", str(path)).returncode == 1:
            raise SystemExit(f"{path}: git이 무시하지 않는 경로다. 화면 텍스트가 든 파일(OCR 캐시·값별 TSV)은 out/ 이나 저장소 밖에 둔다")
    except (OSError, subprocess.SubprocessError):
        pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path, default=Path("evalset"))
    ap.add_argument("--split", default="dev", choices=["dev", "test", "all"])
    ap.add_argument("--modes", default="rules,rules+entropy,rules+struct,full")
    ap.add_argument("--scope", default=default_scope(), choices=["mvp", "all"],
                    help="mvp = 개발 시크릿만(기본, PIXELCLEAN_SCOPE), all = 개인정보 박스도 낸다 — 오탐 박스 수가 달라진다")
    ap.add_argument("--dump", type=Path, help="화면·값 단위 결과 JSONL (값 글자는 쓰지 않는다)")
    ap.add_argument("--ocr-cache", type=Path,
                    help="OCR 결과 JSON. 있으면 읽고 없으면 만든다 — 비교 실험이 같은 OCR을 쓰게. OCR 설정마다 파일을 따로 쓴다")
    ap.add_argument("--rec-lang", help="RapidOCR 인식 모델 언어(korean | en …). 생략하면 기본 엔진")
    ap.add_argument("--out", type=Path,
                    help="값별 결과 TSV: 정답 스팬마다 모드별 누출(1), 오탐 박스마다 위치, 둘 다 그 자리의 OCR 글자. "
                         "정답 글자와 OCR 글자가 들어간다 — git이 무시하는 경로에만 쓴다")
    args = ap.parse_args()
    if args.out:
        _refuse_tracked(args.out)
    modes = args.modes.split(",")
    full = modes[-1]   # OCR 기준 미탐·지연은 마지막 모드(보통 full = 제품 경로)로 낸다
    want = {"rec_lang": args.rec_lang or "default", "ocr": os.environ.get("PIXELCLEAN_OCR", "auto"),
            "det_limit": os.environ.get("PIXELCLEAN_DET_LIMIT", "0")}
    meta, cache = dict(want), {}
    if args.ocr_cache:
        _refuse_tracked(args.ocr_cache)
        if args.ocr_cache.exists():
            meta, cache = load_cache(args.ocr_cache, want)
    # 판별기 경로는 실행 폴더 기준이라 저장소 밖에서 돌리면 모델 없이 규칙식 대체 판별로 조용히 돈다(2026-11-24 레드팀 1차 실행이 그랬다)
    from pixelclean.detect.filter import CROSS_MODEL, DEFAULT_MODEL
    if "full" in modes and not CROSS_MODEL and not DEFAULT_MODEL.exists():
        raise SystemExit(f"판별기 모델 {DEFAULT_MODEL.resolve()}이 없다 — full 모드가 규칙식 대체 판별로 돈다. "
                         "저장소 루트에서 실행하거나 PIXELCLEAN_STAGE2_MODEL을 지정할 것")
    engine = None
    for m in modes:   # 규칙·판별기 지연 로딩을 지연 통계에서 뺀다
        detect(["warmup PASSWORD=Qw8zx21kLm"], mode=m, scope=args.scope)

    gold_n, kind_n = Counter(), Counter()
    miss = {m: Counter() for m in modes}
    miss_kind = {m: Counter() for m in modes}
    pred_n, fp_n, zero_leak, neg_boxes = Counter(), Counter(), Counter(), Counter()
    review_n, link_gray, link_masked = Counter(), Counter(), Counter()   # 룰북 v3.8.1 D3 경고 피로 · D4 회색 표시율
    area, excess, det_ms = defaultdict(list), defaultdict(list), defaultdict(list)
    n_img = n_neg = link_n = 0
    ocr_n = ocr_found = ocr_exact = ocr_dist = ocr_len = miss_read = 0
    ocr_ms = []
    stage_n, stage_read = Counter(), Counter()   # 미탐 단계 분해(full 모드) · 그중 OCR 무오류 값
    decoy_n, decoy_hit = 0, Counter()   # 가리면 안 된다고 라벨한 값(placeholder·hash_or_id 박스) · 그중 가린 것
    fp_rule = Counter()   # 오탐 박스를 낸 규칙(마지막 모드) — 글자는 남기지 않는다
    out_rows = []   # --out: 미탐 원인(OCR 손실 vs 탐지 누락)과 오탐 유형을 사람이 나누는 데 쓴다
    digest = hashlib.sha256()
    if args.dump:
        args.dump.parent.mkdir(parents=True, exist_ok=True)
    dump = args.dump.open("w", encoding="utf-8") if args.dump else None
    try:
        for js in sorted(args.dir.glob("*.json")):
            if js.name == "manifest.jsonl":
                continue
            raw = js.read_bytes()
            ann = json.loads(raw.decode("utf-8"))
            if ann.get("format") != "pixelclean-annotation" or (args.split != "all" and ann.get("split") != args.split):
                continue
            digest.update(js.name.encode() + raw)
            file = ann["image"]["file"]
            img_bytes = (args.dir / file).read_bytes()
            img_key = hashlib.sha256(img_bytes).hexdigest()
            img = np.asarray(Image.open(args.dir / file).convert("RGB"))
            if img_key in cache:
                lines = cache[img_key]
            else:
                if engine is None:
                    if args.rec_lang:
                        from pixelclean.ocr.rapid import RapidEngine
                        engine = RapidEngine(rec_lang=args.rec_lang)
                    else:
                        engine = load_engine()
                    if meta.setdefault("engine", engine.name) != engine.name:
                        raise SystemExit(f"OCR 캐시는 {meta['engine']}로 만들었는데 지금 엔진은 {engine.name}다")
                t0 = time.perf_counter()
                lines = run_ocr(engine, img)
                ocr_ms.append((time.perf_counter() - t0) * 1e3)
                cache[img_key] = lines
            blocks = merge_lines(lines)
            seen = [ln for b in blocks for ln in b.lines]   # 탐지기가 보는 줄 (조각 연결 뒤)
            size = (img.shape[1], img.shape[0])
            spans = defaultdict(list)
            for b in ann["boxes"]:
                if b["type"] in SECRET_TYPES:
                    spans[(b["span_id"], b["type"])].append(b)
            n_img += 1
            n_neg += not spans
            kind = ann.get("screen_kind", "other")
            read = {}
            for key, bs in spans.items():
                gold_n[key[1]] += 1
                kind_n[kind] += 1
                # 자동 라벨 세트는 text가 없을 수 있다 — 있는 값만 OCR 통계에 넣는다
                r = ocr_read(seen, bs) if all(b.get("text") for b in bs) else None
                if r:
                    read[key] = r
                    ocr_n += 1
                    ocr_found += r[0]
                    ocr_exact += r[1]
                    ocr_dist += min(r[2], r[3])
                    ocr_len += r[3]
            links = defaultdict(list)   # D4 정답(라벨 전용 타입). 줄바꿈된 링크도 한 개로 센다(미탐과 같은 스팬 단위)
            for b in ann["boxes"]:
                if b["type"] == "share_link":
                    links[b["span_id"]].append(tuple(b["box"]))
            decoys = defaultdict(list)   # 함정 값: 예시값·해시라고 라벨한 박스 — 가리면 오탐이다
            for b in ann["boxes"]:
                if b["type"] in AUX_TYPES:
                    decoys[b["span_id"]].append(tuple(b["box"]))
            decoy_n += len(decoys)
            link_n += len(links)
            all_gold = [tuple(b["box"]) for bs in spans.values() for b in bs]
            row = {"file": file, "kind": kind, "conditions": ann.get("conditions", []), "modes": {},
                   "spans": [{"span": k[0], "type": k[1], "boxes": len(bs),
                              **(dict(zip(("ocr_found", "ocr_exact", "ocr_dist", "len"), read[k])) if k in read else {})}
                             for k, bs in spans.items()]}
            ocr_at = lambda boxes: " / ".join(ln.text for ln in seen if any(box_iou(ln.box, g) > 0 for g in boxes))
            # ocr_exact: 값이 그대로 읽혔나(ocr_read, 공백 무시). 라벨에 text가 없으면 빈칸
            rows_here = {k: ["gold", file, k[0], k[1], bs[-1].get("text", ""), kind, ocr_at([tuple(b["box"]) for b in bs]),
                             int(read[k][1]) if k in read else ""] for k, bs in spans.items()} if args.out else {}
            for m in modes:
                t0 = time.perf_counter()
                found = detect(blocks, mode=m, scope=args.scope)
                det_ms[m].append((time.perf_counter() - t0) * 1e3)
                out = spans_to_boxes(blocks, found, size)
                rects = [b.box for b in out if b.masked_by_default]
                n_review = sum(b.reason == "needs_review" for b in out)
                review_n[m] += n_review
                gray_links = [b.box for b in out if b.reason == "share_link"]
                link_gray[m] += sum(all(box_coverage(g, gray_links) >= OVERLAP for g in bs) for bs in links.values())
                link_masked[m] += sum(any(box_iou(p, g) > 0 for p in rects for g in bs) for bs in links.values())
                missed, stages, tr = [], {}, None
                for key, bs in spans.items():
                    cover = [box_coverage(tuple(b["box"]), rects) for b in bs]
                    if any(c < OVERLAP for c in cover):
                        miss[m][key[1]] += 1
                        miss_kind[m][kind] += 1
                        missed.append(key[0])
                        miss_read += m == full and key in read and read[key][1]
                        if m == full == "full":   # 단계 분해는 제품 경로에서만 뜻이 있다
                            tr = tr or trace(blocks, scope=args.scope)
                            stage, why = attribute(blocks, tr, bs, cover, read.get(key))
                            stages[key[0]] = [stage, why]
                            stage_n[stage] += 1
                            stage_read[stage] += bool(key in read and read[key][1])
                zero_leak[m] += not missed
                n_fp = sum(all(box_iou(p, g) == 0 for g in all_gold) for p in rects)
                fp_rules = [f"{sp.type}/{sp.rule_id or '?'}" for sp in found for bx in span_to_boxes(blocks[sp.block], sp, size)
                            if bx.masked_by_default and all(box_iou(bx.box, g) == 0 for g in all_gold)]
                if m == full:
                    fp_rule.update(fp_rules)
                pred_n[m] += len(rects)
                fp_n[m] += n_fp
                a, e = masked_area(size, rects, all_gold)
                area[m].append(a)
                excess[m].append(e)
                if not spans:
                    neg_boxes[m] += len(rects)
                hit = [sid for sid, bs in decoys.items() if any(box_coverage(g, rects) >= 0.5 for g in bs)]
                decoy_hit[m] += len(hit)
                if args.out:
                    for key in spans:
                        rows_here[key].append(int(key[0] in missed))
                    out_rows += [["fp", file, "", b.type, "", kind, ocr_at([b.box]), "", *[int(x == m) for x in modes],
                                  f"reason={b.reason} box={[round(v) for v in b.box]}"]
                                 for b in out if b.masked_by_default and all(box_iou(b.box, g) == 0 for g in all_gold)]
                row["modes"][m] = {"missed": missed, "pred": len(rects), "fp": n_fp, "needs_review": n_review,
                                   "masked_area": round(a, 5), "excess_area": round(e, 5), **({"stages": stages} if stages else {}),
                                   **({"decoy_masked": hit} if hit else {}), **({"fp_rules": fp_rules} if fp_rules else {})}
            out_rows += [r + [""] for r in rows_here.values()]
            if dump:
                dump.write(json.dumps(row, ensure_ascii=False) + "\n")
    finally:   # 중간에 죽어도 그때까지의 OCR 결과와 덤프는 남긴다
        if dump:
            dump.close()
        if args.ocr_cache and ocr_ms:
            save_cache(args.ocr_cache, meta, cache)

    total = sum(gold_n.values())
    types = [t for t in SECRET_TYPES if gold_n[t]]
    kinds = sorted(kind_n)
    print(f"dir={args.dir.as_posix()} split={args.split} 이미지 {n_img}장 (음성 {n_neg}) 정답 값 {total}개 {dict(gold_n)}")
    print("| 모드 | 미탐률 (95% 구간) | 무누출 이미지 | 오탐 박스 비율 | 음성 화면 박스 | 가린 면적 · 정답 밖 | "
          + " | ".join(types) + " | " + " | ".join(kinds) + " |")
    print("|" + " --- |" * (6 + len(types) + len(kinds)))
    rows = {}
    for m in modes:
        n_miss = sum(miss[m].values())
        lo, hi = wilson(n_miss, total)
        rows[m] = {"miss": n_miss, "miss_rate": n_miss / max(1, total), "miss_ci": [round(lo, 4), round(hi, 4)],
                   "zero_leak": zero_leak[m] / max(1, n_img),
                   "fp_box_rate": fp_n[m] / max(1, pred_n[m]), "neg_boxes": neg_boxes[m],
                   "masked_area": float(np.mean(area[m])) if area[m] else 0.0,
                   "excess_area": float(np.mean(excess[m])) if excess[m] else 0.0,
                   "needs_review_per_image": review_n[m] / max(1, n_img),
                   "detect_ms_p50": percentile(det_ms[m], 0.5), "detect_ms_p90": percentile(det_ms[m], 0.9),
                   "share_link_gray": link_gray[m], "share_link_masked": link_masked[m], "share_link_gold": link_n,
                   "decoys": decoy_n, "decoys_masked": decoy_hit[m]}
        cells = [m, f"{rows[m]['miss_rate']:.1%} ({lo:.1%}–{hi:.1%})", f"{rows[m]['zero_leak']:.1%}",
                 f"{rows[m]['fp_box_rate']:.1%}", str(neg_boxes[m]),
                 f"{rows[m]['masked_area']:.2%} · {rows[m]['excess_area']:.2%}"]
        cells += [f"{miss[m][t]}/{gold_n[t]}" for t in types] + [f"{miss_kind[m][k]}/{kind_n[k]}" for k in kinds]
        print("| " + " | ".join(cells) + " |")
    print(f"\nscope={args.scope} · 확인 필요(D3) 박스/화면: " + ", ".join(f"{m} {review_n[m] / max(1, n_img):.2f}" for m in modes))
    if fp_rule:
        print(f"오탐 박스의 규칙({full}): " + " · ".join(f"{k} {v}" for k, v in fp_rule.most_common(12)))
    if decoy_n:
        print(f"가리면 안 되는 값(예시값·해시 라벨) {decoy_n}개 중 가린 것: " + ", ".join(f"{m} {decoy_hit[m]}" for m in modes))
    if link_n:
        print(f"공유 링크(D4) 정답 {link_n}개 — 회색 표시: " + ", ".join(f"{m} {link_gray[m]}" for m in modes)
              + " · 잘못 가림: " + ", ".join(f"{m} {link_masked[m]}" for m in modes))
    ocr = {}
    if ocr_n:
        lo, hi = wilson(miss_read, ocr_exact)
        ocr = {"values": ocr_n, "line_found": ocr_found / ocr_n, "exact": ocr_exact / ocr_n, "cer": ocr_dist / max(1, ocr_len),
               "miss_read": miss_read, "miss_rate_read": miss_read / max(1, ocr_exact), "miss_read_ci": [round(lo, 4), round(hi, 4)]}
        print(f"\nOCR(정답 값 {ocr_n}개): 줄 검출 {ocr['line_found']:.1%} · 무오류 {ocr['exact']:.1%} · 글자 오류율 {ocr['cer']:.2%}")
        print(f"OCR 기준 미탐({full}): {miss_read}/{ocr_exact} = {ocr['miss_rate_read']:.1%} ({lo:.1%}–{hi:.1%})")
    if stage_n:
        rows[full]["miss_stages"] = {s: stage_n[s] for s in STAGES if stage_n[s]}
        print(f"미탐 단계({full}, {sum(stage_n.values())}건 · 괄호는 OCR 무오류 값): "
              + " · ".join(f"{LABELS[s]} {stage_n[s]}({stage_read[s]})" for s in STAGES if stage_n[s]))
    lat = {"ocr_ms_p50": percentile(ocr_ms, 0.5), "ocr_ms_p90": percentile(ocr_ms, 0.9), "ocr_measured": len(ocr_ms),
           "detect_ms_p50": percentile(det_ms[full], 0.5), "detect_ms_p90": percentile(det_ms[full], 0.9)}
    print(f"\n지연 ms — 탐지({full}) p50 {lat['detect_ms_p50']:.0f} · p90 {lat['detect_ms_p90']:.0f} / "
          + (f"OCR p50 {lat['ocr_ms_p50']:.0f} · p90 {lat['ocr_ms_p90']:.0f} ({len(ocr_ms)}장 측정)" if ocr_ms
             else "OCR은 캐시를 써서 재지 않았다"))
    if (args.dir / "missing.tsv").exists() or (args.dir.parent / "missing.tsv").exists():
        print("주의: 정답 박스는 자동 라벨(OCR 기반)이다. missing.tsv의 값은 박스가 없어 집계에서 빠져 있다 — 미탐률이 낙관적일 수 있다.")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(["kind", "file", "span", "type", "gold_text", "screen_kind", "ocr_text", "ocr_exact", *modes, "note"])
            w.writerows(out_rows)
        print(f"값별 결과: {args.out} (gold 행의 모드 칸 1 = 누출, fp 행의 모드 칸 1 = 그 모드의 오탐)")
    # docs/contracts.md 7절: time · git_commit · model_version · dataset · metrics. dataset 값은 이전 기록과 같은 형식으로 두고 폴더는 dir에
    with Path("runs.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "git_commit": _git_commit(),
                             "model_version": model_version(), "dataset": f"evalset:{args.split}", "dir": args.dir.as_posix(),
                             "labels_sha256": digest.hexdigest()[:16], "scope": args.scope,
                             "ocr": {**meta, "cached_images": n_img - len(ocr_ms)},
                             "images": n_img, "gold": total, "metrics": rows, "ocr_stats": ocr, "latency": lat},
                            ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
