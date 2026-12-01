"""합친 판(rules-v3.13)에서 같은 일을 두 번 하는 것처럼 보였던 장치들이 실제로는 각자 따로 맡는 꼴.

docs/PLAN_v3.13.2_cleanup.md의 결과(2026-12-01): 아래 장치를 하나씩 지워 보니 평가셋·벤치마크·레드팀 박스 1,738장은 같았고
기존 테스트도 전부 통과했지만, 이 꼴의 가림은 줄었다. 정리할 때 지우지 말라는 고정 테스트다. 값은 전부 지어낸 것이다.
"""
import pytest

from pixelclean.detect.pipeline import detect
from pixelclean.schema import AUX_TYPES


def masked(text: str) -> list[tuple[str, str | None]]:
    return [(text[sp.start:sp.end], sp.reason) for sp in detect([text], mode="full", scope="mvp") if sp.type not in AUX_TYPES]


@pytest.mark.parametrize("text,value", [
    # rules._CONN_SPACED: 스킴 구분자가 `;//`로 읽히고 `@`·포트 쌍점 양옆에 공백 — canon 뷰는 이 꼴을 잇지 못한다
    ("mysql;//app : Kq7mPz2Wn4xR @ orders-db.acme : 3306/app", "mysql;//app : Kq7mPz2Wn4xR @ orders-db.acme : 3306/app"),
    # rules._CONN_NO_SLASH: 스킴 뒤 `//`가 빠지고 쌍점이 `;`로 읽혔다
    ("url: postgresql;app:Kq7mPz2Wn4xR@10.0.3.17:5432/app", "postgresql;app:Kq7mPz2Wn4xR@10.0.3.17:5432/app"),
    # structural._value_at의 환경변수 줄 잇기: 줄 번호가 붙은 셸 기록에서 OCR이 값을 공백으로 갈랐다
    ("12 DB_PASS=Wq7 Lm2x Rt9 KpZ4", "Wq7 Lm2x Rt9 KpZ4"),
    # structural._after_keyword의 타입 주석 자리(v3.9): 합집합 타입·백틱·쌍점 뒤 줄바꿈은 _TYPED_ASSIGN이 받지 않는다
    ('password: str | bytes = "Birch92!Lake"', "Birch92!Lake"),
    ("api_key: string = `Wq7Lm2xRt9KpZ4`", "Wq7Lm2xRt9KpZ4"),
    ('api_key:\n str = "Wq7Lm2xRt9KpZ4"', "Wq7Lm2xRt9KpZ4"),
    # structural.match_keyword의 복합어 끝 혼동 글자 접기(v3.9): 소문자가 섞인 키라 대문자 키 퍼지(v3.12)는 보지 않는다
    ("REDIS_5ecret=Wq7Lm2xRt9KpZ4", "Wq7Lm2xRt9KpZ4"),
])
def test_masked(text, value):
    assert [m[0] for m in masked(text)] == [value]


@pytest.mark.parametrize("text", ["client_secret=48213907561238470912;", "X-Api-Key: 48213907561238470912",
                                  "api_key=\n48213907561238470912"])
def test_digits_after_secret_key_name_kept_for_review(text):
    # filter._secret_key_slot: 숫자만인 값은 _keyed_slot(문자 종류 둘 이상)이 받지 않는다 — 판별기는 해시로 내린다
    assert masked(text) == [("48213907561238470912", "needs_review")]
