"""줄바꿈 꼬리 판정 — 파이프라인(좌표로 잇기)과 gitleaks(줄 넘김 재검사)가 같이 쓴다."""
from __future__ import annotations

import re


def wrap_piece_ok(line: str, start: int, end: int, relaxed: bool = False) -> bool:
    """다음 줄 앞 조각이 앞줄 값의 줄바꿈 꼬리일 수 있나. 다음 줄의 *키*(`aws_secret_access_key =`, `always-auth=true`),
    프롬프트(`root@web-01:/srv/app#`, `psql:`), 줄 번호(`1767 mysql …`), 평범한 단어는 꼬리가 아니다 — 실화면 dev 오탐 6건이
    전부 .env·셸 화면에서 다음 줄 첫 토큰을 가린 것이었다(2026-10-27).

    relaxed=True: 다른 증거(고아 조각·한글이 뒤따르는 말풍선 줄·화면 끝 하드랩, pipeline이 판단)가 있어 길이 4 미만·한 가지
    대소문자 단어 조건만 푼다. 키·프롬프트·경로·옵션·코드·URL·채움말 조건은 그대로 (2026-10-28)."""
    g = line[start:end]
    after = line[end:end + 3]
    if len(g) < (1 if relaxed else 4) or not any(c.isalnum() for c in g) or "=" in g.rstrip("=") or g.endswith(":"):
        return False
    if re.fullmatch(r"(?i)n/?a|none|null|true|false|yes|no|unset|empty|default", g):   # 표 다음 행의 채움말
        return False
    if re.match(r"\s*[=:]", after) or re.match(r"\s+\S", after) and re.fullmatch(r"\d{1,5}", g):
        return False
    # 한 가지 대소문자로 된 식별자·단어(`aws_secret_access_key`, `region`, `Webhook`). 대소문자가 섞인 무작위 꼬리는 통과
    if not relaxed and re.fullmatch(r"[a-z]+(?:[_\-.][a-z]+)*|[A-Z]+(?:[_\-.][A-Z]+)*|[A-Z][a-z]+", g):
        return False
    if re.fullmatch(r"[\w.-]+[@a][\w.-]+:(?:~|/(?!/))\S*", g):   # 셸 프롬프트 (OCR이 @를 a로 읽는다)
        return False
    if g.startswith("~") or re.match(r"/[\w.-]+/[\w.-]+/", g):   # 경로 (`~/work/payments`, `/usr/local/bin`)
        return False
    if g[0] in "-+" and not any(c.isdigit() for c in g):   # `-END …` PEM 꼬리줄, `--verbose` 옵션, diff 줄 `+STRIPE` (v3.4)
        return False
    if re.search(r"[()]", g) or re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)+", g):   # 코드 식·snake_case 식별자(`ks_2samp`)
        return False
    if g[0] in "[{<#$%>" or re.match(r"[a-z][a-z0-9+.-]*://", g):   # 셸 프롬프트 `[deploy@build-02 infra]$`, 새 URL (v3.2)
        return False
    return True


NL = "\n"


def wrap_trim(text: str, s: int, e: int) -> int:
    """줄을 넘긴 매치에서 다음 줄 조각이 값의 꼬리처럼 생긴 데까지만 남긴 끝 위치. 토큰 뒤 다음 줄의 단어·줄 번호
    (`xoxb-…` ↵ `17`, `sk_live_…` ↵ `GITHUB`, JWT ↵ `done`)를 삼키던 문제(실화면 dev 변형 평가, 2026-10-27).
    gitleaks 줄 넘김 재검사와 OCR 관용 공급자 규칙이 같이 쓴다."""
    pos = text.find(NL, s, e)
    while pos != -1:
        ls = pos + 1
        le = text.find(NL, ls)
        le = len(text) if le == -1 else le
        if not wrap_piece_ok(text[ls:le], 0, min(e, le) - ls):
            return pos
        pos = text.find(NL, ls, e)
    return e
