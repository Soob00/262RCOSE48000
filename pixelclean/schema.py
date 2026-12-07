"""모델 → 백엔드 → 프론트 계약. 좌표는 전부 분석한 그림의 픽셀 기준이다 — 서버는 브라우저처럼 EXIF 방향을 적용한 그림(계약 2절 좌표계)."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Annotated, Literal, Optional

import yaml
from pydantic import AfterValidator, BaseModel, Field

# 블록 안에서 라인 경계를 나타내는 문자. 룰은 "\n" 그대로 보고, Stage 1 토크나이저는 이를 [NL] 토큰으로 바꾼다.
NL = "\n"
NL_TOKEN = "[NL]"

# 1.3: review(확인 알림 영역) 추가 — 2026-12-01
# 1.4: id·span_id를 서버가 채움, GET /meta, /api 경로, EXIF 방향·투명 배경 처리, 403(이 컴퓨터 밖 요청) — 2026-12-03
SCHEMA_VERSION = "1.4"
TAXONOMY_PATH = Path(__file__).with_name("taxonomy.yaml")
_TAXONOMY_BYTES = TAXONOMY_PATH.read_bytes()
TAXONOMY_SHA256 = hashlib.sha256(_TAXONOMY_BYTES).hexdigest()
_TAXONOMY = yaml.safe_load(_TAXONOMY_BYTES)
TAXONOMY_VERSION: int = _TAXONOMY["version"]
CLASSES: list[dict] = _TAXONOMY["classes"]  # 택소노미의 유일한 출처는 taxonomy.yaml — 여기서는 파생만 한다

ALL_TYPES = tuple(c["id"] for c in CLASSES)
SECRET_TYPES = tuple(c["id"] for c in CLASSES if c["group"] == "secret")
PII_TYPES = tuple(c["id"] for c in CLASSES if c["group"] == "pii")
AUX_TYPES = tuple(c["id"] for c in CLASSES if c["group"] == "aux")  # 학습은 하되 마스킹하지 않는다
PRIMARY_TYPES = tuple(c["id"] for c in CLASSES if c["tier"] == "primary")  # 주 KPI 대상
MASKED_BY_DEFAULT = {c["id"]: bool(c["masked_by_default"]) for c in CLASSES}


def _check_type(value: str) -> str:
    if value not in ALL_TYPES:
        raise ValueError(f"taxonomy.yaml에 없는 타입: {value!r}")
    return value


SpanType = Annotated[str, AfterValidator(_check_type)]
Source = Literal["rule", "model", "both"]
# rules·rules+entropy = 충실판 룰, rules+struct = 강화판(구조 기반 후보 생성기 포함). full은 전부 + Stage 2.
Mode = Literal["rules", "rules+entropy", "rules+struct", "rules+ai", "full"]
Preset = Literal["strict", "balanced", "relaxed"]
# 룰북 v3.8.1 7절: mvp = 개발 시크릿만(개인정보 규칙 결과를 내지 않는다), all = 개인정보 포함
Scope = Literal["mvp", "all"]
# 박스의 근거(룰북 v3.8.1). needs_review = D3 판별기 확률로만 내려간 비밀번호 자리 값(가리되 확인 필요),
# share_link = D4 문서 공유 링크(회색). 없으면 None
Reason = Literal["needs_review", "share_link"]


def bio_labels() -> list[str]:
    """문자 단위 BIO 라벨 목록. 인덱스가 곧 Stage 1 클래스 id."""
    labels = ["O"]
    for t in ALL_TYPES:
        labels += [f"B-{t}", f"I-{t}"]
    return labels


class TextLine(BaseModel):
    """OCR 한 라인. char_boxes[i]는 text[i]의 (x0, x1). 없으면 역매핑이 비례 보간으로 폴백한다."""

    text: str
    box: tuple[float, float, float, float]  # x, y, w, h
    char_boxes: Optional[list[tuple[float, float]]] = None
    confidence: float = 1.0


class Block(BaseModel):
    """x 시작과 줄 간격이 비슷한 연속 라인 묶음. text는 라인들을 NL로 이은 것."""

    lines: list[TextLine]

    @property
    def text(self) -> str:
        return NL.join(line.text for line in self.lines)

    def line_offsets(self) -> list[int]:
        """각 라인이 block.text 안에서 시작하는 문자 오프셋."""
        offsets, pos = [], 0
        for line in self.lines:
            offsets.append(pos)
            pos += len(line.text) + len(NL)
        return offsets


class Span(BaseModel):
    """block.text 기준 문자 오프셋 [start, end)."""

    block: int = 0
    start: int
    end: int
    type: SpanType
    confidence: float = Field(ge=0.0, le=1.0)
    source: Source = "rule"
    rule_id: Optional[str] = None
    reason: Optional[Reason] = None


class DetectedBox(BaseModel):
    id: str = ""
    span_id: str = ""  # 줄바꿈으로 나뉜 한 스팬의 박스들은 같은 span_id — 프론트는 이 단위로 켜고 끈다
    type: SpanType
    confidence: float = Field(ge=0.0, le=1.0)
    box: tuple[float, float, float, float]  # x, y, w, h
    source: Source
    masked_by_default: bool
    reason: Optional[Reason] = None


class ReviewRegion(BaseModel):
    """가리지는 않았지만 사용자가 직접 확인해야 할 곳 — OCR이 흐리거나 작은 글씨를 자신 없게 읽은 줄(pixelclean/review.py)."""

    box: tuple[float, float, float, float]  # x, y, w, h (분석한 그림의 픽셀 — 계약 2절 좌표계)
    reason: Literal["low_ocr_confidence"] = "low_ocr_confidence"


class LatencyMs(BaseModel):
    ocr: float = 0
    detect: float = 0
    total: float = 0


class DetectResponse(BaseModel):
    schema_version: str = SCHEMA_VERSION
    model_version: str = "rules-only"
    boxes: list[DetectedBox]
    latency_ms: LatencyMs
    image_size: tuple[int, int]  # width, height
    review: list[ReviewRegion] = Field(default_factory=list)  # 비어 있으면 알림 없음 (1.3)


class Limits(BaseModel):
    max_upload_bytes: int
    max_pixels: int


class TaxonomyClass(BaseModel):
    """taxonomy.yaml의 클래스 한 항목 그대로(계약 1절)."""

    id: str
    group: Literal["secret", "pii", "aux"]
    tier: Literal["primary", "secondary", "aux"]
    masked_by_default: bool
    label_ko: str
    color: str


class MetaResponse(BaseModel):
    """GET /meta (1.4). 프론트가 시작할 때 한 번 받는 설정. 전부 단일 출처(taxonomy.yaml·presets.yaml·서버 상한)에서 만든다."""

    schema_version: str = SCHEMA_VERSION
    model_version: str
    scope: Scope
    types: list[str]   # 이 범위(scope)에서 서버가 낼 수 있는 박스 타입, taxonomy 순서. mvp면 개인정보 타입이 빠진다
    formats: list[str]   # 받는 이미지 MIME 타입
    limits: Limits
    presets: list[str]
    default_preset: str
    modes: list[str]
    default_mode: str
    feedback_enabled: bool = False   # POST /feedback은 아직 없다(계약 2절)
    taxonomy: list[TaxonomyClass]
