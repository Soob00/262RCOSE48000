"""시크릿이 없는 코드·문서·데이터 텍스트에서 가리면 안 되는 것들 (2026-10-27, site-packages·/etc 5만 조각 오탐 분석에서 나온 형식).

과학 계산 데이터·코드 식별자·문서 예시는 개발 화면에 늘 보인다. 여기서 박스가 생기면 사용자는 검수 UI에서 매번 지워야 한다.
"""
import pytest

from pixelclean.detect.pipeline import detect
from pixelclean.schema import AUX_TYPES


def masked(text: str) -> list[str]:
    return [text[sp.start:sp.end] for sp in detect([text], mode="full", scope="all") if sp.type not in AUX_TYPES]


@pytest.mark.parametrize("text", [
    "    out = TensorProto.FLOAT16 if fp16 else TensorProto.INT32",
    "def test_map_coordinates03(self):",
    "from pydantic import PydanticDeprecatedSince20",
    "centers = km32.cluster_centers_",
    "    conn = psycopg2.connect(dsn)",
    "    token_type = token[:-1]",
    "    return n.lower()",
    "class OAuthFlowClientCredentials(BaseModel):",
    "seed = 4571775098104213308",
    "    ids = [2534,1546,2393,2760]",
    "    expected = 4409.722701715714",
    "    x = 0003173940",
    "    rows = 2403028434684",
    "The password is invalid.",
    "    p = -proba[:, 1]",
    "  https://user:pass@host:port/path  (example)",
    "    'video/x-matroska',",
    "    :print-x",
])
def test_code_and_data_are_not_masked(text):
    assert masked(text) == [], masked(text)


@pytest.mark.parametrize("text,value", [
    ("결제 카드 4111-1111-1111-1111 로 해 주세요", "4111-1111-1111-1111"),   # 진짜 카드 형식은 계속 가린다
    ("연락처 010-2345-6789", "010-2345-6789"),
    ("주민번호 900101-1234567", "900101-1234567"),
    ("문의 02-123-4567", "02-123-4567"),
])
def test_pii_formats_still_masked(text, value):
    got = masked(text)
    assert any(value in g or g in value and len(g) >= len(value) - 2 for g in got), got


def test_integrity_hash_split_across_lines_is_not_a_key():
    text = "Package Integrity\nsha512-\nnGICFs6RdZSzkz5KSQ53IRxV7KnueeehbyW7zFpS/VZy==\ngithub.com/google/uuid v1.6.0 hl:RR6lwWgR1UQStXEa7XGTEmAGkFAD1irkhvo8NjaLlnv="
    assert masked(text) == []


def test_password_stdin_flag_is_not_a_password():
    assert masked("echo $REGISTRY_PASS | docker login registry.internal -u deploy -password-stdin") == []


@pytest.mark.parametrize("text,value", [
    ('curl -fsS -u "admin:Yw*yF4ld9AN" https://jenkins.internal/job/api/build', "Yw*yF4ld9AN"),
    ('curl -fss −ü "admin:Yw*yF4ld9AN" https://jenkins.internal/job/api/build', "Yw*yF4ld9AN"),
    ('connectionString: "mysql://elewis:winter _1550a10.0.3.17:5432/app"', "winter _1550a10.0.3.17"),
])
def test_ocr_mangled_credentials(text, value):
    got = masked(text)
    assert any(value in g for g in got), got


def test_ssh_key_fingerprint_is_masked_by_policy():
    # 정책(2026-10-27): SSH 키 지문은 가린다 — docker digest·npm integrity와 달리 대문자 `SHA256:` + base64 43자
    fp = "SHA256:uNmbRhmkuZxw1Xobz0d0KjA6TFhwwbBhFlUF6ZRXQGa"
    assert masked(f"The key fingerprint is: {fp}")



@pytest.mark.parametrize("text", [
    "    def enterRule(self, localctx:ParserRuleContext, token:Token):",
    "    password: {name: str}",
    "    release_date = 06.01.2023.",
    "        return self.at(pwd=pwd)\nif x:",
    "    token = <value>.",
])
def test_code_syntax_is_not_a_value(text):
    assert masked(text) == [], masked(text)
