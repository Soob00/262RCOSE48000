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
EMAIL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+\-]*@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
ACCOUNT = re.compile(rf"{_NOT_DIGIT_BEFORE}{D}{{2,6}}(?:{SEP}{D}{{2,8}}){{1,3}}{_NOT_DIGIT_AFTER}")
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
        # 2020-10 이후 발급분은 뒷자리가 난수라 체크섬 실패가 정상 — 탈락시키지 않고 신뢰도만 낮춘다
        add(m, "rrn", 0.97 if rrn_checksum_ok(d) else 0.8, "kr-rrn")

    for m in CARD.finditer(text):
        d = digits(m.group())
        if not 13 <= len(d) <= 19 or _real_digit_ratio(m.group()) < 0.7:
            continue
        grouped = bool(re.search(SEP, m.group()))
        if luhn_ok(d):
            add(m, "card", 0.95, "kr-card")
        elif grouped and len(d) in (15, 16):  # OCR 한 글자 오류로 Luhn이 깨진 경우를 살린다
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
            add(m, "phone", 0.9 if mobile else 0.7, "kr-phone")

    for m in EMAIL.finditer(text):
        add(m, "email", 0.95, "email")

    for m in ACCOUNT.finditer(text):
        d = digits(m.group())
        context = text[max(0, m.start() - 30):m.end() + 12]
        if 10 <= len(d) <= 16 and _ACCOUNT_CONTEXT.search(context):
            add(m, "account", 0.8, "kr-account")

    return spans
