"""Stage 0 룰 테스트. 시크릿·개인정보는 전부 Fakes가 런타임에 만든 난수다 — 실제 값 리터럴을 두지 않는다."""
import pytest

from pixelclean.data.synth.fakes import Fakes
from pixelclean.detect.rules import find_pem_across_blocks, stage0
from pixelclean.detect.rules.entropy import find_high_entropy, shannon_entropy
from pixelclean.detect.rules.gitleaks import load_ruleset
from pixelclean.detect.rules.korean import biz_checksum_ok, find_korean_identifiers, luhn_ok, rrn_checksum_ok

f = Fakes(seed=42)


def found(text: str, typ: str, value: str, **kw) -> bool:
    s = text.index(value)
    return any(sp.type == typ and sp.start <= s and sp.end >= s + len(value) for sp in stage0(text, **kw))


@pytest.mark.parametrize("noisy_scheme", ["p0stgresql://", "mysq1://", "postgres;//", "m0ngodb+srv://", "redi5://"])
def test_connection_string_survives_ocr_confusions_in_scheme(noisy_scheme):
    conn = f.connection_string()
    noisy = noisy_scheme + conn.split("://", 1)[1]
    text = f"DATABASE_URL={noisy}"
    assert found(text, "connection_string", noisy), noisy_scheme


def test_gitleaks_loads_all_222_rules():
    rs = load_ruleset()
    assert len(rs.rules) + len(rs.skipped) == 222
    # 정규식이 없는 path 전용 규칙 1개만 빠져야 한다 — Go RE2 → Python 변환 실패가 생기면 여기서 드러난다
    assert [reason for _, reason in rs.skipped] == ["path-only rule"]


@pytest.mark.parametrize("make,template,typ", [
    (f.aws_access_key, "export AWS_ACCESS_KEY_ID={}", "api_key"),
    (f.github_pat, "git clone https://{}@github.com/acme/app.git", "token"),
    (f.slack_token, "SLACK_BOT_TOKEN={}", "token"),
    (f.stripe_key, "stripe.api_key = \"{}\"", "api_key"),
    (f.jwt, "Authorization: Bearer {}", "token"),
    (f.connection_string, "DATABASE_URL={}", "connection_string"),
])
def test_provider_formats(make, template, typ):
    value = make()
    assert found(template.format(value), typ, value)


def test_jwt_wrapped_across_lines_is_one_span():
    jwt = f.jwt()
    text = f"token:\n{jwt[:40]}\n{jwt[40:]}\ndone"
    spans = [sp for sp in stage0(text) if sp.type == "token"]
    assert any(sp.start <= text.index(jwt[:40]) and sp.end >= text.index(jwt[40:]) + len(jwt[40:]) for sp in spans)


def test_secret_does_not_bleed_into_next_line_or_hangul():
    """Go RE2의 \\w는 ASCII 전용 — Python 기본 \\w로 컴파일하면 한글까지 먹는다 (이식 회귀 테스트)."""
    pat = f.github_pat()
    text = f"export GITHUB_TOKEN={pat}\n담당자 연락처"
    secret_spans = {(sp.start, sp.end) for sp in stage0(text) if sp.type in ("token", "api_key")}
    assert secret_spans == {(text.index(pat), text.index(pat) + len(pat))}
    key = f.aws_secret_key()
    glued = f"secret_key={key}한글"
    assert all("한" not in glued[sp.start:sp.end] for sp in stage0(glued))


def test_pem_block_tolerates_ocr_dashes():
    lines = f.private_key_lines()
    ocr_like = "\n".join(["-BEGIN RSA PRIVATE KEY-", *lines[1:-1], "—END RSA PRIVATE KEY—"])
    sp = next(sp for sp in stage0(ocr_like) if sp.type == "private_key")
    # 본문만 가린다 — BEGIN·END 머리줄에는 비밀이 없다(2026-10-27, 실화면 정답 박스와 맞춤)
    body = "\n".join(lines[1:-1])
    assert (sp.start, sp.end) == (ocr_like.index(body), ocr_like.index(body) + len(body))


def test_pem_split_into_separate_blocks():
    lines = f.private_key_lines()
    blocks = ["$ cat id_rsa", "-BEGIN PRIVATE KEY-", "\n".join(lines[1:-1]), "server.key", "-END PRIVATE KEY-", "$ ls"]
    # 본문 줄만, 줄마다. 사이에 끼어든 사이드바 파일 이름(`server.key`)과 END 머리줄은 가리지 않는다
    spans = [(sp.block, sp.start, sp.end) for sp in find_pem_across_blocks(blocks)]
    offs = [0]
    for line in lines[1:-2]:
        offs.append(offs[-1] + len(line) + 1)
    assert spans == [(2, o, o + len(line)) for o, line in zip(offs, lines[1:-1])]


def test_rrn_checksum_is_soft():
    valid = next(v for v in (f.rrn() for _ in range(50)) if rrn_checksum_ok(v.replace("-", "")))
    broken = valid[:-1] + str((int(valid[-1]) + 1) % 10)  # 2020-10 이후 발급분처럼 체크섬 불일치
    for value, conf in ((valid, 0.97), (broken, 0.8)):
        sp = next(sp for sp in find_korean_identifiers(f"주민번호 {value}") if sp.type == "rrn")
        assert sp.confidence == conf


def test_rrn_rejects_impossible_date():
    assert not [sp for sp in find_korean_identifiers("코드 991340-1234567") if sp.type == "rrn"]


def test_ocr_confusions_in_digits():
    assert found("연락처 O1O-5555-0l99", "phone", "O1O-5555-0l99")
    # 혼동 문자가 너무 많으면(진짜 숫자 < 70%) 숫자열로 보지 않는다 — 영단어 오탐 방지
    assert not [sp for sp in find_korean_identifiers("코드 OlO-IlOl-OlIl") if sp.type == "phone"]
    rrn = f.rrn().replace("0", "O", 1)
    assert found(f"주민번호 {rrn}", "rrn", rrn)


def test_card_luhn_and_grouped_fallback():
    card = f.card()
    assert luhn_ok(card.replace("-", "").replace(" ", ""))
    assert found(f"카드번호 {card}", "card", card)
    broken = card[:-1] + str((int(card[-1]) + 1) % 10)
    sp = next(sp for sp in find_korean_identifiers(f"카드 {broken}") if sp.type == "card")
    assert sp.confidence < 0.6  # Luhn 실패는 탈락이 아니라 저신뢰 후보


def test_business_number_checksum():
    assert biz_checksum_ok("1234567891") and not biz_checksum_ok("1234567890")


def test_account_needs_context():
    acct = f.account()
    assert found(f"입금 계좌 {f.bank()} {acct}", "account", acct)
    assert not [sp for sp in find_korean_identifiers(f"버전 {acct}") if sp.type == "account"]


def test_email_and_plain_words_not_flagged():
    email = f.email()
    assert found(f"메일 {email} 로 보내주세요", "email", email)
    assert stage0("오늘 회의는 3시에 시작합니다. README.md를 참고하세요.", use_entropy=True) == []


def test_entropy_catches_unknown_key_but_not_paths_or_uuid():
    key = f.aws_secret_key()
    assert shannon_entropy(key) > 4
    assert any(sp.type == "api_key" for sp in find_high_entropy(f"value: {key}"))
    assert not find_high_entropy("GET https://api.internal/v1/users/profile/settings")
    uuid_only = find_high_entropy("trace 3f2b8c1e-9a4d-4e7b-8c21-7d4e5f6a8b90")
    assert [sp.type for sp in uuid_only] == ["hash_or_id"]


def test_formless_password_is_the_known_rule_gap():
    """룰은 무형식 비밀번호를 못 잡는다 — Stage 1이 메워야 할 공백을 회귀 테스트로 고정."""
    pw = "summer2024!"
    assert not found(f"서버 비번 {pw} 이야", "password", pw, use_entropy=True)
