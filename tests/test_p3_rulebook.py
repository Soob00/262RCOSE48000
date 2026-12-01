"""P3 — 실제 화면에서 깨지던 룰북 문장 셋: 해시처럼 생겨도 시크릿 키 이름 뒤면 가린다(2절 단서), 혼자 있는 호스트명은 가리지 않는다(5절), 대화의 답 말풍선(보낸 시각이 한 줄로 붙던 것).

docs/PLAN_v3.12.md의 문제 G3. 사례의 값은 전부 지어낸 것이다. 좌표가 있는 사례는 OCR 조각(병합 전) 배치다.
"""
import pytest

from pixelclean.blocks.merge import join_fragments, merge_lines
from pixelclean.detect.pipeline import detect
from pixelclean.detect.rules.structural import secret_key_name
from pixelclean.schema import AUX_TYPES, Block, TextLine

PW28 = "Hq7ZtLm2XwRk9PdNc4VbYs6JfGa8"
PW24 = "tR8mQw2xk4ZpLhN7cV5bYs3J"
HEX40 = "c82334673df5120ac90548c3760f5ee4b242281f"
HEX48 = "9b04e7c1a35f82d60e4b7a19c3f5028d6e1b47a0c92f35d8"
HEX32 = "4c1e09b7a52d8f306e7b1a94c05d2f83"
KO1, KO2 = "점검 내용을 정리하는 중입니다.", "값 반영 뒤 다음 단계로 넘어갑니다."
JWT = ["eyJhbGciOiAiSFMyNTYiLCAidHlwljoglkpXVCJ9.eyJzd", "WliOiAiMzM5NDcyNDkoNSIsICJuYW1lJjoglmJyYW5k",
       "b25wcmFOdCIsICJpYXQiOiAxNzAwMDAwMDAwfQE", "hGFDBA6IMwIC905CO_mgvK_OF4MVKoAcTYGmQ41", "ehM"]   # OCR이 둘째 점을 `E`로 읽은 JWT
# 개인 키 본문 줄(지어낸 base64)
B = ["RHqsmLVnAaMerwhJDJZypZXIbZsLhnjQIj5pQkFuG7Z1XTN1dJAIz9Shb7qZ",
     "IkZXGeRufuC3iDje+3536/u9zK+n21xp2A4ql/oL9tTsZ7sZEnpnQiKYba+H",
     "YpI6ZCXdF+Z381g/1dyEfzqn/C2XoxuMkWVZFYmCu2OF/wrrjAlz+LeTsBwi",
     "9VamUiIlYciZc8GWRQEG577WL6TpBgHkkTcKmwz9rDNFecC2XBndAwDOQnDt",
     "oNIQnCm/8zVu4MoJgIdwFoxl6Odqrpr39tp2fCIT5ejHUEuA1gNObCmQhAwb",
     "8M25Yx9h3Bjp+nIH7to7dkdqbGJRDbg1YWC7ZgvMBelFgMffhfm1jKvZgavB"]


def masked(text: str) -> list[tuple[str, str]]:
    """가린 글자와 타입 (글자만 넣는 사례)."""
    return [(text[sp.start:sp.end], sp.type) for sp in detect([text], mode="full", scope="mvp") if sp.type not in AUX_TYPES]


def masked_text(text: str, **kw) -> list[str]:
    return [text[sp.start:sp.end] for sp in detect([text], mode="full", **kw) if sp.type not in AUX_TYPES]


def L(text: str, x: float, y: float, w: float, h: float) -> TextLine:
    return TextLine(text=text, box=(x, y, w, h), confidence=0.95)


def screen(*rows: tuple[str, float, float]) -> list[Block]:
    """(글자, x, y) 줄들 — 줄마다 블록 하나. 글자 폭 9, 줄 높이 16."""
    return [Block(lines=[TextLine(text=t, box=(x, y, 9.0 * len(t), 16.0))]) for t, x, y in rows]


def masked_on(blocks: list[Block], **kw) -> list[str]:
    return sorted(blocks[sp.block].text[sp.start:sp.end] for sp in detect(blocks, mode="full", **kw) if sp.type not in AUX_TYPES)


def leaked(raw: list[TextLine], pieces: list[str]) -> list[str]:
    """조각(줄 전체 또는 줄의 일부) 가운데 80% 미만으로 가려진 것. 짧은 조각은 줄 전체일 때만 그 줄로 본다."""
    blocks = merge_lines(raw)
    spans = [s for s in detect(blocks, mode="full", scope="mvp") if s.type not in AUX_TYPES]
    out = []
    for p in pieces:
        best, found = 0.0, False
        for bi, b in enumerate(blocks):
            for ln, off in zip(b.lines, b.line_offsets()):
                if p == ln.text.strip() or (len(p) > 4 and p in ln.text):
                    found = True
                    a = off + ln.text.find(p)
                    best = max(best, sum(any(s.block == bi and s.start <= i < s.end for s in spans) for i in range(a, a + len(p))) / len(p))
        assert found, p
        if best < 0.8:
            out.append(p)
    return out


def test_wrapped_tail_beside_chat_timestamp():
    # 내가 보낸 말풍선의 마지막 줄 왼쪽에 보낸 시각 — 조각 잇기가 `오후 3:47 5432/svc` 한 줄로 만든다
    raw = [L("접속 정보 공유합니다.", 381, 541, 332, 24), L(f"postgres://svc:{PW24}@ledger-pg.corp:", 172, 592, 542, 26),
           L("5432/svc", 170, 616, 85, 28), L("3:47", 111, 630, 46, 20), L("오후", 76, 631, 36, 18)]
    assert leaked(raw, [f"postgres://svc:{PW24}@ledger-pg.corp:", "5432/svc"]) == []
    blocks = merge_lines(raw)
    assert not [s for s in detect(blocks, mode="full", scope="mvp") if "3:47" in blocks[s.block].text[s.start:s.end]]   # 시각은 가리지 않는다


def test_chat_timestamp_is_not_joined_to_the_bubble_text():
    # OCR은 시각을 따로 읽는다. 같은 행의 가까운 조각이라고 이으면 `오후 8:45 maple2740`이 된다
    rows = join_fragments([L("오후 8:45", 290, 109, 47, 15), L("maple2740", 342, 107, 72, 18)])
    assert sorted(r.text for r in rows) == ["maple2740", "오후 8:45"]
    rows = join_fragments([L("오후", 76, 631, 36, 18), L("3:47", 111, 630, 46, 20), L("5432/svc", 170, 616, 85, 28)])
    assert sorted(r.text for r in rows) == ["5432/svc", "오후 3:47"]                    # 두 조각으로 읽힌 시각끼리는 잇는다
    assert [r.text for r in join_fragments([L("오전 회의", 10, 10, 70, 18), L("자료 공유", 84, 10, 70, 18)])] == ["오전 회의 자료 공유"]
    assert [r.text for r in join_fragments([L("10:42", 10, 10, 45, 18), L("deploy started", 60, 10, 120, 18)])] == ["10:42 deploy started"]


def test_answer_bubble_beside_its_timestamp():
    # 내가 보낸 답 말풍선: 왼쪽에 시각(작은 글씨에서는 시각 자체도 틀리게 읽힌다)
    for stamp in ("오후 8:45", "오후 31리", "오후 5.23"):
        raw = [L("젠킨스 비번 뭐였지?", 20, 60, 150, 18), L("오후 8:40", 176, 62, 47, 14),
               L(stamp, 290, 109, 47, 15), L("maple2740", 342, 107, 72, 18)]
        assert leaked(raw, ["maple2740"]) == [], stamp


@pytest.mark.parametrize("line", ["client_secret = {}", "X-Api-Key: {}", "JWT_SECRET={}", '"accessToken": "{}"'])
def test_hash_looking_value_after_secret_key_name_is_masked(line):
    import random
    r = random.Random(311)
    for _ in range(25):   # 판별기는 값에 따라 절반쯤 해시로 내렸다 — 값이 무엇이든 가려야 한다
        v = "".join(r.choice("0123456789abcdef") for _ in range(40))
        assert [m[0] for m in masked(line.format(v))] == [v]


@pytest.mark.parametrize("text", [
    f"etag: {HEX40}", f"commit {HEX40}", f"api_key_hash = {HEX40}", f"next_page_token: {HEX40}",
    "entity_mask2_token=entity_mask2_token,", f"Digest: sha256:{HEX40}{HEX40[:24]}",
])
def test_hashes_after_ordinary_names_stay_unmasked(text):
    assert masked(text) == []


def test_secret_key_name():
    assert all(secret_key_name(w) for w in ["client_secret", "X-Api-Key", "JWT_SECRET", "accessToken", "CLIENT SECRET", "api_key"])
    assert not any(secret_key_name(w) for w in ["cache_key", "key", "signature", "csrf_token", "next_page_token", "api_key_hash", "Authorization"])


def test_value_below_key_line_with_space_before_equals():
    # 말풍선이 `client_secret =` 뒤에서 줄을 바꿨다
    raw = [L("값은 이걸로 넣어 주세요", 14, 20, 150, 14), L("client_secret =", 14, 42, 96, 14), L(HEX40, 14, 59, 194, 12)]
    assert leaked(raw, [HEX40]) == []


def test_bearer_value_with_broken_jwt_dots_is_masked_on_every_line():
    widths = [378, 386, 380, 383, 39]   # 말풍선 폭에서 접힌 줄들 — 글자 수와 상관없이 폭이 거의 같다
    raw = [L("Authorization: Bearer", 18, 168, 180, 22)] + [L(t, 18, 192 + 24 * i, widths[i], 22) for i, t in enumerate(JWT)]
    assert leaked(raw, JWT) == []


def test_hostname_in_a_chat_line_is_not_a_password():
    raw = [L("넵 확인했습니다", 20, 20, 110, 18), L("배포 대상:prod-db-01.internal", 20, 60, 230, 18), L("배포 전에 한 번 더 확인 부탁드립니다.", 20, 100, 300, 18)]
    blocks = merge_lines(raw)
    assert [s for s in detect(blocks, mode="full", scope="mvp") if s.type not in AUX_TYPES] == []
