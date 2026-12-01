"""확인 알림(pixelclean/review.py)과 판별기 경로·기동 검사 (2026-12-01). 값은 전부 가짜다."""
import os

import pytest

from pixelclean.review import needs_review, review_regions
from pixelclean.schema import TextLine


def line(text, conf, h=20.0):
    return TextLine(text=text, box=(10.0, 10.0, 8.0 * len(text), h), confidence=conf)


@pytest.mark.parametrize("ln,expected", [
    (line("DATABASE_URL=postgres://app:Wq7Lm2x@db:5432/app", 0.99), False),   # 선명하게 읽은 줄
    (line("DAtABASE_URL-postgresapp:Kq7mPz2Wn4x", 0.76), True),                   # 신뢰도가 낮다
    (line("CLIFNT SFCRFT=3f9a0c1e7b2d4a6c8e0f", 0.90, h=12), True),          # 작은 글씨 + 조금 낮은 신뢰도
    (line("CLIENT_SECRET=3f9a0c1e7b2d4a6c8e0f", 0.90, h=20), False),            # 보통 크기면 0.80까지는 믿는다
    (line("CLIENT_SECRET=3f9a0c1e7b2d4a6c8e0f", 0.95, h=12), False),            # 작아도 신뢰도가 높으면 알리지 않는다
    (line("배포 설정을 확인하고 있습니다", 0.40), False),                        # 한글 문장 — 개발 시크릿이 없다
    (line("ok 12", 0.30), False),                                                # 영숫자 6자 미만
])
def test_needs_review(ln, expected):
    assert needs_review(ln) is expected


def test_review_regions_return_boxes_only():
    lines = [line("DB_PASSWORD=Kq7mPz2Wn4x", 0.70), line("export PATH=/usr/bin", 0.99)]
    assert review_regions(lines) == [(10.0, 10.0, 8.0 * len("DB_PASSWORD=Kq7mPz2Wn4x"), 20.0)]


@pytest.mark.skipif("PIXELCLEAN_STAGE2_MODEL" in os.environ, reason="경로를 환경변수로 준 실행")
def test_stage2_model_found_from_any_working_directory(tmp_path, monkeypatch):
    from pixelclean.detect.filter import DEFAULT_MODEL, model_version
    monkeypatch.chdir(tmp_path)   # 실행 폴더 기준이던 때는 여기서 판별기를 못 찾고 휴리스틱으로 돌았다
    assert DEFAULT_MODEL.is_absolute() and DEFAULT_MODEL.exists()
    assert "+stage2-" in model_version()
