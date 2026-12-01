"""P4 — 약한 비밀번호(D2: 호스트가 없으면 가린다)를 룰북이 적은 자리 전부에서: 한국어 키워드 뒤, 로그인 명령의 플래그, 계정/값 쌍, 라벨 옆 칸.

docs/PLAN_v3.12.md의 문제 G4. 사례의 값은 전부 지어낸 것이다. 좌표가 있는 사례는 OCR 조각(병합 전) 배치다.
"""
import pytest

from pixelclean.blocks.merge import merge_lines
from pixelclean.detect.pipeline import detect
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


@pytest.mark.parametrize("text,want", [
    ("비번 1234", ["1234"]),
    ("비밀번호는 089613 입니다", ["089613"]),
    ("노션: 팀 계정(비번 3118)", ["3118"]),                       # 짝 없는 닫는 괄호는 값이 아니다
    ("사무실 wifi 비번 ej4n", ["ej4n"]),
    ("비밀번호 2024년에 바꿈", []),                               # 단위가 붙은 수
    ("비밀번호 90일마다 변경", []),
    ("비밀번호 reset 방법 안내", []),                             # 숫자·기호 없는 영어 단어
])
def test_weak_value_right_after_korean_password_keyword(text, want):
    assert masked_text(text) == want


@pytest.mark.parametrize("text,want", [
    ("mysql -u root -padmin -h prod-db.internal", ["admin"]),
    ("mysql -u app -p'0691' orders", ["0691"]),
    ("sshpass -p 'pixel9683' ssh deploy@10.0.3.17 'systemctl restart api'", ["pixel9683"]),
    ("mysqldump --user=backup --password=letmein orders > o.sql", ["letmein"]),
    ("redis-cli -h cache.internal -a admin123 ping", ["admin123"]),
    ("mysql -u root -p mydb", []),                                # 띄어 쓴 -p 뒤 글자뿐인 단어는 DB 이름일 수 있다
    ("psql -h db.internal -p 5432 -U app", []),                   # psql의 -p는 포트
    ("docker login -u ci --password-stdin registry.acme.io", []),
])
def test_weak_value_in_login_command_flags(text, want):
    assert masked_text(text) == want


@pytest.mark.parametrize("text,want", [
    ("관리자페이지admin/8882", ["8882"]),                          # OCR이 공백을 지워 한글에 붙은 계정명
    ("관리자 페이지 admin / changeit", ["changeit"]),
    ("http://localhost/admin/2024/report", []),
    ("입력 / 출력 형식은 input / output 입니다", []),
])
def test_account_slash_password_pairs(text, want):
    assert masked_text(text) == want


def test_weak_value_beside_a_short_password_label_only():
    assert masked_on(screen(("pass", 0, 0), ("089613", 120, 0))) == ["089613"]
    # 머리글 줄(`서비스 아이디 비밀번호`) 아래 첫 칸은 비밀번호가 아니다
    assert masked_on(screen(("서비스 아이디 비밀번호", 0, 0), ("aws-console", 0, 24))) == []
