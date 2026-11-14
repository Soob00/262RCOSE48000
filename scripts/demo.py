"""중간점검 시연용: 텍스트 → 탐지 결과를 터미널에 보여 준다 (OCR·서버 없이, 가짜 값만).

    .venv/Scripts/python scripts/demo.py            # 준비된 예시 5개
    .venv/Scripts/python scripts/demo.py --noise    # 같은 예시에 OCR 흉내 노이즈 3%를 입혀서

보여 주는 것: 룰(충실판)만 / 룰 + 구조 후보 / 전체(판별기까지) 세 모드가 같은 텍스트에서 무엇을 잡는지.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # 저장소 루트 — 어디서 실행해도 pixelclean을 찾게

from pixelclean.data.augment import ocr_noise  # noqa: E402
from pixelclean.data.synth.fakes import Fakes
from pixelclean.detect.pipeline import detect

f = Fakes(seed=2026)
EXAMPLES = [
    ("터미널 .env",      f"$ cat .env\nDB_PASS={f.password()}\nDATABASE_URL={f.connection_string()}\nSESSION_ID={f.hash_or_id()}"),
    ("UI 표(라벨 자리)", f"API 설정\nClient ID  {f.hash_or_id()}\nClient Secret  {f.generic_hex_key()}\nCallback URL  https://app.example.com/cb"),
    ("채팅(한국어)",     f"서버 비번 {f.password()} 이야 바꾸지 말고 써\n배포 커밋은 {f.hash_or_id()} 입니다"),
    ("키워드가 OCR로 깨짐", f"PASSW0RD = {f.password()}\nAPI_KEY=YOUR_API_KEY_HERE"),
    ("curl 헤더",        f"$ curl -H \"Authorization: Bearer {f.jwt()}\" https://api.internal/v1/users"),
]
MODES = (("rules", "룰(충실판)"), ("rules+struct", "룰+구조 후보"), ("full", "전체(+판별기)"))


def show(title: str, text: str) -> None:
    print(f"\n=== {title} ===")
    print(text)
    for mode, label in MODES:
        spans = [s for s in detect([text], mode=mode, scope="all") if s.type not in ("placeholder", "hash_or_id")]
        found = ", ".join(f"{s.type}«{text[s.start:s.end]}»" for s in spans) or "(없음)"
        print(f"  [{label:9s}] {found}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--noise", action="store_true", help="OCR 혼동 노이즈 3%를 입힌다")
    args = ap.parse_args()
    for i, (title, text) in enumerate(EXAMPLES):
        show(title + (" + 노이즈 3%" if args.noise else ""), ocr_noise(text, 0.03, seed=i) if args.noise else text)


if __name__ == "__main__":
    main()
