"""P2 — 줄바꿈된 값은 모든 줄을 가린다(룰북 6절): 개인 키의 짧은 꼬리와 머리줄, 키만 있는 줄 아래의 값, 여러 줄로 접힌 값의 마지막 줄, 줄을 넘긴 자격증명 URL.

docs/PLAN_v3.12.md의 문제 G2. 사례의 값은 전부 지어낸 것이다. 좌표가 있는 사례는 OCR 조각(병합 전) 배치다.
"""
import pytest

from pixelclean.blocks.merge import merge_lines
from pixelclean.detect.pipeline import detect
from pixelclean.detect.rules import find_pem_across_blocks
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


def test_pem_tail_fragments_between_body_lines_are_masked_text():
    texts = ["-----BEGIN EC PRIVATE KEY-----",
             "uUDPcJcFP8IvA1wGRNeQ1f1Uvd34ygUM1if7DeiKJ17V99\nDj211mMs7M\nmIO54+UZD3IBgiEEcMqPWgFS2HFksWNep/XBvfjzyTRP37",
             "==\n-----END EC PRIVATE KEY-----", "README\nDockerfile"]
    got = [(sp.block, texts[sp.block][sp.start:sp.end]) for sp in find_pem_across_blocks(texts)]
    assert (1, "Dj211mMs7M") in got and (2, "==") in got
    assert not [g for g in got if g[0] == 3]                       # 끝난 뒤의 파일 이름


def test_keyword_split_by_hard_wrap_is_rejoined():
    # 터미널 하드랩: `--from-literal=passw` ↵ `ord=Tiger_49x --from-literal=username=app`
    top = "ubuntu@ip-10-0-3-17:~/api$ kubectl create secret generic db --from-literal=passw"
    blocks = [Block(lines=[TextLine(text=top, box=(0, 0, 9.0 * len(top), 16.0)),
                           TextLine(text="ord=Tiger_49x --from-literal=username=app", box=(0, 20, 9.0 * 41, 16.0))])]
    assert "Tiger_49x" in masked_on(blocks)


def test_value_wrapped_below_key_only_line():
    raw = [L("값은 이걸로 넣어 주세요", 337, 970, 351, 50), L("client_secret=", 337, 1031, 337, 53),
           L(HEX48[:25], 338, 1089, 686, 51), L(HEX48[25:], 337, 1148, 636, 50)]
    assert leaked(raw, [HEX48[:25], HEX48[25:]]) == []


def test_single_character_pem_tail_in_its_own_block():
    raw = [L("-----BEGIN PRIVATE KEY-..-", 16, 63, 164, 14), L(B[0], 13, 79, 457, 20), L("dQ3fT", 13, 99, 44, 14),
           L(B[1], 12, 115, 456, 20), L("+", 16, 139, 7, 7), L(B[2], 12, 151, 458, 20), L("Kp9", 12, 169, 30, 18),
           L(B[3], 12, 187, 453, 20), L("xW4m", 12, 205, 35, 18), L("---END PRIVATE KEY--", 22, 223, 137, 14)]
    assert leaked(raw, [B[0], "dQ3fT", B[1], "+", B[2], "Kp9", B[3], "xW4m"]) == []


def test_pem_header_without_trailing_dashes():
    raw = [L("-----BEGIN PRIVATE KEY", 17, 80, 143, 15), L(B[0], 12, 97, 454, 20), L("G7hd", 11, 114, 39, 21), L(B[1], 12, 133, 456, 19),
           L("+nRq", 13, 151, 36, 18), L(B[2], 13, 168, 455, 21), L("uTeaV", 12, 187, 39, 17), L("--END PRIVATE KEY---", 18, 205, 152, 13)]
    assert leaked(raw, [B[0], "G7hd", B[1], "+nRq", B[2], "uTeaV"]) == []
    # 뒤 대시가 없을 때는 앞 대시가 둘 이상이어야 한다 — 마크다운 목록 항목은 머리줄이 아니다
    assert masked("- BEGIN PRIVATE KEY\nrotate the deploy key every quarter and tell the team") == []


def test_word_shaped_pem_tails_in_ide_with_line_numbers():
    raw = [L("4 -----BEGIN PRIVATE KEY- ---", 36, 68, 233, 16)]
    tails, ys = ["hT2K", "wmfe", "ZQab", "rnyk", "vde8", "MKHR"], [86, 132, 175, 220, 264, 308]
    for i in range(6):
        num = 5 + i
        raw.append(L(f"{num} {B[i]}", 37 if num < 10 else 28, ys[i], 498 if num < 10 else 508, 20))
        raw.append(L(tails[i], 69, ys[i] + 23, 37, 18))
    raw.append(L("11 -----END PRIVATE KEY----.", 28, 353, 232, 19))
    assert leaked(raw, [x for i in range(6) for x in (B[i], tails[i])]) == []
    blocks = merge_lines(raw)
    got = [blocks[s.block].text[s.start:s.end] for s in detect(blocks, mode="full", scope="mvp") if s.type not in AUX_TYPES]
    assert not [g for g in got if g.split()[0].isdigit() and len(g.split()[0]) <= 2]   # 줄 번호는 가리지 않는다


def test_short_line_after_pem_body_is_not_a_tail_without_more_key_below():
    # 본문 줄 아래 짧은 줄이라도 그 아래에 본문·END 줄이 없으면 키 다음의 평범한 줄이다
    raw = [L("-----BEGIN PRIVATE KEY-----", 12, 60, 176, 15), L(B[0], 12, 79, 457, 20), L(B[1], 12, 99, 456, 20),
           L("-----END PRIVATE KEY-----", 12, 119, 170, 15), L("README", 12, 160, 54, 18), L("thanks", 12, 190, 50, 18)]
    assert leaked(raw, [B[0], B[1]]) == []
    assert sorted(leaked(raw, ["README", "thanks"])) == ["README", "thanks"]


def test_short_last_line_of_a_value_wrapped_over_several_lines():
    # 좁은 말풍선: 키 줄이 이음표에서 끊기고, 본문 한 줄, 마지막 줄에 서너 글자
    raw = [L("OPENAI_API_KEY=sk-Proj-", 15, 101, 134, 17), L("4bIQHdUiOmixkwP9qqSixx2pwijPZZBDiEYwhLo9AhP", 16, 118, 266, 14),
           L("ycmd", 13, 134, 36, 19), L("넵 확인했습니다", 180, 170, 100, 16)]
    assert leaked(raw, ["4bIQHdUiOmixkwP9qqSixx2pwijPZZBDiEYwhLo9AhP", "ycmd"]) == []


def test_short_line_below_a_complete_connection_string_is_left_alone():
    # 포트·경로까지 끝난 접속 문자열 아래의 짧은 줄은 잇지 않는다 — 화면 끝에서 잘린 경로의 꼬리(`…/ticke` ↵ `ts`)일 수도 있지만
    # 표의 다음 행 첫 칸일 수도 있다. 잇는 규칙은 레드팀 실사용 R1에서 오탐 박스 3개를 냈다(v3.11 → v3.11.1에서 뺌)
    url = "mongodb://indexer:Harbor_4821*@store-1:27017/ticke"
    raw = [L("$ cat .env.production", 22, 28, 150, 16), L("4 " + url, 21, 46, 376, 16), L("ts", 22, 67, 19, 14), L("5 LOG_LEVEL=info", 21, 86, 115, 16)]
    assert leaked(raw, [url, "ts"]) == ["ts"]


def test_wrapped_credential_url_of_a_non_db_scheme():
    raw = [L("git clone", 23, 438, 136, 50), L("https://deploy:UTOVuUBMfopVi7Wcy0ahHDa1 @git", 25, 486, 706, 45),
           L(".acme.io/infra/api.git", 27, 533, 288, 40)]
    assert leaked(raw, ["https://deploy:UTOVuUBMfopVi7Wcy0ahHDa1 @git", ".acme.io/infra/api.git"]) == []
    assert masked("see https://example.com:8080 @alice for details") == []           # 포트 뒤의 멘션
