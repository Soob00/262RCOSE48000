"""한국 식별자 정규식. 숫자 자리는 OCR 혼동(0/O, 1/l/I)을 허용하고, 체크섬은 신뢰도에만 반영한다."""
from __future__ import annotations

import re

from pixelclean.schema import Span

# OCR이 숫자를 모양이 비슷한 글자로 읽는 경우까지 숫자로 취급한다. 오탐은 자리수 구조와 "진짜 숫자 비율 ≥ 0.7" 조건으로 막는다.
D = r"[0-9OoQDIl|SBZbgq]"
SEP = r"[-\s.,_~–—]"
_CONFUSION = str.maketrans({"O": "0", "o": "0", "Q": "0", "D": "0", "I": "1", "l": "1", "|": "1",
                            "S": "5", "B": "8", "Z": "2", "b": "6", "g": "9", "q": "9"})
_NOT_DIGIT_BEFORE = r"(?<![0-9A-Za-z])"
_NOT_DIGIT_AFTER = r"(?![0-9A-Za-z])"

RRN = re.compile(rf"{_NOT_DIGIT_BEFORE}({D}{{6}}){SEP}?([1-8Il|]{D}{{6}}){_NOT_DIGIT_AFTER}")
CARD = re.compile(rf"{_NOT_DIGIT_BEFORE}{D}{{4}}(?:{SEP}?{D}{{4}}){{2}}{SEP}?{D}{{1,7}}{_NOT_DIGIT_AFTER}")
BIZ = re.compile(rf"{_NOT_DIGIT_BEFORE}{D}{{3}}{SEP}{D}{{2}}{SEP}{D}{{5}}{_NOT_DIGIT_AFTER}")
PHONE = re.compile(
    rf"{_NOT_DIGIT_BEFORE}(?:\+?82{SEP}?\(?[0Oo]?\)?{SEP}?1[0Oo16789]|[0Oo]1[0Oo16789]|[0Oo]{D}{{1,2}})"
    rf"{SEP}?\)?{SEP}?{D}{{3,4}}{SEP}?{D}{{4}}{_NOT_DIGIT_AFTER}")
# 최상위 도메인은 글자 — `zod@4.4.4`·`axios@1.18.2` 같은 패키지@버전(npm 목록 화면)을 이메일로 잡지 않는다 (2026-10-28)
EMAIL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+\-]*@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z][A-Za-z\-]+(?![A-Za-z0-9])")
ACCOUNT = re.compile(rf"{_NOT_DIGIT_BEFORE}{D}{{2,6}}(?:{SEP}{D}{{2,8}}){{1,3}}{_NOT_DIGIT_AFTER}")
_RRN_CONTEXT = re.compile(r"주민|등록번호|생년월일|rrn|resident", re.I)
_CARD_CONTEXT = re.compile(r"카드|card|visa|master|amex|jcb|결제|신용|체크|cvc|cvv|유효기간|exp", re.I)
_PHONE_CONTEXT = re.compile(r"전화|연락처|휴대|핸드폰|폰|문의|tel|phone|mobile|fax|팩스|☎|📞", re.I)
# 지역번호: 02, 031~064(시도), 070(인터넷), 080(수신자), 050x(안심번호). `0 + 아무 숫자 1~2개`를 받으면 코드 속 `0003173940`이 걸렸다
_AREA = re.compile(r"(?:82)?0(?:2|3[1-3]|4[1-4]|5[1-5]|6[1-4]|70|80|50\d)")
_ACCOUNT_CONTEXT = re.compile(
    r"계좌|입금|송금|이체|예금주|은행|뱅크|농협|신협|새마을|우체국|account|bank|iban", re.I)


def digits(s: str) -> str:
    return re.sub(r"\D", "", s.translate(_CONFUSION))


def _real_digit_ratio(s: str) -> float:
    body = re.sub(SEP, "", s)
    return sum(c.isdigit() for c in body) / max(1, len(body))


def rrn_date_ok(d: str) -> bool:
    mm, dd = int(d[2:4]), int(d[4:6])
    return 1 <= mm <= 12 and 1 <= dd <= 31


def rrn_checksum_ok(d: str) -> bool:
    weights = (2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5)
    return (11 - sum(int(c) * w for c, w in zip(d, weights)) % 11) % 10 == int(d[12])


# Stripe·Adyen·Toss 등 문서에 공개된 테스트 카드 번호 (실제 결제 불가)
_TEST_CARDS = frozenset({"4111111111111111", "4242424242424242", "4000056655665556", "5555555555554444",
                         "5200828282828210", "378282246310005", "371449635398431", "6011111111111117",
                         "3566002020360505", "4012888888881881", "5105105105105100", "4000000000000002"})
_TEST_CONTEXT = re.compile(r"테스트|샘플|예시|더미|(?<![A-Za-z])(?:test|sample|example|dummy|sandbox)(?![A-Za-z])", re.I)


def luhn_ok(d: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(d)):
        n = int(c)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def biz_checksum_ok(d: str) -> bool:
    weights = (1, 3, 7, 1, 3, 7, 1, 3, 5)
    total = sum(int(c) * w for c, w in zip(d, weights)) + int(d[8]) * 5 // 10
    return (10 - total % 10) % 10 == int(d[9])


def find_korean_identifiers(text: str, block: int = 0) -> list[Span]:
    spans: list[Span] = []

    def add(m: re.Match, typ: str, conf: float, rule_id: str) -> None:
        spans.append(Span(block=block, start=m.start(), end=m.end(), type=typ,
                          confidence=conf, source="rule", rule_id=rule_id))

    for m in RRN.finditer(text):
        d = digits(m.group())
        if len(d) != 13 or _real_digit_ratio(m.group()) < 0.7 or not rrn_date_ok(d):
            continue
        # 구분자 없는 13자리는 문맥이 있을 때만 (코드·데이터의 13자리 정수가 걸렸다, 2026-10-27)
        if not re.search(SEP, m.group()) and not _RRN_CONTEXT.search(text[max(0, m.start() - 30):m.start()]):
            continue
        # 2020-10 이후 발급분은 뒷자리가 난수라 체크섬 실패가 정상 — 탈락시키지 않고 신뢰도만 낮춘다
        add(m, "rrn", 0.97 if rrn_checksum_ok(d) else 0.8, "kr-rrn")

    for m in CARD.finditer(text):
        d = digits(m.group())
        if not 13 <= len(d) <= 19 or _real_digit_ratio(m.group()) < 0.7:
            continue
        # 2026-10-27 정밀도: 코드·데이터의 쉼표 숫자 목록(`2534,1546,2393,2760`)과 0으로 시작하는 ID가 카드로 가려졌다
        # (시크릿 없는 실제 텍스트 5만 조각에서 카드 3,370 스팬). 카드 번호는 쉼표로 묶지 않고, 발급사 번호(IIN)는 3~6·9로 시작한다.
        seps = set(re.findall(SEP, m.group()))
        if "," in seps or len(seps) > 1 or d[0] not in "34569":
            continue
        groups = [len(g) for g in re.split(SEP, m.group()) if g]
        if seps and groups not in ([4, 4, 4, 4], [4, 6, 5], [4, 4, 4, 3], [4, 4, 4, 2], [4, 4, 4, 1]):
            continue   # 소수점 숫자(`4409.722701715714`)·임의 묶음은 카드 번호가 아니다
        if d in _TEST_CARDS and _TEST_CONTEXT.search(text[max(0, m.start() - 40):m.end() + 20]):
            continue   # v3.8: 결제사 공개 테스트 카드를 테스트라고 밝힌 문장(pii_dev 함정 값). 단서가 없으면 그대로 가린다
            # (test_precision: `결제 카드 4111-1111-1111-1111 로 해 주세요`는 가림)
        grouped = bool(seps)
        context = bool(_CARD_CONTEXT.search(text[max(0, m.start() - 40):m.end() + 20]))
        if luhn_ok(d) and (grouped or context):
            add(m, "card", 0.95, "kr-card")
        elif grouped and len(d) in (15, 16) and context:  # OCR 한 글자 오류로 Luhn이 깨진 경우를 살린다 (카드 문맥이 있을 때만)
            add(m, "card", 0.55, "kr-card-noluhn")

    for m in BIZ.finditer(text):
        d = digits(m.group())
        if len(d) == 10 and _real_digit_ratio(m.group()) >= 0.7:
            # 택소노미에 사업자번호 클래스가 없어 조직 식별자인 employee_id로 둔다 (확정 필요)
            add(m, "employee_id", 0.9 if biz_checksum_ok(d) else 0.5, "kr-biz")

    for m in PHONE.finditer(text):
        d = digits(m.group())
        if 9 <= len(d) <= 13 and _real_digit_ratio(m.group()) >= 0.7:
            mobile = re.match(r"(?:82)?0?1[016789]", d) is not None
            grouped = bool(re.search(SEP, m.group().strip()))
            context = bool(_PHONE_CONTEXT.search(text[max(0, m.start() - 30):m.start()]))
            # 휴대폰(01x)은 구분자 없이도, 유선은 실제 지역번호 + (구분자 또는 전화 문맥)일 때만 (2026-10-27 정밀도)
            if mobile and len(d) in (10, 11, 12, 13):
                add(m, "phone", 0.9, "kr-phone")
            elif _AREA.match(d) and (grouped or context):
                add(m, "phone", 0.7, "kr-phone")

    for m in EMAIL.finditer(text):
        add(m, "email", 0.95, "email")

    for m in ACCOUNT.finditer(text):
        d = digits(m.group())
        context = text[max(0, m.start() - 30):m.end() + 12]
        if 10 <= len(d) <= 16 and _ACCOUNT_CONTEXT.search(context):
            add(m, "account", 0.8, "kr-account")

    return spans
