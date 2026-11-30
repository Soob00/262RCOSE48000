"""판별 모듈 진입점: 텍스트 블록 리스트 → 스팬 리스트. OCR·이미지에 의존하지 않는 순수 함수."""
from __future__ import annotations

import os
import re
from typing import Callable, Optional, Sequence, Union

from pixelclean.detect.filter import stage2
from pixelclean.detect.rules import (_CONN_NO_AT, _PEM_END, _pem_body_line, conn_search, find_pem_across_blocks,
                                     find_share_links, stage0)
from pixelclean.detect.rules.structural import (find_chat_answer_candidates, find_chat_lone_candidates,
                                               find_layout_candidates, find_neighbor_context_candidates,
                                               match_keyword)
from pixelclean.detect.rules.wrap import wrap_piece_ok
from pixelclean.schema import AUX_TYPES, PII_TYPES, SECRET_TYPES, Block, Mode, Preset, Scope, Span, TextLine

# Stage 1 추론기 시그니처: (블록 텍스트 리스트, preset) → 블록별 스팬. 가중치가 없으면 None으로 두면 된다.
Stage1Fn = Callable[[list[str], str], list[list[Span]]]

# OCR이 ASCII 기호를 비슷한 유니코드로 읽는다(실화면 dev 실측: `-`→`–` 7회, `x`→`×`, `=`·따옴표→`“ ‘`). 정규식·키워드가
# 전부 ASCII 기준이라 여기서 1글자 → 1글자로 되돌린다. 길이가 같아 스팬 오프셋·문자 박스는 그대로 유효하다.
_OCR_CHARMAP = str.maketrans({"–": "-", "—": "-", "‐": "-", "‑": "-", "−": "-", "¯": "-", "‾": "-", "ー": "-", "“": '"', "”": '"', "„": '"',
                              "‘": "'", "’": "'", "‚": "'", "×": "x", "：": ":", "＝": "=", "｜": "|", "，": ",",
                              "；": ";", "＠": "@", "／": "/",
                              # 개발용 글꼴의 빗금 0을 `Ø`로 읽는다(JWT `MDAwMHØ` — v2 dev browser_025). 입력란 옆 체크 아이콘
                              # `√ ✓ ✔`이 값 바로 뒤에 붙어 줄 끝 판정을 깼다(v2 browser_126) → 공백 (2026-10-28)
                              "Ø": "0", "√": " ", "✓": " ", "✔": " "})


def normalize_ocr_text(text: str) -> str:
    return text.translate(_OCR_CHARMAP)


def _normalize_block(b: Union[Block, str]) -> Union[Block, str]:
    if isinstance(b, str):
        return normalize_ocr_text(b)
    if not any(normalize_ocr_text(ln.text) != ln.text for ln in b.lines):
        return b
    return Block(lines=[TextLine(text=normalize_ocr_text(ln.text), box=ln.box, char_boxes=ln.char_boxes,
                                 confidence=ln.confidence) for ln in b.lines])


def _precise_rule(s: Span) -> bool:
    return s.source == "rule" and s.rule_id not in (None, "entropy", "generic-api-key")


def _format_rule(s: Span) -> bool:
    """값의 형식 자체가 증거인 규칙(gitleaks 공급자·OCR 관용 공급자·접속 문자열·PEM) — 자리(struct·layout)·엔트로피·줄바꿈 잇기와 구분."""
    rid = s.rule_id or ""
    return _precise_rule(s) and not rid.startswith(("struct-", "layout-", "ctx-", "wrap-", "conn-wrap"))


def merge_spans(spans: list[Span]) -> list[Span]:
    """겹치는 후보를 합집합으로 합친다. 룰과 모델이 같이 잡았으면 source=both."""
    merged: list[Span] = []
    leftovers: list[Span] = []  # 정확한 룰 스팬이 이겼을 때 잘려 나간 다른 스팬의 조각 — 한 번 더 병합한다
    for sp in sorted(spans, key=lambda s: (s.start, -s.end)):
        last = merged[-1] if merged else None
        if last is None or sp.start >= last.end:
            merged.append(sp)
            continue
        # 마스킹 대상 클래스가 보조 클래스를 이기고, 시크릿이 개인정보를 이기고(접속 문자열 안의 `pw@host`를 이메일 규칙이
        # 가져가 접속 문자열이 셋으로 쪼개졌다 — 실화면 dev terminal_019), 형식이 고정된 룰(공급자·PEM·접속 문자열)이 모델을
        # 이기고, 같은 급이면 신뢰도 높은 쪽의 타입을 따른다
        key = lambda s: (s.type not in AUX_TYPES, s.type in SECRET_TYPES, _precise_rule(s), s.confidence)
        best = max(last, sp, key=key)
        source = last.source if last.source == sp.source else "both"
        if _precise_rule(best):
            # 룰 경계가 정확하다. 모델 스팬과 합집합을 내면 옆 단어까지 번져 Stage 2가 딴 문자열을 판별하게 된다
            # (홀드아웃에서 접속 문자열 0.90 → 0.25로 떨어진 원인)
            other = sp if best is last else last
            merged[-1] = best.model_copy(update={"source": source})
            # 단, 다른 스팬이 룰 경계 밖까지 뻗어 있으면 그 나머지는 버리지 않고 따로 남긴다 — 한 줄에 시크릿이 둘인데
            # 모델이 둘을 한 스팬으로 덮었을 때 룰이 하나만 잡으면 다른 하나가 사라졌다(Stage 1을 켜면 recall이 떨어진 원인)
            for a, b in ((other.start, best.start), (best.end, other.end)):
                if b - a >= 4:
                    leftovers.append(other.model_copy(update={"start": a, "end": b}))
        else:
            merged[-1] = best.model_copy(update={
                "start": last.start, "end": max(last.end, sp.end), "source": source,
                "confidence": max(last.confidence, sp.confidence)})
    if leftovers:
        # 조각은 룰 스팬과 더 이상 겹치지 않는 부분만 남기고 다시 병합한다 (재귀는 조각이 룰 안으로 들어오면 끝난다)
        pieces = [p for p in leftovers if not any(min(p.end, m.end) > max(p.start, m.start) for m in merged)]
        if pieces:
            return sorted(merged + merge_spans(pieces), key=lambda s: s.start)
    return merged


def default_scope() -> Scope:
    """룰북 v3.8.1 7절: MVP 동결판은 개발 시크릿만 낸다. 개인정보까지 보려면 PIXELCLEAN_SCOPE=all."""
    return "all" if os.environ.get("PIXELCLEAN_SCOPE", "mvp").lower() == "all" else "mvp"


# JDBC 쿼리·ADO.NET 연결 문자열의 키=값 비밀번호 — 범위는 값만, 타입은 접속 문자열 (룰북 v3.8.1 D1, MODEL_CARD 2026-10-25 결정)
_KV_CONN = re.compile(r"(?i)jdbc:[a-z0-9]+:|(?:^|;)\s*(?:server|data source|host|address)\s*=[^;]*;")


def _apply_policy(texts: list[str], spans: list[Span], scope: Scope, share_links: bool) -> list[Span]:
    """판별이 끝난 스팬에 룰북 출력 정책을 적용한다: 범위(개인정보), JDBC·ADO.NET 타입, D4 공유 링크."""
    links = {i: find_share_links(t) for i, t in enumerate(texts)} if share_links else {}
    out = []
    for sp in spans:
        if scope == "mvp" and sp.type in PII_TYPES:
            continue
        # 공유 링크 안의 후보(문서 ID를 엔트로피가 잡은 것 등)는 링크 박스 하나로 바꾼다. 링크 속 토큰·서명 파라미터 값은 그대로 가린다:
        # 파라미터 자리(struct-url)뿐 아니라 형식이 증거인 규칙(공급자 토큰·JWT)도 — 병합에서 신뢰도 높은 공급자 규칙이
        # struct-url을 이기므로 rule_id만 보면 `?token=ghp_…`가 버려졌다 (v3.8.2)
        if any(a <= sp.start and sp.end <= b for a, b in links.get(sp.block, ())) and \
                not (sp.type in SECRET_TYPES and (sp.rule_id == "struct-url" or _format_rule(sp))):
            continue
        if sp.type == "password" and (sp.rule_id or "").startswith("struct-"):
            text = texts[sp.block]
            if _KV_CONN.search(text[text.rfind("\n", 0, sp.start) + 1:sp.start]):
                sp = sp.model_copy(update={"type": "connection_string"})
        out.append(sp)
    out += [Span(block=i, start=a, end=b, type="hash_or_id", confidence=0.9, source="rule", rule_id="share-link",
                 reason="share_link") for i, rng in links.items() for a, b in rng]
    return sorted(out, key=lambda s: (s.block, s.start))


def detect(blocks: Sequence[Union[Block, str]], mode: Mode = "full", preset: Preset = "balanced",
           stage1: Optional[Stage1Fn] = None, scope: Optional[Scope] = None) -> list[Span]:
    """mode가 ablation 플래그다: rules | rules+entropy | rules+struct | rules+ai | full(= 전부 + Stage 2).
    scope: mvp(개발 시크릿만) | all(개인정보 포함). None이면 PIXELCLEAN_SCOPE(기본 mvp)."""
    blocks = [_normalize_block(b) for b in blocks]
    texts = [b if isinstance(b, str) else b.text for b in blocks]
    use_entropy = mode in ("rules+entropy", "full")
    use_struct = mode in ("rules+struct", "full")
    use_ai = mode in ("rules+ai", "full") and stage1 is not None
    model_spans = stage1(texts, preset) if use_ai else [[] for _ in texts]

    cross_block = find_pem_across_blocks(texts)
    geometric = bool(blocks) and all(isinstance(b, Block) for b in blocks)
    # 2차원 자리(위·왼쪽 라벨, 표 열)는 라인 좌표가 있어야 한다 — 문자열만 들어오면 건너뛴다
    if use_struct and geometric:
        cross_block += (find_layout_candidates(blocks) + find_neighbor_context_candidates(blocks)
                        + find_chat_lone_candidates(blocks) + find_chat_answer_candidates(blocks))
    result: list[Span] = []
    for i, text in enumerate(texts):
        # Stage 0과 Stage 1 중 하나만 잡아도 후보 (미탐 최소화)
        candidates = merge_spans(stage0(text, block=i, use_entropy=use_entropy, use_struct=use_struct)
                                 + list(model_spans[i])
                                 + [sp for sp in cross_block if sp.block == i])
        if mode == "full":
            candidates = stage2(text, candidates, preset)
        result += extend_wrapped(text, candidates, next_line=not geometric)
    scope = scope or default_scope()
    if geometric:
        result = continue_wrapped_lines(list(blocks), result, preset, scope)
    # D4는 제품 경로(full)에서만 — ablation의 룰 행은 규칙 그대로의 출력을 잰다
    return _apply_policy(texts, result, scope, share_links=mode == "full")


# OCR은 긴 토큰 안의 '_'를 공백으로 읽고(JWT 서명부 `L9WXuHM_G1cON` → `L9WXuHM G1cON`), 줄바꿈된 값은 다음 줄로 넘어간다.
# 정규식은 거기서 멈춰 꼬리가 화면에 남는다(2026-10-22 시연 이미지). 판별이 끝난 시크릿 스팬만, 같은 줄의 값 조각과 다음 줄 앞머리까지 넓힌다.
_TAIL_PIECE = re.compile(r" +([A-Za-z0-9_\-+/=]{4,})")
_NEXT_LINE_HEAD = re.compile(r"[A-Za-z0-9_\-+/=.:@%]{3,}")
_MIN_SPAN_FOR_EXTEND = 20  # 짧은 비밀번호는 넓히지 않는다 — "pw=abc123 --verbose" 같은 줄에서 옵션을 삼키지 않게


def _valueish(piece: str) -> bool:
    """값 조각처럼 보이나: 숫자가 있거나 대소문자가 섞임. `--verbose` 같은 CLI 옵션(대시로 시작, 숫자 없음)은 제외 —
    base64url 서명은 `-`로 시작할 수 있으므로 대시만으로 거르지 않는다."""
    has_digit = any(c.isdigit() for c in piece)
    if piece.startswith("-") and not has_digit:
        return False
    return has_digit or (any(c.islower() for c in piece) and any(c.isupper() for c in piece))


def extend_wrapped(text: str, spans: list[Span], next_line: bool = True) -> list[Span]:
    """next_line=False면 (1)을 건너뛴다 — 좌표가 있는 블록은 continue_wrapped_lines가 '윗줄이 오른쪽 끝까지 찼는지'를 보고
    줄바꿈을 판단한다. 문자열만으로는 그 증거가 없어 .env 다음 줄의 키를 꼬리로 붙였다."""
    out = sorted(spans, key=lambda s: s.start)
    for k, sp in enumerate(out):
        if sp.type not in SECRET_TYPES or sp.end - sp.start < _MIN_SPAN_FOR_EXTEND:
            continue
        limit = out[k + 1].start if k + 1 < len(out) else len(text)
        end = sp.end
        # 1) 줄바꿈 직후의 값 조각 (접속 문자열 `…:3` ↵ `306/app`)
        if next_line and end < len(text) and text[end] == "\n":
            m = _NEXT_LINE_HEAD.match(text, end + 1)
            nl_end = text.find("\n", end + 1)
            nl_end = len(text) if nl_end == -1 else nl_end
            if m and m.end() <= limit and wrap_piece_ok(text[:nl_end], m.start(), m.end()):
                end = m.end()
        # 2) 같은 줄 끝까지 이어지는 값 조각들 (`nPsPW23C L9WXuHM G1cON`)
        line_end = text.find("\n", end)
        line_end = len(text) if line_end == -1 else line_end
        pos = end
        while pos < min(line_end, limit):
            m = _TAIL_PIECE.match(text, pos)
            if not m or m.end() > limit or not _valueish(m.group(1)):
                break
            pos = m.end()
        # 뒤가 줄 끝(닫는 따옴표만)이거나, 조각 바로 뒤에 닫는 괄호·따옴표가 붙어 있으면(`(ghp_…65j W3LnMJLuW)은 팀 공용`,
        # v2 test browser_068) 값의 꼬리다 — 문장 속 다음 단어는 괄호가 바로 붙지 않는다
        if pos > end and (text[pos:line_end].strip(" \t'\"`,;)]}") == "" or text[pos:pos + 1] in ")]}'\"`>"):
            end = pos
        if end != sp.end:
            out[k] = sp.model_copy(update={"end": end})
    return out


# ---- 화면에서 줄바꿈된 값: 블록 경계를 넘어 좌표로 잇는다 ----
# 들여쓰기·글자 크기가 달라 다음 줄이 다른 블록이 되면 extend_wrapped(같은 블록 안만)가 못 넘어간다: 터미널 `…:3306` ↵ `/app`,
# 채팅 말풍선 `접속은 mysql:/` ↵ `user:pw@host…` (실제 화면 dev 줄바꿈 미탐 28건 중 접속 문자열 19건, 2026-10-25).
_WRAP_PIECE = re.compile(r"[^\s\"'<>,;가-힣]+")
_MAX_WRAP_LINES = 8
_COMPLETE_CONN = re.compile(r":\d{2,5}/[\w.\-]+$")   # 포트·경로까지 끝난 접속 문자열 (`:543` ↵ `2/app`처럼 포트에서 잘린 건 아님)


def _wrap_below(lines: list, k: int, max_right: dict, screen: tuple[float, float] | None = None,
                need_full: bool = True, x_hang: float | None = None) -> int | None:
    """lines[k]가 오른쪽 끝까지 차서 줄바꿈된 줄이면, 이어지는 바로 아래 줄의 인덱스.

    screen=(화면 왼쪽 끝 x, 오른쪽 끝 x): 터미널 하드랩 — 윗줄이 화면 오른쪽 끝까지 차 있으면 다음 줄은 들여쓰기와 상관없이
    화면 왼쪽 끝에서 시작한다(`"DATABASE_URL=redis://…:3306` ↵ `/app",`, 실화면 dev terminal_019).
    need_full=False: 윗줄이 꽉 차지 않아도 된다(스킴이 줄 끝에서 잘린 접속 문자열처럼 다른 증거가 있을 때).
    x_hang: 값이 시작한 x. 폼·표의 값 칸은 라벨 칸 오른쪽에서 시작해 그 x로 줄바꿈된다(내어쓰기, v2 test browser_126)."""
    bi, ln, _ = lines[k]
    x, y, w, h = ln.box
    text = ln.text.rstrip()
    cw = w / max(1, len(ln.text))
    if not text:
        return None
    hard_wrap = screen is not None and x + w >= screen[1] - 2.5 * cw
    best = None
    for j, (bj, l2, _) in enumerate(lines):
        x2, y2, w2, h2 = l2.box
        gap = y2 - (y + h)
        # 바로 아래(좁은 줄 간격), 거의 같은 왼쪽 끝에서 시작. 더 왼쪽에서 시작하는 줄을 허용하면 표의 다음 행 첫 칸
        # ('Staging', 'DATABASE_URL')을 꼬리로 붙였다(dev 오탐 박스 +89). IDE 줄 번호 칸 때문에 오른쪽은 조금 더 허용
        # 한두 글자뿐인 줄은 OCR 박스가 글자에 딱 붙어 작고, 그래서 윗줄과의 틈이 커 보인다 — 줄 간격은 같다 (v3.11)
        if j == k or not l2.text or l2.text[0].isspace() or y2 <= y \
                or gap > (0.9 if len(l2.text.strip()) <= 2 else 0.6) * max(h, h2):
            continue
        at_margin = hard_wrap and abs(x2 - screen[0]) <= 2 * cw
        hang = x_hang is not None and abs(x2 - x_hang) <= 2 * cw
        if not (x - 2 * cw <= x2 <= x + 8 * cw or at_margin or hang):
            continue
        if text[:4] == l2.text[:4]:   # 'web-01 …' ↵ 'web-02 …', 반복 프롬프트: 목록이지 줄바꿈이 아니다
            continue
        if re.match(r"\d+\s", text) and re.match(r"\d+\s", l2.text):   # IDE 줄 번호
            continue
        if need_full and not at_margin and x + w < max(max_right[bi], max_right[bj]) - 2.5 * cw:   # 윗줄이 오른쪽 끝까지 차 있어야 줄바꿈
            continue
        if best is None or (y2, abs(x2 - x)) < (lines[best][1].box[1], abs(lines[best][1].box[0] - x)):
            best = j
    return best


def _consonant_run(s: str) -> int:
    return max((len(m) for m in re.findall(r"[bcdfghjklmnpqrstvwxz]+", s.lower())), default=0)   # y는 모음 취급(`Sentry`)


_SHORT_WORDS = frozenset("key id ids url uri api pw pwd otp db app ip the and for set get use run yes no on off ok new old all "
                         "log tag env dev ops qa".split())


def _fragmentish(piece: str, rest: str) -> bool:
    """줄바꿈으로 잘린 값의 꼬리처럼 생겼나(평범한 단어가 아니다): 숫자, 단어로 안 나뉘는 대소문자, 발음 안 되는 자음 연속
    (`Cbxlp`), 또는 그 줄에 홀로 있거나 한글 문장이 바로 뒤따르는 3글자 이하 조각(`Ekl`, 말풍선 `ano 맞아?`)."""
    from pixelclean.detect.rules.structural import _camel_words
    if not any(c.isalnum() for c in piece):
        return False
    alone = rest.strip(" \t'\"`,;.)]}>") == ""
    if piece.lower() in _SHORT_WORDS:
        return False   # 라벨 칸의 줄바꿈 `Secret` ↵ `key` (v3.6)
    if len(piece) <= 3:
        return alone or len(piece) == 3 and not piece.isupper() and bool(re.match(r"\s?[가-힣]", rest))
    if re.fullmatch(r"[A-Za-z]+_[\w]+|[A-Z][A-Z0-9_]+", piece):
        return False   # 키 이름(`SENDGRID_API_KEY`, `snake_case`) — 다음 줄의 라벨·키다
    if any(c.isdigit() for c in piece) or _consonant_run(piece) >= 4:
        return True
    letters = re.sub(r"[^A-Za-z]", "", piece)
    return bool(letters) and any(c.islower() for c in letters) and any(c.isupper() for c in letters[1:]) \
        and not _camel_words(letters)


# 채팅 앱은 내가 보낸 말풍선의 마지막 줄 왼쪽(말풍선 밖)에 보낸 시각을 둔다. 조각 잇기가 그 시각과 줄바꿈 꼬리를 한 줄로 이으면
# (`오후 3:47 5432/svc`) 줄이 시각의 x에서 시작해 윗줄과 왼쪽 끝이 어긋나고, 줄 머리 조각도 시각이 된다 → 줄바꿈을 볼 때는 시각을 뗀
# 줄로 본다. 로그 줄(`12:30:05 INFO`, `10:42 deploy`)과 헷갈리지 않게 오전·오후 표시가 있는 시각만 (v3.10)
_CHAT_TIME = re.compile(r"(?:오[전후]\s?\d{1,2}:\d{2}|\d{1,2}:\d{2}\s?[AaPp][Mm])\s+(?=\S)")


def _strip_chat_time(bi: int, ln: TextLine, off: int) -> tuple[int, TextLine, int]:
    from pixelclean.detect.rules.structural import _char_x
    m = _CHAT_TIME.match(ln.text)
    if not m:
        return bi, ln, off
    k = m.end()
    x = _char_x(ln, k)
    rest = TextLine(text=ln.text[k:], box=(x, ln.box[1], ln.box[0] + ln.box[2] - x, ln.box[3]),
                    char_boxes=ln.char_boxes[k:] if ln.char_boxes else None, confidence=ln.confidence)
    return bi, rest, off + k


def continue_wrapped_lines(blocks: list[Block], spans: list[Span], preset: Preset = "balanced",
                           scope: Scope = "all") -> list[Span]:
    """preset: 이어 붙여 다시 판별할 때(c)도 호출자의 민감도를 쓴다. scope: mvp면 개인정보 스팬은 뒤에서 지워지므로 '덮임'이 아니다."""
    from pixelclean.detect.rules.structural import _char_x
    lines = [_strip_chat_time(bi, ln, off) for bi, b in enumerate(blocks) for ln, off in zip(b.lines, b.line_offsets())]
    max_right: dict[int, float] = {}
    for bi, ln, _ in lines:
        max_right[bi] = max(max_right.get(bi, 0.0), ln.box[0] + ln.box[2])
    screen = (min(ln.box[0] for _, ln, _ in lines), max(max_right.values())) if lines else None
    # 줄 끝 = 끝 공백을 뺀 위치 (OCR이 값 뒤 체크 아이콘을 공백으로 정규화한 줄 `…HCP- √`)
    at_end = {(bi, off + len(ln.text.rstrip())): k for k, (bi, ln, off) in enumerate(lines)}

    def covered(bi: int, a: int, b: int) -> bool:
        # 보조 클래스(hash_or_id·placeholder)는 가리지 않으므로 '덮임'이 아니다 — 꼬리 조각을 판별기가 해시로 따로
        # 판정했어도 윗줄 시크릿의 꼬리로 잇는다 (모델 카드 §5 알려진 결함, v2c 줄바꿈 꼬리 미탐)
        # 범위가 mvp면 개인정보 스팬도 출력에서 빠진다(_apply_policy) — 줄바꿈된 접속 문자열의 꼬리 `pw@host`를 이메일 규칙이
        # 잡았다고 건너뛰면 꼬리가 그대로 보였다 (v3.8.2)
        return any(s.block == bi and s.start <= a and s.end >= b and s.type not in AUX_TYPES
                   and not (scope == "mvp" and s.type in PII_TYPES) for s in out)

    def hard(k: int, j: int) -> bool:
        """윗줄이 화면 오른쪽 끝에 닿고 아랫줄이 화면 왼쪽 끝에서 시작: 터미널 하드랩 — 단어처럼 생긴 꼬리(`abeps`)도 잇는다."""
        (_, l1, _), (_, l2, _) = lines[k], lines[j]
        cw = l1.box[2] / max(1, len(l1.text))
        return screen is not None and l1.box[0] + l1.box[2] >= screen[1] - 2.5 * cw and abs(l2.box[0] - screen[0]) <= 2 * cw

    def head_piece(j: int, relax: bool = False, is_hard: bool = False, dangling: bool = False,
                   chained: bool = False) -> tuple[int, int] | None:
        bi, ln, off = lines[j]
        m = _WRAP_PIECE.match(ln.text)
        g = m.group() if m else ""
        if not g or re.fullmatch(r"\d{1,4}", g) and ln.text[m.end():m.end() + 1].isspace():   # 줄 번호 칸
            return None
        # KEY=… 는 새 문장, 'Webhook'·'DEPLOY_TOKEN' 같은 단어는 값 조각이 아니다
        strict = len(g) >= 2 and any(c.isalnum() for c in g) and "=" not in g.rstrip("=") \
            and not re.fullmatch(r"[A-Z]?[a-z]+|[A-Z][A-Z_]*", g) and wrap_piece_ok(ln.text, 0, m.end())
        end = m.end()
        # 같은 줄에서 OCR 공백으로 끊긴 값 조각까지 (`abeps EHN-fAMwxK`) — 그 뒤가 줄 끝일 때만
        pos = end
        while True:
            t = _TAIL_PIECE.match(ln.text, pos)
            if not t or not _valueish(t.group(1)) or "=" in t.group(1).rstrip("="):
                break   # `KEY=값`은 같은 줄의 새 할당이다(diff 줄 `+OPENAI API__KEY=SK…`)
            pos = t.end()
        split = pos > end and ln.text[pos:].strip(" \t'\"`,;)]}") == ""
        if not strict:
            # 이미 두 줄 넘게 이어진 값의 마지막 줄: 그 줄에 혼자 있는 짧은 조각(`ehM`, `Nii`, `ycmd`)은 단어처럼 보여도 꼬리다.
            # 꽉 찬 줄들 아래 왼쪽 끝에 짧은 토큰 하나만 있는 배치는 줄바꿈 말고는 잘 생기지 않는다 — 잡음 벤치마크의 줄바꿈 꼬리
            # 미탐 27건 중 좁은 말풍선의 JWT·API 키 꼬리 (v3.11)
            if chained and ln.text[m.end():].strip() == "" and re.fullmatch(r"[A-Za-z0-9_\-+/=]{2,8}", g) \
                    and g.lower() not in _SHORT_WORDS and not g.isdigit():
                return off, off + end
            # 화면 오른쪽 끝에서 잘려 마지막 한 글자만 다음 줄 왼쪽 끝에 혼자 남았다(`…QiABe4` ↵ `X`). 줄 번호(숫자)와
            # 프롬프트 답(y·n·q)은 아니다 — 레드팀 유형 13, 잡음 벤치마크 3건 (v3.11)
            if is_hard and ln.text.strip() == g and re.fullmatch(r"[A-Za-z]", g) and g.lower() not in "ynq":
                return off, off + end
            # 다른 증거가 있으면 짧은·단어 모양 꼬리도 (2026-10-28): 고아 조각·말풍선 한글 문장 앞 조각(`ano 맞아?`),
            # 화면 끝 하드랩 + 뒤에 OCR 공백으로 끊긴 값 조각(`abeps EHN-fAMwxK`). 줄 번호(`9`)·한 글자는 아니다
            if not relax or len(g) < 2 or re.fullmatch(r"\d{1,4}", g) or not wrap_piece_ok(ln.text, 0, m.end(), relaxed=True):
                return None
            if not (_fragmentish(g, ln.text[m.end():]) or is_hard and split or dangling and g.lower() not in _SHORT_WORDS):
                return None   # dangling: 윗값이 이음표로 끝남(`pencil-garden-91-` ↵ `piano`) — 단어 모양 꼬리도 (v3.6)
        return off, off + (pos if split else end)

    def pem_tail(j: int) -> tuple[int, int] | None:
        """개인 키 본문 줄 바로 아래의 짧은 base64 조각 줄 — 좁은 화면에서 본문 한 줄이 `긴 줄 ↵ 짧은 꼬리`로 접힌 것.
        head_piece는 한 글자(`+`)와 단어 모양(`wmfe`, `MKHR`)을 받지 않아 그 꼬리만 샜다. 키가 아직 안 끝났다는 증거로 꼬리 바로
        아래에 본문 줄이나 END 줄이 있어야 한다 — 없으면 키 다음의 평범한 줄(`README`, `ok`)이다. 줄 번호(숫자뿐)는 아니다 (v3.10)"""
        bi, ln, off = lines[j]
        t = ln.text.strip()
        if not re.fullmatch(r"[A-Za-z0-9+/]{1,15}={0,2}", t) or re.fullmatch(r"\d{1,4}", t):
            return None
        bottom = ln.box[1] + ln.box[3]
        for _, l3, _ in lines:
            gap = l3.box[1] - bottom
            below = re.sub(r"^\d{1,4}\s+", "", l3.text)   # IDE 줄 번호
            if l3 is not ln and -0.3 * l3.box[3] <= gap <= 1.2 * l3.box[3] and (_pem_body_line(below) or _PEM_END.search(below)):
                a = off + len(ln.text) - len(ln.text.lstrip())
                return a, off + len(ln.text.rstrip())
        return None

    out = list(spans)
    # (a) 줄 끝에서 끝난 시크릿 → 다음 줄 앞 조각 (조각이 그 줄 전체면 계속)
    for sp in spans:
        if sp.type not in SECRET_TYPES:
            continue
        k = at_end.get((sp.block, sp.end))
        if sp.rule_id == "conn-string" and _COMPLETE_CONN.search(blocks[sp.block].text[sp.start:sp.end]):
            # 포트·경로까지 끝난 접속 문자열: 다음 줄은 새 명령이다(`+curl …`, v2 test browser_130). 단, 화면 오른쪽 끝에서 잘려
            # 경로의 꼬리 몇 글자만 다음 줄 왼쪽 끝에 혼자 남은 것(`…:27017/ticke` ↵ `ts`)은 잇는다 (v3.11, 잡음 벤치마크 4건)
            j = None if k is None else _wrap_below(lines, k, max_right, screen)
            if j is not None and hard(k, j):
                t = lines[j][1].text.strip()
                if re.fullmatch(r"[A-Za-z0-9_\-.]{2,12}", t) and t.lower() not in _SHORT_WORDS and not t.isdigit() \
                        and not covered(lines[j][0], lines[j][2], lines[j][2] + len(lines[j][1].text.rstrip())):
                    a = lines[j][2] + len(lines[j][1].text) - len(lines[j][1].text.lstrip())
                    out.append(sp.model_copy(update={"block": lines[j][0], "start": a, "end": lines[j][2] + len(lines[j][1].text.rstrip()),
                                                     "rule_id": "wrap-line"}))
            continue
        x_hang = None
        if k is not None and lines[k][2] <= sp.start:
            x_hang = _char_x(lines[k][1], sp.start - lines[k][2])
        relax = not _format_rule(sp)   # 고정 형식 규칙(공급자·JWT)의 꼬리는 (c) 재검사가 형식으로 확인한다
        # 값이 이음표(`-` `_` `.` `@` `/`)로 끝나면 줄이 꽉 차지 않아도 이어진다 — 표 칸 안의 줄바꿈 `pencil-garden-91-` ↵ `piano` (v3.6)
        dangling = blocks[sp.block].text[sp.end - 1:sp.end] in "-_.@/" and sp.end - sp.start >= 6
        chained = "\n" in blocks[sp.block].text[sp.start:sp.end]   # 값이 이미 두 줄에 걸쳐 있다
        for _ in range(_MAX_WRAP_LINES):
            j = None if k is None else _wrap_below(lines, k, max_right, screen, x_hang=x_hang, need_full=not dangling)
            piece = None if j is None else (sp.rule_id == "pem-block" and pem_tail(j)) or head_piece(j, relax, hard(k, j), dangling,
                                                                                                     chained)
            if piece is None or covered(lines[j][0], *piece):
                break
            out.append(sp.model_copy(update={"block": lines[j][0], "start": piece[0], "end": piece[1],
                                             "rule_id": "wrap-line"}))
            chained = True
            k = j if piece[1] == lines[j][2] + len(lines[j][1].text.rstrip()) else None
    # (b) 스킴이 윗줄 끝에 걸친 접속 문자열: 윗줄 끝 토큰 + 아랫줄들 앞 토큰을 이어 _CONN 재검사
    for k, (bi, ln, off) in enumerate(lines):
        # 줄 안에 스킴이 있으면 거기서부터(비밀번호·호스트 속 OCR 공백 `seoul@229*@ pro`, `Korea 462!l@…loca`), 없으면 끝 토큰
        # 스킴 쌍점 뒤 OCR 공백(`postgres: //`)도 스킴이다 (v3.10)
        tail = re.search(r"(?<![A-Za-z0-9])[a-z0-9+]{3,}(?:[:;]/{1,2}| ?[:;] //)[^가-힣]*$|[^\s가-힣]+$", ln.text.rstrip(), re.I)
        if not tail:
            continue
        alone = conn_search(tail.group()) or _CONN_NO_AT.search(tail.group())
        if alone and alone.end() == len(tail.group()) and _COMPLETE_CONN.search(alone.group()):
            continue   # 이 줄에서 이미 끝난 접속 문자열 — 다음 줄을 호스트 꼬리로 붙이지 않는다
        # 스킴이 줄 끝에서 잘렸으면(`접속은 mysql:/|`) 윗줄이 꽉 차지 않아도 된다 — 채팅 앱은 URL을 '/'에서 끊는다
        scheme_cut = bool(re.search(r"[a-z0-9+]{3,}[:;][/|l]{0,2}$", tail.group(), re.I))
        pieces, j = [], k
        for _ in range(3):
            # 말풍선은 URL을 `-`·`.`에서 끊고 오른쪽을 비워 둔다(`…eagle-north-` ↵ `seven-19@app-prod.c….ap-northeast-` ↵ `2.rds…:27017/prod`).
            # 지금까지 이은 끝이 이음표·점이면 호스트가 아직 안 끝난 것이므로 윗줄이 꽉 차지 않아도 잇는다 (v3.9)
            so_far = lines[pieces[-1][0]][1].text[:pieces[-1][1][1] - lines[pieces[-1][0]][2]] if pieces else tail.group()
            j = _wrap_below(lines, j, max_right, screen, need_full=not (scheme_cut or so_far.rstrip()[-1:] in ("-", ".")))
            piece = None if j is None else head_piece(j)
            if j is not None and re.match(r"[A-Za-z_][\w.\-]*\s*[:=](?:\s|$)", lines[j][1].text):
                break   # 다음 줄이 `gitlabToken: …` 같은 새 키 — 호스트·포트 꼬리가 아니다 (v3.5)
            if j is not None and (piece is None or not pieces):
                # _CONN이 검증하므로 다음 줄 앞의 OCR 공백 낀 조각까지 통째로(`Tig` ↵ `er 1496$@10.0.3.17:6379/app직접`)
                lm = re.match(r"[^\s가-힣\"'<>]+(?: [^\s가-힣\"'<>]+)*", lines[j][1].text)
                if lm and (piece is None or lm.end() > piece[1] - lines[j][2]):
                    piece = (lines[j][2], lines[j][2] + lm.end())
            if piece is None:
                break
            pieces.append((j, piece))
            if piece[1] != lines[j][2] + len(lines[j][1].text):
                break
        if not pieces:
            continue
        t1 = tail.group()
        joined = t1 + "".join(blocks[lines[j][0]].text[a:b] for j, (a, b) in pieces)
        m = conn_search(joined.replace("|", "/")) or _CONN_NO_AT.search(joined.replace("|", "/"))
        if not m or m.start() >= len(t1) or m.end() <= len(t1):
            continue
        if len(t1) > 0 and not re.search(r"[.:/@]", joined[len(t1):m.end()]) and not scheme_cut:
            continue   # 다음 줄에서 붙은 부분에 호스트·포트·경로 흔적이 없다(`…@prod-db.` ↵ `if err nil` — 코드 다음 줄)
        new = [Span(block=bi, start=off + tail.start() + m.start(), end=off + tail.end(), type="connection_string",
                    confidence=0.9, source="rule", rule_id="conn-wrap")]
        pos = len(t1)
        for j, (a, b) in pieces:
            if m.end() <= pos:
                break
            new.append(Span(block=lines[j][0], start=a, end=min(b, a + m.end() - pos), type="connection_string",
                            confidence=0.9, source="rule", rule_id="conn-wrap"))
            pos += b - a
        out += [s for s in new if not covered(s.block, s.start, s.end)]
    # (c) 줄바꿈 이어 붙여 다시 보기: 윗줄 + 아랫줄 앞 조각을 한 줄로 이어 규칙·판별기를 다시 돌린다. 줄바꿈이 형식을 깬 경우 —
    #     공급자 접두어·키워드가 잘림(`"sk-p` ↵ `roj-…`, `&pas` ↵ `sword=…`), 길이 조건 미달(`glpat-…kaJ` ↵ `Ekl`),
    #     헤더 값 앞부분이 짧음(`Bearer VavaSlzaKeid` ↵ `6sP58…`) (v2 dev·test 줄바꿈 미탐, 2026-10-28)
    out += _rejoin_wrapped(blocks, lines, max_right, screen, out, covered, preset)
    return out


def _rejoin_wrapped(blocks, lines, max_right, screen, out, covered, preset: Preset = "balanced") -> list[Span]:
    """줄바꿈 연쇄(최대 4줄: 윗줄 + 꽉 찬 다음 줄들의 앞 조각)를 한 줄로 이어 Stage 0·2를 다시 돌리고, 이음매를 넘는 시크릿을 줄별
    조각으로 되돌린다. '덮였나'는 마스킹 대상(시크릿) 스팬만 본다 — 앞 조각만 본 판별기가 보조 클래스로 내린 JWT 머리
    (`Bearer eyJ…J9.eyJzdWIiOiAiMjExNT` → hash_or_id)를 이어 붙인 판정이 되살린다(v2 dev browser_025)."""
    def masked(bi: int, a: int, b: int) -> bool:
        return any(s.block == bi and s.type in SECRET_TYPES and s.start <= a and s.end >= b for s in out + new)

    new: list[Span] = []
    for k, (bi, ln, off) in enumerate(lines):
        text = ln.text.rstrip()
        if not text or text[-1] in "\"'`;,:)]}" or re.search(r"[가-힣]$", text):
            continue   # 괄호·구두점으로 끝난 줄은 코드·문장의 끝이다(`… = pwd)` ↵ `if …`)
        # 키만 있는 줄(`client_secret=`) 아래로 값이 내려갔다: 말풍선이 `=` 뒤에서 줄을 바꾸면 윗줄은 짧다. 값 조각만 본 판별기는
        # 키가 같은 줄에 없어 해시로 내린다 — 윗줄이 꽉 차지 않아도 이어서 한 줄로 다시 판별한다 (v3.10)
        km = re.search(r"(?<![\w.\-])([A-Za-z_][\w.\-]*) ?=$", text)
        key_only = bool(km and match_keyword(km.group(1)))
        # 말풍선은 이음표에서도 줄을 바꾼다(`OPENAI_API_KEY=sk-proj-` ↵ 본문): 윗줄이 짧아도 값이 이음표로 끝나면 이어 본다.
        # 연쇄는 6줄까지 — 좁은 말풍선의 JWT는 다섯 줄을 넘는다(3줄에서 끊으면 마지막 줄 `ehM`이 샜다) (v3.11)
        joiner = re.search(r"[A-Za-z0-9][\w\-]{4,}[-_]$", text) is not None
        chain = []   # (줄 인덱스, 이은 텍스트 안 시작, 조각 길이)
        joined, j = text, k
        for hop in range(6):
            j = _wrap_below(lines, j, max_right, screen, need_full=not ((key_only or joiner) and hop == 0))
            if j is None:
                break
            m = _WRAP_PIECE.match(lines[j][1].text)
            if not m:
                break
            head = m.group()
            # 다음 줄이 새 문장(`REGION=…`)이면 잇지 않는다 — 단, 윗줄 끝이 쿼리·옵션 구분자 뒤 잘린 키(`&pas`)면 키의 나머지다
            split_kw = re.search(r"[A-Za-z_]+$", joined)
            head_kw = re.match(r"[A-Za-z_]*", head).group()
            # 윗줄 끝과 아랫줄 머리를 이어야 키워드가 되면(`…=passw` ↵ `ord=값`) 키의 나머지다 — 아랫줄 머리만으로는 키워드가 아닐 때만 (v3.9)
            seam_kw = bool(split_kw and head_kw and not match_keyword(head_kw) and match_keyword(split_kw.group() + head_kw))
            if re.match(r"[A-Za-z_][\w.\-]*\s*[=:]", head) and not re.search(r"[?&;][A-Za-z_]*$", joined) and not seam_kw:
                break
            chain.append((j, len(joined), len(head)))
            joined += head
            if m.end() < len(lines[j][1].text.rstrip()):
                break   # 조각이 그 줄 전체가 아니면 연쇄는 여기서 끝
        if not chain:
            continue
        cut = len(text)
        cands = merge_spans(stage0(joined, block=bi, use_entropy=False, use_struct=True))
        for sp in stage2(joined, cands, preset):   # 한 줄일 때와 같은 민감도로 판별한다 (v3.8.2)
            if sp.type not in SECRET_TYPES or sp.end <= cut or sp.rule_id == "conn-string":
                continue   # 접속 문자열 줄바꿈은 (b)가 맡는다(호스트 정규식이 다음 줄 단어 `npm`·`if`까지 삼킨다)
            j1, _, _ = chain[0]
            l2 = lines[j1][1]
            if sp.start >= cut:
                # 아랫줄 안에서만 잡힌 값은 이음매를 넘는 키워드 덕분일 때만(`&pas` ↵ `sword=값`) — 아니면 아랫줄 혼자 판단할 일
                wm = re.search(r"[A-Za-z_]+$", joined[:cut])
                word = (wm.group() if wm else "") + (re.match(r"[A-Za-z_]*", joined[cut:]).group())
                if not key_only and (not wm or not match_keyword(word)):
                    continue
            part = l2.text[:max(0, min(sp.end, chain[0][1] + chain[0][2]) - cut)]
            digits_ok = re.match(r"\s?[가-힣]", l2.text[len(part):]) is not None   # `728 맞아?` (v3.6)
            if sp.start < cut and (len(part) < 2 and len(chain) == 1 or re.fullmatch(r"\d{1,4}", part) and not digits_ok
                                   or not wrap_piece_ok(l2.text, 0, len(part), relaxed=True)):
                continue
            # 윗줄만으로 이미 값을 잡았으면(완결된 토큰·값) 다음 줄 단어(`changeme`, `Signing`, `Yuki`)는 꼬리가 아니다 —
            # 꼬리 모양(숫자·무작위 대소문자·자음 연속·고아 조각)일 때만
            if sp.start < cut and masked(bi, off + cut - 1, off + cut) and not _fragmentish(part, l2.text[len(part):]):
                continue
            # 자리·엔트로피 후보는 형식 증거가 없다 — 꼬리가 짧은 단어(`if`, `for`)면 잇지 않는다
            if sp.start < cut and not _format_rule(sp) and not (_fragmentish(part, l2.text[len(part):])
                                                                 or wrap_piece_ok(l2.text, 0, len(part))):
                continue
            pieces = []
            if sp.start < cut:
                pieces.append((bi, off + sp.start, off + cut))
            for jj, at, n in chain:
                a, b = max(sp.start, at) - at, min(sp.end, at + n) - at
                if b > a:
                    pieces.append((lines[jj][0], lines[jj][2] + a, lines[jj][2] + b))
            for pb, a, b in pieces:
                if not masked(pb, a, b):
                    new.append(sp.model_copy(update={"block": pb, "start": a, "end": b, "rule_id": "wrap-rejoin"}))
    return new
