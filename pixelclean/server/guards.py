"""요청이 앱에 닿기 전에 거르는 ASGI 미들웨어. FastAPI·Starlette 버전에 기대지 않는 순수 ASGI다.

- LocalOnly: 이 컴퓨터에서 온 요청만 받는다(연결한 쪽 주소·프록시 머리말·Host·Origin 검사).
- ApiPrefix: /api/x를 /x로 바꾼다 — 빌드된 프론트를 이 서버가 내줄 때도 개발 때(Vite 프록시)와 같은 경로를 쓰게.
- BodyLimit: 본문을 메모리에 받으며 상한을 넘으면 그 자리에서 413, 제한 시간 안에 다 오지 않으면 408.

경로는 root_path(uvicorn --root-path)를 뗀 라우트 경로로 본다 — Starlette가 라우팅에 쓰는 것과 같다. 날 경로(scope["path"])로
보면 root_path를 줄 때 본문 상한이 조용히 꺼졌다.

Host·Origin은 적힌 값(PIXELCLEAN_ALLOWED_HOSTS·PIXELCLEAN_CORS)과 받은 값을 둘 다 브라우저가 쓰는 꼴(browser_host·browser_origin)로
맞춰 비교한다. 실행기의 안내(`__main__.py`)도 같은 함수로 만든다 — 안내대로 넣은 값이 서버에서 막히지 않게. 적힌 값은 환경 변수의
값마다 한 번만 바꾼다. 받은 값은 ASCII일 때만 맞춰 보고(국제 이름을 바꾸는 idna에는 넣지 않는다 — 브라우저는 punycode로 보낸다),
Host·Origin은 요청마다 하나씩만 받는다 — 머리말마다 값 맞추기를 되풀이하면 머리말을 수십만 줄 붙인 요청 하나가 이벤트 루프를 수
초씩 세웠다(httptools는 머리말 수·크기에 제한이 없다).
"""
from __future__ import annotations

import functools
import ipaddress
import json
import logging
import os
import re
from typing import Callable

import anyio
import idna   # anyio의 의존성이다. 적힌 국제 도메인 이름을 브라우저(Chrome)와 같은 UTS 46 규칙으로 바꾼다(받은 값에는 쓰지 않는다)

log = logging.getLogger("pixelclean")
DEFAULT_CORS = "http://localhost:5173"
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
# 이 컴퓨터의 출처(아무 포트) — 브라우저 꼴로 맞춘 값과 전체 일치로 본다. 포트는 ASCII 숫자만(`\d`는 다른 문자의 숫자도 받는다)
LOOPBACK_ORIGIN = r"https?://(localhost|127\.0\.0\.1|\[::1\])(:[0-9]{1,5})?"
_LOOPBACK_ORIGIN = re.compile(LOOPBACK_ORIGIN)
DEFAULT_PORTS = {"http": 80, "https": 443}
# `스킴://호스트[:포트]` 하나(끝의 `/` 하나는 봐준다 — 주소 창에서 복사한 값). 경로가 붙은 값은 출처가 아니다. 대소문자는 ASCII만
# 가린다 — 호스트는 소문자로 바꾸지 않고 browser_host에 넘긴다
_ORIGIN = re.compile(r"([a-z][a-z0-9+.\-]*)://(\[[^\[\]/]*\]|[^\[\]:/]*)(?::([0-9]{1,5}))?/?", re.IGNORECASE | re.ASCII)
# 프록시가 원래 보낸 쪽을 적는 머리말. uvicorn은 X-Forwarded-For로 연결한 쪽 주소(scope["client"])를 바꾼다 —
# FORWARDED_ALLOW_IPS='*'(컨테이너에서 흔하다)면 다른 기기가 `X-Forwarded-For: 127.0.0.1`만 보내 주소 검사를 넘었다
PROXY_HEADERS = frozenset({b"x-forwarded-for", b"forwarded", b"x-real-ip"})
NOT_LOCAL = ("이 서버는 이 컴퓨터의 화면에서만 부를 수 있습니다 "
             "(다른 출처는 PIXELCLEAN_CORS, 다른 주소는 PIXELCLEAN_ALLOWED_HOSTS에 넣는다)")
READ_TIMEOUT_S = 120.0   # 본문 하나를 다 받는 제한 — 멈춘 업로드가 받은 조각(최대 상한만큼)을 쥔 채 남지 않게
# 받은 Host·Origin 값의 상한. 브라우저의 값은 300바이트를 넘지 않는다(DNS 이름 253자 + 스킴·포트). 더 긴 값은 맞춰 보지 않고 막는다
# — 10MB짜리 하나를 맞추는 데 0.2초쯤 걸렸다
MAX_SENT = 1024
TOO_SLOW = "요청 본문을 제때 다 받지 못했습니다 — 다시 보내 주세요"


def browser_host(name: str) -> str:
    """호스트 이름을 브라우저가 Host·Origin에 쓰는 꼴로: 소문자, IP는 줄인 꼴(`[0:0::1]` → `::1`, 대괄호 없이), 한글 같은 국제 도메인
    이름은 Chrome처럼 UTS 46으로 바꾼 뒤 label마다 punycode(`사무실-PC.test` → `xn---pc-oc0nx2toqd.test`, `사무실_PC` →
    `xn--_pc-oc0nx2toqd`, `☕.test` → `xn--53h.test` — Chrome 158 실측). idna.encode는 쓰지 않는다: IDNA 2008 글자 검사로 Chrome이
    받는 `_`·기호·앞뒤 `-`를 거절해, 그런 이름은 바꾸지 못하고 Chrome이 보내지 않는 값을 안내했다. 소문자로 먼저 바꾸지도 않는다
    (UTS 46이 맞춘다) — str.lower()는 끝 글자 Σ를 ς로 바꿔 Chrome(σ)과 달랐다. 파이썬의 `idna` 코덱(IDNA 2003)은 `faß`를 `fass`로
    바꿔 Chrome의 `xn--fa-hia`와 다르다. UTS 46이 받지 않는 글자가 든 이름은 소문자로만 — 브라우저도 그 주소를 열지 못한다.
    `127.1`·`0x7f.0.0.1` 같은 줄인 IPv4는 Chrome과 달리 바꾸지 않는다(맞지 않아 막힐 뿐이다). 받은 머리말 값에는 ASCII일 때만
    쓴다(sent_host·allowed_origin)."""
    name = name.strip()
    lowered = name.lower()
    bare = lowered[1:-1] if lowered.startswith("[") and lowered.endswith("]") else lowered
    try:
        return ipaddress.ip_address(bare).compressed
    except ValueError:
        pass
    if name.isascii():
        return lowered
    try:
        # Chrome(WHATWG URL)과 같은 선택: STD3 규칙 끔, 비전이 처리(기본값 — transitional 인자는 idna가 없앨 예정이라 넘기지 않는다)
        mapped = idna.uts46_remap(name, std3_rules=False)
    except (idna.IDNAError, UnicodeError, ValueError):
        return lowered
    return ".".join(label if label.isascii() else "xn--" + label.encode("punycode").decode("ascii")
                    for label in mapped.split("."))


def browser_origin(value: str) -> str:
    """출처를 브라우저가 Origin 머리말에 쓰는 꼴로: 소문자 스킴, browser_host의 호스트(IPv6는 대괄호), 기본 포트(http 80·https 443)는
    빼고 포트의 앞 0도 뺀다(`HTTP://MyPC:80` → `http://mypc`, `http://[2001:DB8::10]:08000/` → `http://[2001:db8::10]:8000` — Chrome
    158 실측). 출처 꼴이 아닌 값(`null`, `*`, 경로가 붙은 값)은 소문자로만."""
    text = value.strip()
    m = _ORIGIN.fullmatch(text)
    if m is None:
        return text.lower()
    scheme, port = m.group(1).lower(), m.group(3)
    host = browser_host(m.group(2))
    if ":" in host:
        host = f"[{host}]"
    if port is None or int(port) == DEFAULT_PORTS.get(scheme):
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{int(port)}"


def _listed(raw: str) -> list[str]:
    """쉼표로 나눈 목록. 앞뒤 띄어쓰기는 지운다 — `a, b`의 ` b`가 따로 남아 그 출처가 막히던 문제."""
    return [item.strip() for item in raw.split(",") if item.strip()]


@functools.lru_cache(maxsize=16)
def cors_origins(raw: str) -> tuple[str, ...]:
    """PIXELCLEAN_CORS의 출처들을 브라우저가 보내는 꼴로(browser_origin). 예전에는 적힌 그대로 비교해, 컴퓨터 이름을 적힌 대로
    (`http://MyPC:8000`)·기본 포트를 붙여(`http://mypc:80`)·한글 이름으로 넣으면 그 출처가 늘 막혔다. 같은 값은 한 번만 바꾼다."""
    return tuple(browser_origin(item) for item in _listed(raw))


@functools.lru_cache(maxsize=16)
def _hosts(raw: str) -> frozenset[str]:
    return frozenset(browser_host(item) for item in _listed(raw))


def extra_hosts() -> frozenset[str]:
    """PIXELCLEAN_ALLOWED_HOSTS — 일부러 이 컴퓨터 밖에도 열 때의 Host 이름들(browser_host 꼴). 요청 때 읽는다(바꾸는 일은 값마다
    한 번)."""
    return _hosts(os.environ.get("PIXELCLEAN_ALLOWED_HOSTS", ""))


def host_name(header: str) -> str:
    """Host 머리말에서 포트를 뗀 이름. `[::1]:8000` → `::1`."""
    h = header.strip().lower()
    if h.startswith("["):
        end = h.find("]")
        return h[1:end] if end > 0 else h
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


def sent_host(header: bytes) -> str | None:
    """받은 Host 머리말의 이름(포트를 뗀 브라우저 꼴). ASCII가 아니거나 MAX_SENT보다 길면 None(받지 않는다) — 브라우저는 국제
    이름도 punycode로 보낸다. 받은 값을 idna에 넣으면 머리말 하나에 수 초가 걸릴 수 있었다(긴 값, 길이 제한이 없는 옛 idna)."""
    if len(header) > MAX_SENT or not header.isascii():
        return None
    return browser_host(host_name(header.decode("ascii")))


def allowed_host(name: str | None) -> bool:
    return name is not None and (name in LOOPBACK_HOSTS or name in extra_hosts())


def allowed_origin(origin: str) -> bool:
    """이 컴퓨터의 아무 포트(Vite 5173·5174, 이 서버 자신)이거나 PIXELCLEAN_CORS에 있는 출처. `null`은 막는다. 받은 값도 브라우저
    꼴로 맞춰 본다 — 적힌 값만 맞추면 그 값을 그대로 보낸 요청(`curl -H "Origin: http://MyPC:8000"`)이 막혔다. 브라우저가 보내는
    값은 이미 그 꼴이라 서로 다른 출처가 같아지지 않는다. ASCII가 아니거나 MAX_SENT보다 긴 받은 값은 막는다(sent_host와 같은 까닭)."""
    if len(origin) > MAX_SENT or not origin.isascii():
        return False
    origin = browser_origin(origin)
    if _LOOPBACK_ORIGIN.fullmatch(origin):
        return True
    return origin in cors_origins(os.environ.get("PIXELCLEAN_CORS", DEFAULT_CORS))


def loopback_peer(client) -> bool:
    """연결한 쪽(scope["client"])이 이 컴퓨터인가. 주소가 없으면(유닉스 소켓) 이 컴퓨터다. IP가 아닌 이름은 막는다."""
    if not client:
        return True
    try:
        ip = ipaddress.ip_address(client[0])
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)   # ::ffff:127.0.0.1
    return ip.is_loopback or (mapped is not None and mapped.is_loopback)


def blocked(scope) -> str | None:
    """막을 까닭(`client`·`host`·`origin`) 또는 None.

    Host·Origin은 브라우저가 바꿀 수 없는 머리말이라 DNS 리바인딩과 다른 사이트의 요청을 막지만, 다른 기기의 curl은 아무 값이나
    보낸다 — 0.0.0.0에 묶으면 `Host: localhost`로 들어왔다. 그래서 PIXELCLEAN_ALLOWED_HOSTS로 일부러 열지 않았으면 연결한 쪽
    주소도 이 컴퓨터여야 하고, 프록시를 거친 요청(X-Forwarded-For·Forwarded·X-Real-IP)도 받지 않는다 — 원래 보낸 쪽을 알 수
    없고, uvicorn이 그 머리말로 연결한 쪽 주소를 바꿔 쓴다(브라우저는 이 머리말을 붙이지 않는다). Host·Origin이 두 번 이상 오면
    막는다 — 브라우저는 하나씩만 보낸다(RFC 9112도 Host가 둘이면 거절하라고 한다). 그래서 값 맞추기는 요청마다 Host·Origin 한 번씩이다."""
    local_only = not extra_hosts()
    if local_only and not loopback_peer(scope.get("client")):
        return "client"
    hosts = origins = 0
    for key, value in scope.get("headers") or []:
        if local_only and key in PROXY_HEADERS:
            return "client"
        if key == b"host":
            hosts += 1
            if hosts > 1 or not allowed_host(sent_host(value)):
                return "host"
        elif key == b"origin":
            origins += 1
            if origins > 1 or not allowed_origin(value.decode("latin-1")):
                return "origin"
    return None


def route_path(scope) -> str:
    """라우팅에 쓰는 경로 — root_path를 뗀다(starlette._utils.get_route_path와 같은 규칙)."""
    path, root = scope["path"], scope.get("root_path") or ""
    if root and path.startswith(root) and (len(path) == len(root) or path[len(root)] == "/"):
        return path[len(root):]
    return path


async def reject(send, status: int, detail: str, close: bool = False) -> None:
    """계약 2절의 에러 형식({"detail": "..."})으로 바로 답한다. close면 답한 뒤 연결을 닫는다(남은 본문을 더 받지 않는다)."""
    body = json.dumps({"detail": detail}, ensure_ascii=False).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    if close:
        headers.append((b"connection", b"close"))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class LocalOnly:
    """다른 기기(연결한 쪽 주소), DNS 리바인딩(Host), 다른 사이트의 요청(Origin)을 막는다. multipart POST는 CORS 사전 확인 없이
    날아가고 CORS는 응답만 숨기므로, 막지 않으면 사용자가 연 아무 웹페이지나 이 서버에 분석을 시킬 수 있었다. 본문을 읽기 전에 거른다.
    Origin이 없는 요청(curl, 같은 출처의 GET)은 주소와 Host만 본다. 웹소켓 핸드셰이크도 같은 검사를 한다(CORS가 적용되지 않는다).
    환경 변수는 요청 때 읽는다."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        reason = blocked(scope)
        if reason is None:
            return await self.app(scope, receive, send)
        log.warning("blocked reason=%s", reason)   # 값(주소·Host·Origin)은 남기지 않는다(계약 8절)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        return await reject(send, 403, NOT_LOCAL)


class ApiPrefix:
    """`/api/x`를 `/x`로. vite.config.ts의 프록시 rewrite와 같은 규칙이라 프론트 코드는 그대로다."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            route = route_path(scope)
            if route == "/api" or route.startswith("/api/"):
                root = scope["path"][:len(scope["path"]) - len(route)]
                scope = dict(scope, path=root + (route[4:] or "/"))
                raw, head = scope.get("raw_path"), root.encode("utf-8")
                if raw is not None and raw.startswith(head):
                    rest = raw[len(head):]
                    if rest == b"/api" or rest.startswith(b"/api/"):
                        scope["raw_path"] = head + (rest[4:] or b"/")
        await self.app(scope, receive, send)


class BodyLimit:
    """POST 본문 상한. `limit_for(route_path)`가 (상한 바이트, 413 문구)를 준다(None이면 제한 없음).

    Content-Length가 상한을 넘으면 읽지 않고 413, 아니면 메모리에 받으며 세다가 넘는 순간 413(청크 전송 포함). 413 뒤에 오는
    본문은 uvicorn이 읽어서 버린다(쌓지 않는다) — 연결을 바로 닫으면 클라이언트가 413 대신 연결 끊김을 봤다.
    `read_timeout_s` 안에 본문이 다 오지 않으면 408로 답하고 연결을 닫는다 — 멈춘 업로드가 받은 조각을 쥔 채 남지 않게.
    받은 조각은 그대로 하나씩 다시 흘려 앱에 넘기고 넘긴 조각은 놓는다 — 하나로 합치면 본문이 메모리에 두 벌 남았다.
    업로드를 디스크에 쓰지 않게 하는 쪽(app.py의 스풀 문턱)과 짝이다 — 스풀 문턱을 없앤 만큼 메모리 상한을 여기서 건다."""

    def __init__(self, app, limit_for: Callable[[str], tuple[int, str] | None], read_timeout_s: float = READ_TIMEOUT_S):
        self.app, self.limit_for, self.read_timeout_s = app, limit_for, read_timeout_s

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        rule = self.limit_for(route_path(scope))
        if rule is None:
            return await self.app(scope, receive, send)
        limit, detail = rule
        declared = dict(scope.get("headers") or []).get(b"content-length", b"").strip()
        if declared.isdigit() and int(declared) > limit:
            return await reject(send, 413, detail)
        chunks, size, too_big = [], 0, False
        with anyio.move_on_after(self.read_timeout_s) as deadline:   # 답은 이 범위 밖에서 보낸다(보내는 중에 끊기지 않게)
            while True:
                message = await receive()
                if message["type"] != "http.request":   # 클라이언트가 끊었다
                    return
                body = message.get("body", b"")
                size += len(body)
                if size > limit:
                    too_big = True
                    break
                chunks.append(body)
                if not message.get("more_body", False):
                    break
        if too_big:
            chunks.clear()
            return await reject(send, 413, detail)
        if deadline.cancelled_caught:
            chunks.clear()
            log.warning("body timeout limit_s=%.0f", self.read_timeout_s)   # 크기·내용은 남기지 않는다
            return await reject(send, 408, TOO_SLOW, close=True)
        chunks.reverse()

        async def replay():
            if chunks:
                return {"type": "http.request", "body": chunks.pop(), "more_body": bool(chunks)}
            return await receive()   # 본문을 다 넘긴 뒤는 끊김 확인(is_disconnected) — 원래 receive로

        await self.app(scope, replay, send)
