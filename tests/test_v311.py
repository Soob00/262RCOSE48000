"""rules-v3.11: 룰북 기준 잡음 벤치마크(scripts/make_bench_rulebook.py)가 찾은 빈틈 — 룰북 사례를 실제로 렌더해 OCR에 통과시켰을 때
룰북 문장대로 되지 않던 것들. 사례는 벤치마크의 OCR 출력에서 본 구조이고 값은 전부 지어낸 것이다.
"""
import pytest

from pixelclean.blocks.merge import join_fragments, merge_lines
from pixelclean.detect.pipeline import detect
from pixelclean.detect.rules.structural import match_keyword, secret_key_name
from pixelclean.schema import AUX_TYPES, TextLine

HEX40 = "c82334673df5120ac90548c3760f5ee4b242281f"
HEX48 = "9b04e7c1a35f82d60e4b7a19c3f5028d6e1b47a0c92f35d8"
JWT = ["eyJhbGciOiAiSFMyNTYiLCAidHlwljoglkpXVCJ9.eyJzd", "WliOiAiMzM5NDcyNDkoNSIsICJuYW1lJjoglmJyYW5k",
       "b25wcmFOdCIsICJpYXQiOiAxNzAwMDAwMDAwfQE", "hGFDBA6IMwIC905CO_mgvK_OF4MVKoAcTYGmQ41", "ehM"]   # OCR이 둘째 점을 `E`로 읽은 JWT


def masked(text: str) -> list[tuple[str, str]]:
    return [(text[sp.start:sp.end], sp.type) for sp in detect([text], mode="full", scope="mvp") if sp.type not in AUX_TYPES]


def L(text: str, x: float, y: float, w: float, h: float) -> TextLine:
    return TextLine(text=text, box=(x, y, w, h), confidence=0.95)


def leaked(raw: list[TextLine], pieces: list[str]) -> list[str]:
    blocks = merge_lines(raw)
    spans = [s for s in detect(blocks, mode="full", scope="mvp") if s.type not in AUX_TYPES]
    out = []
    for p in pieces:
        best = 0.0
        for bi, b in enumerate(blocks):
            for ln, off in zip(b.lines, b.line_offsets()):
                if p == ln.text.strip() or (len(p) > 4 and p in ln.text):   # 짧은 조각은 줄 전체일 때만(`ts`는 `tickets` 안에도 있다)
                    a = off + ln.text.find(p)
                    best = max(best, sum(any(s.block == bi and s.start <= i < s.end for s in spans) for i in range(a, a + len(p))) / len(p))
        if best < 0.8:
            out.append(p)
    return out


# ---- 채팅의 보낸 시각: 말풍선 글자와 한 줄로 잇지 않는다 ----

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


# ---- 시크릿 키 이름 뒤의 해시처럼 생긴 값 (룰북 2절 단서) ----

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


# ---- Bearer 자리: OCR이 JWT의 점을 틀려 형식 규칙이 빠질 때 ----

def test_bearer_value_with_broken_jwt_dots_is_masked_on_every_line():
    widths = [378, 386, 380, 383, 39]   # 말풍선 폭에서 접힌 줄들 — 글자 수와 상관없이 폭이 거의 같다
    raw = [L("Authorization: Bearer", 18, 168, 180, 22)] + [L(t, 18, 192 + 24 * i, widths[i], 22) for i, t in enumerate(JWT)]
    assert leaked(raw, JWT) == []


# ---- 줄바꿈 꼬리 ----

def test_short_last_line_of_a_value_wrapped_over_several_lines():
    # 좁은 말풍선: 키 줄이 이음표에서 끊기고, 본문 한 줄, 마지막 줄에 서너 글자
    raw = [L("OPENAI_API_KEY=sk-Proj-", 15, 101, 134, 17), L("4bIQHdUiOmixkwP9qqSixx2pwijPZZBDiEYwhLo9AhP", 16, 118, 266, 14),
           L("ycmd", 13, 134, 36, 19), L("넵 확인했습니다", 180, 170, 100, 16)]
    assert leaked(raw, ["4bIQHdUiOmixkwP9qqSixx2pwijPZZBDiEYwhLo9AhP", "ycmd"]) == []


def test_hard_wrapped_tail_of_a_complete_connection_string():
    url = "mongodb://indexer:Harbor_4821*@store-1:27017/ticke"
    raw = [L("$ cat .env.production", 22, 28, 150, 16), L("4 " + url, 21, 46, 376, 16), L("ts", 22, 67, 19, 14), L("5 LOG_LEVEL=info", 21, 86, 115, 16)]
    assert leaked(raw, [url, "ts"]) == []
    # 꽉 차지 않은 줄 아래의 짧은 줄은 새 줄이다
    raw = [L("mongodb://indexer:Harbor_4821*@store-1:27017/tickets", 22, 46, 380, 16), L("ts", 22, 67, 19, 14),
           L("이 줄은 화면 오른쪽 끝까지 이어지는 긴 설명 문장입니다 정말로 길게 씁니다 아주 길게", 22, 90, 700, 16)]
    assert leaked(raw, ["ts"]) == ["ts"]


def test_single_letter_left_by_a_hard_wrap():
    raw = [L("$ cat .env.production", 24, 80, 150, 14), L("6 JWT_SECRET=cGPrkv56dlpwsRIoRdC5TszGw1JH8rdAoQiABe4", 24, 105, 374, 14),
           L("X", 22, 128, 12, 12), L("7 REGION=ap-northeast-2", 24, 150, 170, 14)]
    assert leaked(raw, ["cGPrkv56dlpwsRIoRdC5TszGw1JH8rdAoQiABe4", "X"]) == []
    raw[2] = L("y", 22, 128, 12, 12)   # 프롬프트 답
    assert leaked(raw, ["y"]) == ["y"]


def test_wrapped_credential_url_of_a_non_db_scheme():
    raw = [L("git clone", 23, 438, 136, 50), L("https://deploy:UTOVuUBMfopVi7Wcy0ahHDa1 @git", 25, 486, 706, 45),
           L(".acme.io/infra/api.git", 27, 533, 288, 40)]
    assert leaked(raw, ["https://deploy:UTOVuUBMfopVi7Wcy0ahHDa1 @git", ".acme.io/infra/api.git"]) == []
    assert masked("see https://example.com:8080 @alice for details") == []           # 포트 뒤의 멘션


# ---- 후보 생성의 OCR 관용 ----

@pytest.mark.parametrize("text,value", [
    ("jdbc:mysql://db.internal/app?user=root&password=Maple#2997*", "Maple#2997*"),        # 비밀번호 파라미터는 `#`에서 끊지 않는다
    ("CREATE USER{'app'@'%' IDENTIFIED EBY 'Copper_7648*x';", "Copper_7648*x"),            # OCR이 글자를 끼움
    ('mailer password: str "Winter#7135!ru"', "Winter#7135!ru"),                            # `=`와 `_`를 빠뜨림
    ("6 DB_PASSHoRD=Harbor_1970!", "Harbor_1970!"),                                         # 대문자 키의 글자 오독
])
def test_candidates_survive_ocr_noise(text, value):
    assert [m[0] for m in masked(text)] == [value]


def test_fuzzy_last_part_only_for_upper_case_keys():
    assert match_keyword("DB_PASSHoRD") == "password" and match_keyword("MYSQL_R00T_PASSNORD") == "password"
    assert match_keyword("user_passed") is None and match_keyword("num_tokenz") is None
    assert masked("https://api.acme.io/v1/items?token=abc123def456ghi789#section") == [("abc123def456ghi789", "token")]   # 토큰은 여전히 `#`에서 끊는다


# ---- 호스트명 (룰북 5절) ----

def test_hostname_in_a_chat_line_is_not_a_password():
    raw = [L("넵 확인했습니다", 20, 20, 110, 18), L("배포 대상:prod-db-01.internal", 20, 60, 230, 18), L("배포 전에 한 번 더 확인 부탁드립니다.", 20, 100, 300, 18)]
    blocks = merge_lines(raw)
    assert [s for s in detect(blocks, mode="full", scope="mvp") if s.type not in AUX_TYPES] == []
