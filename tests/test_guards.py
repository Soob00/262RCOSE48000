"""미들웨어(server/guards.py)를 순수 ASGI로 직접 부른다 — FastAPI·TestClient가 감추는 경로(root_path)와 본문 흐름을 본다."""
import logging

import anyio
import pytest

from pixelclean.server import guards
from pixelclean.server.guards import (TOO_SLOW, ApiPrefix, BodyLimit, LocalOnly, allowed_origin, blocked, browser_host,
                                      browser_origin, loopback_peer, route_path)


def scope(path: str, root: str = "", method: str = "POST", headers=()) -> dict:
    """uvicorn처럼 path에 root_path를 붙여 둔다(--root-path로 띄웠을 때)."""
    return {"type": "http", "method": method, "path": root + path, "raw_path": (root + path).encode(), "root_path": root,
            "headers": list(headers), "client": ("127.0.0.1", 1)}


def run(app, sc: dict, messages: list[dict]):
    """앱을 한 번 부르고 (보낸 응답 메시지, 앱이 본 scope·본문) — receive는 messages를 차례로, 다 쓰면 끊김."""
    sent, inbox = [], list(messages)

    async def receive():
        return inbox.pop(0) if inbox else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)
    anyio.run(app, sc, receive, send)
    return sent


def recorder():
    seen = {}

    async def app(sc, receive, send):
        seen["path"], seen["raw_path"], body = sc["path"], sc.get("raw_path"), b""
        while True:
            m = await receive()
            if m["type"] != "http.request":
                break
            body += m.get("body", b"")
            seen.setdefault("parts", []).append(len(m.get("body", b"")))
            if not m.get("more_body"):
                break
        seen["body"] = body
        seen["after"] = (await receive())["type"]   # 본문 다음은 원래 receive(끊김 확인)로 간다
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})
    return app, seen


@pytest.mark.parametrize("path, root, route", [
    ("/detect", "", "/detect"), ("/detect", "/pc", "/detect"), ("", "/pc", ""), ("/pcx/detect", "", "/pcx/detect"),
])
def test_route_path_drops_the_root_path_like_starlette(path, root, route):
    assert route_path(scope(path, root)) == route


def test_route_path_keeps_paths_outside_the_root():
    sc = scope("/elsewhere")
    sc["root_path"] = "/pc"
    assert route_path(sc) == "/elsewhere"


@pytest.mark.parametrize("root", ["", "/pc"])
def test_api_prefix_follows_the_root_path(root):
    app, seen = recorder()
    run(ApiPrefix(app), scope("/api/detect", root), [{"type": "http.request", "body": b"", "more_body": False}])
    assert seen["path"] == root + "/detect" and seen["raw_path"] == (root + "/detect").encode()


@pytest.mark.parametrize("root", ["", "/pc"])
def test_the_body_cap_holds_under_a_root_path(root):
    """uvicorn --root-path로 띄우면 scope["path"]에 root가 붙는다 — 날 경로로 보면 상한이 꺼졌다."""
    app, seen = recorder()
    limit = BodyLimit(app, lambda p: (10, "too big") if p == "/detect" else None)
    sent = run(limit, scope("/detect", root), [{"type": "http.request", "body": b"x" * 6, "more_body": True},
                                               {"type": "http.request", "body": b"x" * 6, "more_body": False}])
    assert sent[0]["status"] == 413 and "body" not in seen


def test_a_declared_length_over_the_cap_is_refused_without_reading():
    async def never(*a):
        pytest.fail("본문을 읽었다")
    app, seen = recorder()
    limit = BodyLimit(app, lambda p: (10, "too big"))
    sent = []

    async def send(message):
        sent.append(message)
    anyio.run(limit, scope("/detect", headers=[(b"content-length", b"11")]), never, send)
    assert sent[0]["status"] == 413 and b"too big" in sent[1]["body"] and not seen


def test_the_body_is_passed_on_piece_by_piece_and_then_the_real_receive():
    """받은 조각을 순서대로 하나씩 넘긴다(합친 사본을 두지 않는다). 다 넘긴 뒤는 원래 receive — 끊김 확인이 된다."""
    app, seen = recorder()
    parts = [b"a" * 3, b"b" * 4, b"c" * 5]
    messages = [{"type": "http.request", "body": p, "more_body": i < len(parts) - 1} for i, p in enumerate(parts)]
    sent = run(BodyLimit(app, lambda p: (100, "too big")), scope("/detect"), messages)
    assert sent[0]["status"] == 200 and seen["body"] == b"".join(parts) and seen["parts"] == [3, 4, 5]
    assert seen["after"] == "http.disconnect"


def test_get_requests_and_unlimited_paths_pass_untouched():
    app, seen = recorder()
    run(BodyLimit(app, lambda p: None), scope("/x"), [{"type": "http.request", "body": b"q" * 50, "more_body": False}])
    assert seen["body"] == b"q" * 50


def test_a_stalled_upload_gets_408_and_the_connection_is_closed(caplog):
    """본문이 제한 시간 안에 다 오지 않으면 받은 조각을 버리고 408 — 멈춘 업로드가 메모리(최대 상한만큼)를 쥔 채 남지 않게.
    로그에는 제한 시간만 남는다."""
    app, seen = recorder()
    sent, reads = [], []

    async def receive():
        reads.append(1)
        if len(reads) == 1:
            return {"type": "http.request", "body": b"x" * 5, "more_body": True}
        await anyio.sleep(30)            # 클라이언트가 멈췄다(회귀면 30초 뒤 끊김으로 끝나 실패한다)
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)
    limit = BodyLimit(app, lambda p: (100, "too big"), read_timeout_s=0.2)
    with caplog.at_level(logging.WARNING, logger="pixelclean"):
        anyio.run(limit, scope("/detect"), receive, send)
    assert sent[0]["status"] == 408 and (b"connection", b"close") in sent[0]["headers"] and not seen
    assert TOO_SLOW.encode() in sent[1]["body"]
    assert "body timeout limit_s=0" in caplog.text


def test_a_client_that_leaves_mid_body_gets_no_answer_and_the_app_is_not_called():
    app, seen = recorder()
    sent = run(BodyLimit(app, lambda p: (100, "too big")), scope("/detect"),
               [{"type": "http.request", "body": b"x" * 5, "more_body": True}])   # 그다음은 끊김
    assert sent == [] and not seen


@pytest.mark.parametrize("client, headers", [
    (("192.168.0.77", 1), []),                                         # 다른 기기
    (("127.0.0.1", 1), [(b"x-forwarded-for", b"127.0.0.1")]),          # 프록시를 거쳤다
    (("127.0.0.1", 1), [(b"host", b"evil.example")]),                  # DNS 리바인딩
    (("127.0.0.1", 1), [(b"origin", b"https://evil.example")]),        # 다른 사이트
])
def test_a_blocked_request_is_refused_before_its_body_is_read(monkeypatch, client, headers):
    """막을 요청은 본문을 한 바이트도 받지 않고 403 — 미들웨어 순서가 바뀌어 본문을 먼저 받으면 상한만큼 메모리를 썼다."""
    monkeypatch.delenv("PIXELCLEAN_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("PIXELCLEAN_CORS", raising=False)
    app, seen = recorder()
    reads, sent = [], []

    async def receive():
        reads.append(1)
        return {"type": "http.request", "body": b"x", "more_body": False}

    async def send(message):
        sent.append(message)
    anyio.run(LocalOnly(BodyLimit(app, lambda p: (100, "too big"))), dict(scope("/detect", headers=headers), client=client),
              receive, send)
    assert sent[0]["status"] == 403 and reads == [] and not seen


@pytest.mark.parametrize("name", [b"x-forwarded-for", b"forwarded", b"x-real-ip"])
def test_proxy_headers_count_as_another_machine_unless_opened_on_purpose(monkeypatch, name):
    """uvicorn은 X-Forwarded-For로 연결한 쪽 주소를 바꾼다 — 원래 보낸 쪽을 알 수 없으니 이 컴퓨터로 보지 않는다."""
    monkeypatch.delenv("PIXELCLEAN_ALLOWED_HOSTS", raising=False)
    assert blocked(scope("/detect", headers=[(name, b"127.0.0.1")])) == "client"
    assert blocked(scope("/detect")) is None
    monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", "192.168.0.10")   # 일부러 열었으면 주소처럼 보지 않는다
    assert blocked(scope("/detect", headers=[(name, b"10.0.0.1"), (b"host", b"192.168.0.10:8000")])) is None


def test_allowed_hosts_are_matched_without_case(monkeypatch):
    monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", "MyBox.Local, 192.168.0.10")
    for host in (b"mybox.local:8000", b"MYBOX.LOCAL", b"192.168.0.10"):
        assert blocked(dict(scope("/x", headers=[(b"host", host)]), client=("192.168.0.77", 1))) is None
    assert blocked(dict(scope("/x", headers=[(b"host", b"other.local")]), client=("192.168.0.77", 1))) == "host"


# (적힌 값, Chrome 158이 Origin에 쓰는 값) — new URL(값).origin으로 얻었다(2026-12-07)
BROWSER_ORIGINS = [
    ("http://MyPC.test:80/", "http://mypc.test"), ("https://MyPC.test:443", "https://mypc.test"),
    ("https://mypc.test:8443", "https://mypc.test:8443"), ("HTTP://MyPC.test:08000/", "http://mypc.test:8000"),
    ("http://192.168.0.10:80", "http://192.168.0.10"), ("http://[2001:DB8:0:0::10]:80/", "http://[2001:db8::10]"),
    ("http://[0:0:0:0:0:0:0:1]:5173", "http://[::1]:5173"), ("http://Bücher.test:8000", "http://xn--bcher-kva.test:8000"),
    ("http://faß.test", "http://xn--fa-hia.test"),   # 파이썬의 idna 코덱(IDNA 2003)이면 fass.test — Chrome과 다르다
    ("http://사무실-PC.test:8000/", "http://xn---pc-oc0nx2toqd.test:8000"), ("http://회의실.local:8000", "http://xn--3v4bl5fu7p.local:8000"),
    # IDNA 2008 글자 검사(idna.encode)는 `_`·기호를 거절했다 — Chrome은 받는다
    ("http://사무실_PC.test:8000", "http://xn--_pc-oc0nx2toqd.test:8000"), ("http://☕.test", "http://xn--53h.test"),
    ("http://ΣΑΣ-PC.test:8000", "http://xn---pc-nxc3gb.test:8000"),   # str.lower()를 먼저 하면 끝 Σ가 ς — Chrome은 σ
]


@pytest.mark.parametrize("typed, browser", BROWSER_ORIGINS)
def test_origins_are_compared_in_the_form_the_browser_sends(typed, browser):
    """적힌 값을 브라우저가 Origin에 쓰는 꼴(소문자, 기본 포트 없음, 줄인 IPv6, punycode)로 맞춘다. 브라우저가 보낸 값은 그대로다 —
    서로 다른 출처가 같아지지 않는다."""
    assert browser_origin(typed) == browser and browser_origin(browser) == browser


def test_values_that_are_not_an_origin_stay_as_they_are():
    for value in ("null", "*", "http://a.example/path", "file://", "http://a.example:٨٠٠٠"):   # 마지막은 아라비아 숫자 포트
        assert browser_origin(value) == value
    assert browser_origin(" HTTP://A.Example/Path ") == "http://a.example/path"
    assert allowed_origin("http://localhost:5173") and not allowed_origin("http://localhost:٥١٧٣")   # 포트는 ASCII 숫자만


# (적힌 값, Chrome 158의 new URL(...).hostname) — 2026-12-07 실측
@pytest.mark.parametrize("typed, browser", [("MyPC.local", "mypc.local"), ("[0:0::1]", "::1"), ("0:0:0:0:0:0:0:1", "::1"),
                                             ("사무실-PC.test", "xn---pc-oc0nx2toqd.test"), ("faß.test", "xn--fa-hia.test"),
                                             ("a_b.local", "a_b.local"), ("사무실_PC", "xn--_pc-oc0nx2toqd"),
                                             ("♥pc.test", "xn--pc-s0x.test"), ("❤️.test", "xn--qei.test"),
                                             ("-사무실.test", "xn----ib2f33l7qc.test"), ("ΣΑΣ", "xn--mxa9ab"),
                                             ("ｍｙｐｃ.test", "mypc.test"), ("MÜNCHEN.test", "xn--mnchen-3ya.test")])
def test_host_names_are_compared_in_the_form_the_browser_sends(typed, browser):
    assert browser_host(typed) == browser


def test_a_host_or_origin_header_comes_once(monkeypatch):
    """Host·Origin이 둘 이상이면 막는다 — 브라우저는 하나씩 보낸다. 예전에는 줄마다 값을 맞춰, 허용된 값을 수십만 줄 붙인 요청
    하나가 이벤트 루프를 수 초씩 세웠다."""
    monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", "192.168.0.10")
    monkeypatch.setenv("PIXELCLEAN_CORS", "http://192.168.0.10:8000")

    def check(*headers):
        return blocked(dict(scope("/x", headers=headers), client=("192.168.0.77", 1)))
    host, origin = (b"host", b"192.168.0.10:8000"), (b"origin", b"http://192.168.0.10:8000")
    assert check(host, origin) is None and check(host) is None
    assert check(host, host, origin) == "host" and check(host, (b"host", b"localhost")) == "host"
    assert check(host, origin, origin) == "origin" and check(origin, host, origin) == "origin"


def test_received_values_are_not_run_through_idna(monkeypatch):
    """브라우저는 Host·Origin을 ASCII(국제 이름은 punycode)로, 300바이트 안으로 보낸다. 그 밖의 받은 값은 맞춰 보지 않고 막는다 —
    idna에 넣으면 값 하나에 수 초가 걸릴 수 있었고(옛 idna는 길이 제한도 없다), 소프트 하이픈을 끼운 `local\\xadhost`는 localhost로
    바뀌어 통과했다. 적힌 값은 그대로 바꾼다."""
    long_name = ".".join(["a" * 63] * 3 + ["a" * 61])   # DNS 이름의 최대 길이(253자)
    monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", f"사무실-PC.test, {long_name}")
    monkeypatch.setenv("PIXELCLEAN_CORS", "http://사무실-PC.test:8000")
    guards.extra_hosts(), guards.cors_origins("http://사무실-PC.test:8000")   # 적힌 값은 미리 바꿔 둔다

    def no_idna(*args, **kwargs):
        raise AssertionError("받은 값이 idna에 닿았다")
    monkeypatch.setattr(guards.idna, "uts46_remap", no_idna)

    def check(host: bytes, origin: bytes | None = None):
        headers = [(b"host", host)] + ([(b"origin", origin)] if origin else [])
        return blocked(dict(scope("/x", headers=headers), client=("192.168.0.77", 1)))
    puny = b"xn---pc-oc0nx2toqd.test:8000"
    assert check(puny, b"http://" + puny) is None
    assert check(f"{long_name}:8000".encode(), f"https://{long_name}:8443".encode()) == "origin"   # 출처는 PIXELCLEAN_CORS에 없다
    assert check(f"{long_name}:8000".encode()) is None   # 긴 이름도 브라우저가 보내는 길이면 받는다
    assert check("사무실-PC.test:8000".encode()) == "host"            # 날 UTF-8
    assert check(b"local\xadhost") == "host"
    assert check(b" " * 2000 + b"localhost") == "host"                # 앞뒤 공백을 지우면 맞는 값이어도 1KB가 넘으면
    assert check(puny, "http://사무실-PC.test:8000".encode()) == "origin"
    assert check(puny, b"http://localhost:5173" + b" " * 2000) == "origin"
    assert not allowed_origin("http://사무실-PC.test:8000") and allowed_origin("http://xn---pc-oc0nx2toqd.test:8000")


def test_matching_work_does_not_grow_with_the_headers(monkeypatch):
    """값 맞추기(browser_host)는 요청마다 Host·Origin 한 번씩, 적힌 값은 환경 변수 값마다 한 번이다 — 머리말을 몇 줄 붙여도."""
    monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", "사무실-PC.test, 192.168.0.10")
    monkeypatch.setenv("PIXELCLEAN_CORS", "http://사무실-PC.test:8000")
    guards.cors_origins.cache_clear()
    guards._hosts.cache_clear()
    calls, real = [], guards.browser_host

    def counted(name):
        calls.append(name)
        return real(name)
    monkeypatch.setattr(guards, "browser_host", counted)
    headers = [(b"host", b"xn---pc-oc0nx2toqd.test:8000"), (b"origin", b"http://xn---pc-oc0nx2toqd.test:8000")]
    pads = [(b"x-pad", b"a" * 40)] * 20_000
    for _ in range(20):
        assert blocked(dict(scope("/x", headers=headers + pads), client=("192.168.0.77", 1))) is None
    assert len(calls) == 3 + 2 * 20   # 적힌 값 셋(주소 둘·출처 하나)은 한 번씩, 요청마다 Host·Origin 하나씩
    calls.clear()
    many = headers[:1] * 20_000 + headers[1:] * 20_000
    assert blocked(dict(scope("/x", headers=many), client=("192.168.0.77", 1))) == "host" and len(calls) == 1


def test_hosts_and_origins_match_whichever_way_they_are_written(monkeypatch):
    """적힌 값과 받은 값을 둘 다 브라우저 꼴로 맞춰 본다. 예전에는 적힌 값만 소문자로 맞춰 그 값을 그대로 보낸 요청(curl)이
    막혔고, 기본 포트를 붙여(`:80`)·한글 이름으로 적으면 브라우저의 요청이 늘 막혔다."""
    monkeypatch.setenv("PIXELCLEAN_ALLOWED_HOSTS", "MyBox.Local, 사무실-PC.test")
    monkeypatch.setenv("PIXELCLEAN_CORS", "http://MyBox.Local:80, http://사무실-PC.test:8000")

    def check(host: bytes, origin: bytes):
        return blocked(dict(scope("/x", headers=[(b"host", host), (b"origin", origin)]), client=("192.168.0.77", 1)))
    assert check(b"mybox.local", b"http://mybox.local") is None                  # 브라우저가 보내는 꼴
    assert check(b"xn---pc-oc0nx2toqd.test:8000", b"http://xn---pc-oc0nx2toqd.test:8000") is None
    assert check(b"MyBox.Local", b"http://MyBox.Local:80") is None               # 적힌 그대로
    assert check(b"MYBOX.LOCAL", b"HTTP://MYBOX.LOCAL") is None
    assert check(b"[0:0:0:0:0:0:0:1]:8000", b"http://[0:0::1]:8000") is None    # 이 컴퓨터 주소를 길게 적은 꼴
    assert check(b"mybox.local", b"http://mybox.local:8000") == "origin"         # 다른 포트·다른 출처는 그대로 막힌다
    assert check(b"mybox.local", b"http://other.local") == "origin"
    assert check(b"other.local", b"http://mybox.local") == "host"


@pytest.mark.parametrize("client, local", [
    (("127.0.0.1", 1), True), (("127.9.9.9", 1), True), (("::1", 1), True), (("::ffff:127.0.0.1", 1), True),
    (None, True),                                    # 유닉스 소켓(--uds) — 연결한 쪽 주소가 없다
    (("192.168.0.77", 1), False), (("10.0.0.1", 1), False), (("::ffff:192.168.0.1", 1), False),
    (("fe80::1", 1), False), (("testclient", 50000), False), (("", 0), False),
])
def test_loopback_peer(client, local):
    assert loopback_peer(client) is local
