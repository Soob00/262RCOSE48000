"""로컬 실행기 — 이 컴퓨터에서만 받는 탐지 서버를 띄우고, 빌드된 검수 화면이 있으면 같은 주소에서 연다.

    python -m pixelclean.server            # http://127.0.0.1:8000
    python -m pixelclean.server --open     # 준비되면 기본 브라우저로 연다
    python -m pixelclean.server --port 8001

uvicorn을 직접 부를 때와 다른 점: 루프백 주소에만 묶고, 접속 기록(access log — 클라이언트 IP와 요청 줄)과 웹소켓, 프록시 머리말
(X-Forwarded-For로 연결한 쪽 주소 바꾸기)을 끈다(계약 2·8절). 웹소켓은 이 앱에 없다. 실제로 묶인 포트를 알리고(--port 0),
기동 중(모델 로드)에 Ctrl+C·종료 신호가 오면 로드를 기다리지 않고 멈추고, 끄는 중에 Ctrl+C를 한 번 더 누르면(강제 종료) 돌던
분석을 버리고 FORCE_GRACE_S 뒤에도 열린 연결(올리다 멈춘 업로드, 응답을 읽지 않는 쪽)은 끊고 끝난다(Windows도 — uvicorn 명령으로
띄우면 asyncio 루프·파이썬 3.12 이상에서는 그것들을 기다린다).
화면은 frontend 폴더에서 `npm ci` 뒤 `npm run build`로 만든 frontend/dist(또는 PIXELCLEAN_WEB_DIR)를 내준다. 없으면 API만 뜨고
--open이어도 브라우저를 열지 않는다(열면 404 페이지다).
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import multiprocessing
import socket
import sys
import threading
import time
import webbrowser

from pixelclean.server.guards import LOOPBACK_HOSTS, allowed_origin, browser_host, browser_origin, extra_hosts
from pixelclean.server.web import web_dir
from pixelclean.server.worker import request_stop

STARTUP_FAILURE = 3   # uvicorn과 같은 종료 코드
WILDCARD_HOSTS = ("0.0.0.0", "::", "")
BUILD_HINT = "화면: frontend 폴더에서 npm ci 뒤 npm run build"   # &&는 Windows PowerShell 5.1에서 문법 오류라 쓰지 않는다
FORCE_GRACE_S = 1.0   # 강제 종료 뒤 버린 분석의 500이 나갈 틈 — 그 뒤에도 열린 연결은 끊는다
log = logging.getLogger("pixelclean")


def _announced_host(host: str) -> str:
    """알릴 주소의 호스트(브라우저가 쓰는 꼴 — guards.browser_host). 모든 주소에 묶었으면 이 컴퓨터 주소로 — `::`는 IPv6에만
    묶이므로(IPV6_V6ONLY) `::1`."""
    name = browser_host(host)
    if name in ("0.0.0.0", ""):
        return "127.0.0.1"
    if name == "::":
        return "::1"
    return name


def _site(host: str) -> str:
    """알릴 주소의 `http://호스트` 부분(IPv6는 대괄호)."""
    name = _announced_host(host)
    return f"http://[{name}]" if ":" in name else f"http://{name}"


def url_for(host: str, port: int) -> str:
    """준비됐다고 알릴 주소. 호스트는 브라우저가 쓰는 꼴이다(소문자, 줄인 IP, 국제 도메인은 punycode)."""
    return f"{_site(host)}:{port}/"


def missing_for_this_browser(host: str, port: int) -> list[str]:
    """이 컴퓨터의 브라우저로 url_for(host, port)의 화면을 쓰려면 더 넣어야 하는 값(`이름에 값`). 비었으면 그대로 된다.
    특정 LAN 주소에만 묶으면 이 컴퓨터에서 열어도 연결한 쪽 주소·Host가 그 주소라 PIXELCLEAN_ALLOWED_HOSTS가, 화면의 분석
    요청(POST)은 같은 출처여도 Origin을 붙이므로 그 출처가 PIXELCLEAN_CORS에도 있어야 한다 — 예전에는 주소만 보고 브라우저를
    열어, 화면은 떴지만 분석은 전부 403이었다. 값은 브라우저가 보내는 꼴로 안내하고 서버와 같은 함수(guards)로 검사한다 —
    예전에는 친 그대로(`--host MyPC`)·기본 포트를 붙여(`:80`) 안내해, 안내대로 넣으면 실행기는 브라우저를 열고 분석은 전부
    403이었고, 맞게 넣으면 빠졌다고 했다. --port 0이면 실행마다 운영체제가 포트를 골라 그 출처를 미리 넣어 둘 수 없다 — 포트를
    정하라고 알린다(예전에는 맞출 수 없는 `:0`을 안내했다)."""
    name = browser_host(host)
    if name in LOOPBACK_HOSTS or name in WILDCARD_HOSTS:
        return []
    missing = []
    if name not in extra_hosts():
        missing.append(f"PIXELCLEAN_ALLOWED_HOSTS에 {name}")
    if not port:
        missing.append(f"--port를 정하고 PIXELCLEAN_CORS에 {_site(host)}:<그 포트>(--port 0은 실행마다 포트가 바뀐다)")
    else:
        origin = browser_origin(url_for(host, port))
        if not allowed_origin(origin):
            missing.append(f"PIXELCLEAN_CORS에 {origin}")
    return missing


def _refused_here(host: str, missing: list[str], opening: bool) -> None:
    print(f"주의: {host}에만 묶으면 이 컴퓨터의 브라우저로 열어도 403이다 — 넣어야 열린다: {', '.join(missing)}"
          + (" (브라우저는 열지 않는다)" if opening else ""), file=sys.stderr)


def bound_port(server, host: str, fallback: int) -> int:
    """실제로 묶인 포트. --port 0이면 운영체제가 고른다 — 인자 그대로 알리면 `:0`이 나갔다. 주소가 둘로 풀리면(localhost →
    127.0.0.1·::1, 빈 주소 → 0.0.0.0·::) 소켓마다 포트가 다를 수 있어 알릴 주소(url_for)와 같은 주소 체계의 소켓을 고른다."""
    family = socket.AF_INET6 if ":" in _announced_host(host) else socket.AF_INET
    first = None
    for srv in getattr(server, "servers", None) or []:
        for sock in getattr(srv, "sockets", None) or []:
            try:
                port = int(sock.getsockname()[1])
            except (OSError, IndexError, TypeError, ValueError):
                continue
            if getattr(sock, "family", None) == family:
                return port
            first = port if first is None else first
    return fallback if first is None else first


def _announce_when_ready(server, host: str, port: int, open_browser: bool) -> None:
    while not server.started and not server.should_exit:
        time.sleep(0.2)
    if not server.started or server.should_exit:   # 뜨자마자 끄는 중이면 알리지도, 브라우저를 열지도 않는다
        return
    url = url_for(host, bound_port(server, host, port))
    print(f"PixelClean 준비됨: {url}  (끄기: Ctrl+C)", file=sys.stderr, flush=True)
    if open_browser:
        webbrowser.open(url)


def _cut_connections(server) -> None:
    """아직 열린 연결을 끊는다(이벤트 루프에서 돈다). uvicorn의 연결 목록(server.server_state.connections)과 연결마다의 transport에
    기댄다 — 없으면 아무것도 하지 않는다. 로그에는 개수만 남긴다(계약 8절)."""
    cut = 0
    for conn in list(getattr(getattr(server, "server_state", None), "connections", None) or ()):
        transport = getattr(conn, "transport", None)
        if transport is not None:
            transport.abort()
            cut += 1
    if cut:
        log.warning("forced quit cut connections n=%d", cut)


def _cut_after_grace(server) -> None:
    """FORCE_GRACE_S 뒤 _cut_connections를 이벤트 루프에 건다. 신호 처리기에서 부르므로 루프에는 call_soon_threadsafe로만 손댄다.
    uvloop은 그 전에 끝나 있다(강제 종료면 연결을 기다리지 않는다) — 루프가 닫히며 걸어 둔 것도 버린다."""
    try:
        loop = asyncio.get_running_loop()
        loop.call_soon_threadsafe(loop.call_later, FORCE_GRACE_S, _cut_connections, server)
    except RuntimeError:   # 도는 루프가 없거나 이미 닫혔다 — 끊을 연결도 없다
        pass


def _stop_handler(server, handle_exit):
    """uvicorn의 신호 처리기(server.handle_exit)를 감싼다. 기동 중이면 모델 로드를 기다리지 않게 하고(자식이 아직 없을 때 온
    Ctrl+C, 서버에만 보낸 종료 신호), uvicorn이 강제 종료로 바꾸면(정상 종료 중의 Ctrl+C) 돌던 분석과 줄 선 요청을 버리고
    FORCE_GRACE_S 뒤에도 열린 연결은 끊는다 — asyncio 루프(Windows, 파이썬 3.12 이상)의 uvicorn은 강제 종료여도 열린 연결이 다
    닫히기를 기다려, 예전에는 분석을 다 돌린 뒤에야, 올리다 멈춘 업로드가 있으면 본문 제한 시간(120초)까지, 응답을 읽지 않는
    쪽이 있으면 끝없이 기다렸다(uvloop은 기다리지 않는다)."""
    def stop(sig, frame) -> None:
        request_stop()
        handle_exit(sig, frame)
        if getattr(server, "force_exit", False):
            request_stop(force=True)
            _cut_after_grace(server)
    return stop


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pixelclean.server", description="PixelClean 로컬 탐지 서버 + 검수 화면")
    parser.add_argument("--host", default="127.0.0.1",
                        help="묶을 주소 (기본 127.0.0.1 — 이 컴퓨터에서만. 다른 주소는 PIXELCLEAN_ALLOWED_HOSTS도 필요)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--open", action="store_true", help="준비되면 기본 브라우저로 화면을 연다")
    args = parser.parse_args(argv)

    import uvicorn

    if browser_host(args.host) not in LOOPBACK_HOSTS:
        print(f"주의: {args.host}에 묶는다. 다른 기기의 요청은 PIXELCLEAN_ALLOWED_HOSTS(주소)를 정하기 전까지 403이다. 정하면 "
              "그 네트워크의 누구나 인증 없이 분석을 시킬 수 있다(화면에서 열려면 PIXELCLEAN_CORS(출처)도)", file=sys.stderr)
    missing = missing_for_this_browser(args.host, args.port)
    here = not missing
    if missing:
        _refused_here(args.host, missing, args.open)
    built = web_dir() is not None
    if not built:
        print("검수 화면이 빌드돼 있지 않다 — API만 뜬다" + (" (브라우저는 열지 않는다)" if args.open else "") +
              f" ({BUILD_HINT})", file=sys.stderr)
    # proxy_headers=False: X-Forwarded-For로 연결한 쪽 주소를 바꾸지 않는다 — 이 서버는 프록시 뒤에 두지 않는다(계약 2절)
    server = uvicorn.Server(uvicorn.Config("pixelclean.server.app:app", host=args.host, port=args.port,
                                           access_log=False, ws="none", proxy_headers=False))
    server.handle_exit = _stop_handler(server, server.handle_exit)   # uvicorn은 server.run() 안에서 이 속성을 신호 처리기로 건다
    threading.Thread(target=_announce_when_ready, args=(server, args.host, args.port, args.open and built and here),
                     daemon=True).start()
    try:
        server.run()
    except KeyboardInterrupt:   # uvicorn은 정리를 마친 뒤 받은 Ctrl+C를 다시 올린다 — uvicorn.run()처럼 조용히 끝낸다
        pass
    return 0 if server.started else STARTUP_FAILURE


if __name__ == "__main__":
    multiprocessing.freeze_support()   # 실행 파일로 묶었을 때(PyInstaller 등) 작업 프로세스가 이 진입점을 다시 돌지 않게
    sys.exit(main())
