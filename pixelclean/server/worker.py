"""시간 제한이 있는 작업 프로세스. 분석(OCR·탐지)을 자식 프로세스 하나에서 돌리고, 제한을 넘기면 그 프로세스를 죽이고 새로 띄운다.

파이썬 스레드는 밖에서 멈출 수 없고 정규식은 GIL을 쥔 채 돈다 — 서버 프로세스 안에서 탐지가 멈추면 타임아웃을 낼 스레드조차
돌지 못한다(rules-v3.8.2의 경로 정규식이 그랬다). 그래서 스레드가 아니라 프로세스로 가른다.
요청과 응답은 파이프(메모리)로만 오간다 — 디스크에 쓰지 않는다.
"""
from __future__ import annotations

import multiprocessing as mp
import threading
import traceback
from typing import Any, Callable


class WorkerTimeout(Exception):
    """제한 시간 안에 답이 오지 않았다. 작업 프로세스는 이미 죽였고 새것이 뜨는 중이다."""


class WorkerCrashed(Exception):
    """작업 프로세스가 죽었거나 처리 중 예외를 냈다. 내용은 예외 종류와 위치뿐이다(입력 글자를 싣지 않는다)."""


def _where(e: BaseException) -> str:
    # 무저장 원칙: 예외 메시지에는 OCR 글자가 섞일 수 있어 종류와 코드 위치만 넘긴다
    frames = traceback.extract_tb(e.__traceback__)
    last = f" {frames[-1].filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{frames[-1].lineno}" if frames else ""
    return type(e).__name__ + last


def _loop(conn, load: Callable[[], Any] | None, handle: Callable[[Any], Any]) -> None:
    try:
        conn.send(("ready", load() if load else None))
    except Exception as e:
        traceback.print_exc()  # 모델 로드 실패 — 사용자 입력이 없는 단계라 전체를 찍는다
        conn.send(("failed", _where(e)))
        return
    while True:
        try:
            req = conn.recv()
        except (EOFError, OSError):
            return
        try:
            out = ("ok", handle(req))
        except Exception as e:
            out = ("error", _where(e))
        conn.send(out)


class Worker:
    """`load()`를 한 번 돌린 자식 프로세스에 `handle(req)`를 한 건씩 맡긴다. 한 번에 한 건(잠금)."""

    def __init__(self, load: Callable[[], Any] | None, handle: Callable[[Any], Any], timeout_s: float,
                 startup_s: float = 300.0):
        self._load, self._handle = load, handle
        self.timeout_s, self.startup_s = timeout_s, startup_s
        self._ctx = mp.get_context("spawn")  # 운영체제에 상관없이 같은 방식 — 모델은 자식만 올린다
        self._lock = threading.Lock()
        self._proc = self._conn = None
        self._ready = False
        self.info: Any = None
        self.restarts = 0

    def start(self) -> Any:
        """프로세스를 띄우고 `load()`가 끝날 때까지 기다린다. `load()`가 돌려준 값을 돌려준다."""
        with self._lock:
            self._spawn()
            self._await_ready()
        return self.info

    def call(self, req: Any) -> Any:
        """제한 시간은 잠금을 얻은 뒤부터 잰다(앞 요청을 기다린 시간은 세지 않는다)."""
        with self._lock:
            try:
                if not self._ready:
                    if self._proc is None:
                        self._spawn()
                    self._await_ready()
                try:
                    self._conn.send(req)
                except OSError:
                    raise WorkerCrashed("exited") from None
                tag, value = self._recv(self.timeout_s)
            except (WorkerTimeout, WorkerCrashed):
                self._kill()
                self._spawn()  # 다음 요청이 덜 기다리게 지금 띄워 둔다 — 모델 로드는 자식이 한다
                self.restarts += 1
                raise
            if tag != "ok":
                raise WorkerCrashed(value)  # 처리 중 예외 — 프로세스는 살아 있고 다음 요청을 받는다
            return value

    def close(self) -> None:
        with self._lock:
            self._kill()

    def _spawn(self) -> None:
        parent, child = self._ctx.Pipe()
        self._proc = self._ctx.Process(target=_loop, args=(child, self._load, self._handle), daemon=True)
        self._proc.start()
        child.close()
        self._conn, self._ready = parent, False

    def _await_ready(self) -> None:
        tag, value = self._recv(self.startup_s)
        if tag != "ready":
            raise WorkerCrashed(value)
        self.info, self._ready = value, True

    def _recv(self, limit_s: float) -> tuple[str, Any]:
        try:
            if not self._conn.poll(limit_s):
                raise WorkerTimeout()
            return self._conn.recv()
        except (EOFError, OSError):
            raise WorkerCrashed("exited") from None

    def _kill(self) -> None:
        if self._proc is not None:
            self._proc.kill()
            self._proc.join(5)
        if self._conn is not None:
            self._conn.close()
        self._proc = self._conn = None
        self._ready = False
