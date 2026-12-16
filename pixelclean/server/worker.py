"""시간 제한이 있는 작업 프로세스. 분석(OCR·탐지)을 자식 프로세스 하나에서 돌리고, 제한을 넘기면 그 프로세스를 죽이고 새로 띄운다.

파이썬 스레드는 밖에서 멈출 수 없고 정규식은 GIL을 쥔 채 돈다 — 서버 프로세스 안에서 탐지가 멈추면 타임아웃을 낼 스레드조차
돌지 못한다(rules-v3.8.2의 경로 정규식이 그랬다). 그래서 스레드가 아니라 프로세스로 가른다.
요청과 응답은 파이프(메모리)로만 오간다 — 디스크에 쓰지 않는다.

잠금 규칙 — 어기면 서로 기다리며 멈춘다(종료 중에 그랬고, 그러면 Ctrl+C·SIGTERM도 듣지 않았다):
- 잠금을 쥔 스레드는 이벤트 루프를 기다리지 않는다. 요청이 끊겼는지(이벤트 루프에 묻는다)는 잠금을 쥐기 전에만 본다.
- 이벤트 루프는 잠금을 기다리지 않는다. 서버의 종료 처리는 close()를 스레드에서 부른다.
잠금을 쥔 쪽의 기다림(기동·분석)은 STOP_POLL_S씩 나눠, close()·서버 종료·자식의 죽음을 그 안에 알아챈다.
"""
from __future__ import annotations

import contextlib
import multiprocessing as mp
import os
import signal
import threading
import time
import traceback
from multiprocessing.connection import wait as _wait
from typing import Any, Callable

STOP_POLL_S = 0.2   # 기다리며 서버가 끝나는 중인지·자식이 죽었는지 보는 간격
_stop = threading.Event()    # 서버가 끝나는 중(정상 종료) — 받은 요청은 마저 처리한다
_force = threading.Event()   # 강제 종료 — 돌던 분석·줄 선 요청도 버린다


class WorkerTimeout(Exception):
    """제한 시간 안에 답이 오지 않았다. 작업 프로세스는 이미 죽였고, 서버가 끝나는 중이 아니면 새것이 뜨는 중이다."""


class WorkerCrashed(Exception):
    """작업 프로세스가 죽었거나 처리 중 예외를 냈다. 내용은 예외 종류와 위치뿐이다(입력 글자를 싣지 않는다)."""


class WorkerCancelled(Exception):
    """차례를 기다리는 동안 요청한 쪽이 연결을 끊었다. 분석은 시작하지 않았다."""


def where(e: BaseException) -> str:
    """예외의 종류와 마지막 코드 위치(`ValueError rules.py:120`). 무저장 원칙: 예외 메시지에는 OCR 글자가 섞일 수 있어 싣지 않는다."""
    frames = traceback.extract_tb(e.__traceback__)
    last = f" {frames[-1].filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{frames[-1].lineno}" if frames else ""
    return type(e).__name__ + last


_where = where   # 예전 이름


def request_stop(force: bool = False) -> None:
    """서버가 끝나는 중이다 — 기동 중인 작업 프로세스(모델 로드)를 더 기다리지 않고, 죽은 작업 프로세스를 새로 띄우지 않는다.
    이미 돌고 있는 분석은 끝까지 기다린다(정상 종료는 받은 요청에 답한다). 실행기가 Ctrl+C·종료 신호에서 부른다.
    force: 강제 종료(두 번째 Ctrl+C) — 돌던 분석은 STOP_POLL_S 안에 버리고(자식을 죽인다), 줄 선 요청은 돌리지 않는다. 다 WorkerCrashed
    ("stopped")로 끝나 연결이 닫혀야 uvicorn이 끝난다(asyncio 루프는 강제 종료여도 연결이 다 닫히기를 기다린다 — _server_gone)."""
    _stop.set()
    if force:
        _force.set()


def _server_gone() -> bool:
    """서버 프로세스가 끝나고 있다 — 메인 스레드가 이미 끝나, 파이썬이 남은 스레드(분석을 기다리는 스레드풀)를 기다리는 중이다.
    uvloop을 쓰는 uvicorn(macOS·Linux의 uvicorn[standard])의 강제 종료가 그렇다: 정리(close())를 건너뛰고 연결을 기다리지 않고
    끝난다. 그 분석은 받을 쪽이 없다 — 예전에는 그 분석이 끝나거나 제한 시간(30초)이 지날 때까지 프로세스가 끝나지 않았고, 시간
    초과면 끝나는 중에 작업 프로세스를 새로 띄웠다. asyncio 루프(Windows — uvloop이 없다, 파이썬 3.12 이상)는 강제 종료여도 열린
    연결이 다 닫히기를 기다려 메인 스레드가 끝나지 않는다 — 그래서 실행기는 강제 종료를 request_stop(force=True)로 따로 알린다."""
    return not threading.main_thread().is_alive()


@contextlib.contextmanager
def _stop_on_signals():
    """기다리는 동안 Ctrl+C·종료 신호가 오면 기다림을 멈추게 한다. 원래 처리기(uvicorn의 것)도 그대로 부른다.

    터미널의 Ctrl+C는 프로세스 묶음 전체에 가서 자식도 바로 끝나지만, 자식이 아직 없을 때 온 신호와 서버 PID에만 보낸 신호(kill,
    IDE의 정지 버튼, 서비스 관리자)는 자식에 닿지 않는다 — 그러면 모델 로드(첫 실행이면 다운로드)가 끝날 때까지 기다렸다.
    처리기는 메인 스레드에서만 바꿀 수 있고, 파이썬 처리기(uvicorn 등)가 걸려 있을 때만 잇는다(기본 동작·무시는 그대로 둔다)."""
    saved = {}
    if threading.current_thread() is threading.main_thread():
        for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            sig = getattr(signal, name, None)
            prev = signal.getsignal(sig) if sig is not None else None
            if not callable(prev):
                continue

            def chained(signum, frame, prev=prev):
                _stop.set()
                prev(signum, frame)
            signal.signal(sig, chained)
            saved[sig] = (prev, chained)
    try:
        yield
    finally:
        for sig, (prev, chained) in saved.items():
            if signal.getsignal(sig) is chained:   # 그 사이 누가(uvicorn이 끝나며) 바꿨으면 그대로 둔다
                signal.signal(sig, prev)


def _quit_now(signum, frame) -> None:
    os._exit(128 + signum)


def _exit_with_parent() -> None:
    """부모(서버)가 죽으면 같이 끝난다 — kill -9·강제 종료로 서버만 사라지면, 분석 중이던 자식이 주인 없이 그 분석을 끝까지
    (멈춘 분석이면 영영) 돌며 CPU를 썼다. 쉬는 자식은 파이프가 닫혀 이미 끝난다. 한계: GIL을 쥔 채 도는 정규식이 멈춰 있으면
    그 정규식이 끝나야 이 스레드가 돈다(OCR·sleep 같은 곳은 바로 끝난다)."""
    parent = mp.parent_process()
    if parent is None:
        return

    def watch() -> None:
        try:
            _wait([parent.sentinel])
        except Exception:
            return
        os._exit(1)
    threading.Thread(target=watch, name="pixelclean-parent-watch", daemon=True).start()


def _loop(conn, load: Callable[[], Any] | None, handle: Callable[[Any], Any]) -> None:
    # Ctrl+C는 터미널이 프로세스 묶음 전체에 보낸다.
    # - 모델을 올리는 동안: 바로 끝낸다. 부모는 파이프가 닫힌 것을 보고 기동을 멈춘다 — 무시하면 로드가 끝날 때까지
    #   (첫 실행이면 OCR 모델 다운로드까지) 서버가 다 뜬 뒤에야 꺼졌다.
    # - 다 올린 뒤: 무시한다. 자식이 먼저 죽으면 처리 중이던 요청이 500이 되고 traceback이 찍혔다 — 부모(uvicorn)가 받아 정리하고
    #   자식은 close()가 끝낸다. 부모가 갑자기 죽으면 파이프가 닫혀 recv에서 빠져나오고, 분석 중이면 _exit_with_parent가 끝낸다.
    signal.signal(signal.SIGINT, _quit_now)
    _exit_with_parent()
    try:
        ready = ("ready", load() if load else None)
    except Exception as e:
        traceback.print_exc()  # 모델 로드 실패 — 사용자 입력이 없는 단계라 전체를 찍는다
        ready = ("failed", where(e))
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        conn.send(ready)
    except OSError:
        return
    if ready[0] != "ready":
        return
    while True:
        try:
            req = conn.recv()
        except (EOFError, OSError):
            return
        try:
            out = ("ok", handle(req))
        except Exception as e:
            out = ("error", where(e))   # 메시지·traceback은 내보내지 않는다(OCR 글자가 섞인다) — 콘솔에도 찍지 않는다
        try:
            conn.send(out)
        except OSError:   # 부모가 이미 이 프로세스를 버렸다(시간 초과·종료)
            return


class Worker:
    """`load()`를 한 번 돌린 자식 프로세스에 `handle(req)`를 한 건씩 맡긴다. 한 번에 한 건(잠금)."""

    poll_s = 0.5   # 차례를 기다리며 요청이 끊겼는지 보는 간격

    def __init__(self, load: Callable[[], Any] | None, handle: Callable[[Any], Any], timeout_s: float,
                 startup_s: float = 300.0):
        self._load, self._handle = load, handle
        self.timeout_s, self.startup_s = timeout_s, startup_s
        self._ctx = mp.get_context("spawn")  # 운영체제에 상관없이 같은 방식 — 모델은 자식만 올린다
        self._lock = threading.Lock()
        self._proc = self._conn = None
        self._ready = self._closed = False
        self.info: Any = None
        self.restarts = 0

    def start(self) -> Any:
        """프로세스를 띄우고 `load()`가 끝날 때까지 기다린다. `load()`가 돌려준 값을 돌려준다.
        기다리는 중에 Ctrl+C·종료 신호가 오면 WorkerCrashed("stopped") — 띄운 프로세스는 죽인다. 터미널의 Ctrl+C로 자식이 먼저
        끝나도 "stopped"다(예전에는 "exited"라 작업 프로세스가 죽은 것처럼 읽혔다)."""
        with self._lock, _stop_on_signals():
            reason = self._abort_reason(startup=True)
            if reason:
                raise WorkerCrashed(reason)
            self._spawn()
            try:
                self._await_ready()
            except BaseException:
                self._kill()
                raise
        return self.info

    def alive(self) -> bool:
        """작업 프로세스가 살아 있는가(모델을 올리는 중 포함). 잠금 없이 본다 — /health가 앞 분석을 기다리지 않게."""
        proc = self._proc
        return proc is not None and proc.is_alive()

    def call(self, req: Any, cancelled: Callable[[], bool] | None = None) -> Any:
        """제한 시간은 잠금을 얻은 뒤부터 잰다(앞 요청을 기다린 시간은 세지 않는다).

        cancelled: 차례를 기다리는 동안 `poll_s`마다, 잠금을 쥐기 전에 부른다(모듈 설명의 잠금 규칙). True면 돌리지 않고
        WorkerCancelled — 브라우저가 떠난 요청이 뒤 요청의 줄을 막지 않게. 이미 돌고 있는 분석은 끊지 않는다(죽이면 모델을 다시
        올리느라 다음 요청이 더 늦다). 서버가 끝나는 중이면(request_stop) 죽은 작업 프로세스를 새로 띄우지 않고 WorkerCrashed —
        예전에는 종료를 기다리는 대기열이 요청마다 모델을 다시 올렸다. 강제 종료(request_stop(force=True))면 돌던 분석도, 줄 선
        요청도 WorkerCrashed("stopped")."""
        self._acquire(cancelled)
        try:
            # 서버가 끝났다(close)·강제 종료다 — 줄 서 있던 요청도 돌리지 않고 새 프로세스도 띄우지 않는다
            # (종료 중에 대기열이 하나씩 다시 띄웠다, 강제 종료가 줄 선 분석을 다 돌린 뒤에야 끝났다)
            reason = self._abort_reason(startup=False)
            if reason:
                raise WorkerCrashed(reason)
            try:
                if self._proc is not None and not self.alive():
                    # 쉬는 동안 죽었다(메모리가 모자라 운영체제가 죽였거나 누가 kill) — 아래에서 보내기 전에 새로 띄운다.
                    # 시간 초과 뒤 미리 띄워 둔(아직 준비 전인) 프로세스도 같다 — 예전에는 이 요청이 그대로 500이었다
                    self._kill()
                if self._proc is None:
                    reason = self._abort_reason(startup=True)
                    if reason:
                        raise WorkerCrashed(reason)
                    self._spawn()   # 못 띄우면 WorkerCrashed — 프로세스 없이 남고 다음 요청이 다시 띄운다
                    self.restarts += 1
                if not self._ready:
                    self._await_ready()
                try:
                    self._conn.send(req)
                except OSError:
                    raise WorkerCrashed("exited") from None
                tag, value = self._recv(self.timeout_s)
            except (WorkerTimeout, WorkerCrashed):
                self._kill()
                self._try_spawn()  # 다음 요청이 덜 기다리게 지금 띄워 둔다 — 모델 로드는 자식이 한다
                raise
        finally:
            self._lock.release()
        if tag != "ok":
            raise WorkerCrashed(value)  # 처리 중 예외 — 프로세스는 살아 있고 다음 요청을 받는다
        return value

    def close(self) -> None:
        """작업 프로세스를 끝낸다. 그 뒤의 call()은 새로 띄우지 않고 WorkerCrashed("closed").
        돌던 분석이 있으면 잠금을 기다리기 전에 자식부터 죽인다 — 그 분석은 받을 쪽이 없다(종료 중이다). 잠금을 쥔 쪽은 자식이
        죽은 것을 바로, 기동을 기다리는 중이면 STOP_POLL_S 안에 알고 잠금을 놓는다. 이벤트 루프에서 부르지 않는다(잠금 규칙)."""
        self._closed = True
        proc = self._proc   # 잠금 없이 본다 — 쥔 쪽이 바꾸는 중이어도 죽일 프로세스 하나를 고를 뿐이다
        if proc is not None:
            with contextlib.suppress(Exception):
                proc.kill()
        with self._lock:
            self._kill()

    def _acquire(self, cancelled: Callable[[], bool] | None) -> None:
        """잠금을 얻는다. cancelled가 있으면 잠금을 쥐기 전에 묻고, 기다리는 동안 poll_s마다 다시 묻는다 — 묻는 일은 이벤트
        루프를 기다린다. 예전에는 잠금을 얻은 뒤에도 물어서, 잠금을 기다리는 종료 처리(close)와 서로 기다리며 멈췄다."""
        if cancelled is None:
            self._lock.acquire()
            return
        while True:
            if cancelled():
                raise WorkerCancelled()
            if self._lock.acquire(timeout=self.poll_s):
                return

    def _spawn(self) -> None:
        """새 작업 프로세스. 운영체제가 못 만들어 주면(프로세스 수·파일 디스크립터·메모리 한도) WorkerCrashed로 알리고 아무것도
        남기지 않는다 — 예전에는 시작하지 못한 프로세스를 쥔 채 남아, 서버를 다시 켤 때까지 모든 요청이 실패하고 close()도 죽었다."""
        try:
            parent, child = self._ctx.Pipe()
        except OSError as e:   # 파일 디스크립터가 바닥났다(EMFILE) — 그냥 두면 JSON이 아닌 500과 traceback이 나갔다
            raise WorkerCrashed(f"spawn {type(e).__name__}") from None
        proc = self._ctx.Process(target=_loop, args=(child, self._load, self._handle), daemon=True)
        try:
            proc.start()
        except OSError as e:
            parent.close()
            raise WorkerCrashed(f"spawn {type(e).__name__}") from None
        finally:
            child.close()
        self._proc, self._conn, self._ready = proc, parent, False

    def _try_spawn(self) -> None:
        if self._abort_reason(startup=True):
            return   # 서버가 끝나는 중이다 — 새로 띄우지 않는다
        try:
            self._spawn()
        except WorkerCrashed:
            return   # 지금은 못 띄웠다 — 다음 요청이 다시 띄운다
        self.restarts += 1

    def _abort_reason(self, startup: bool) -> str | None:
        """기다리기를 그만둘 까닭. closed: close()가 불렸다. stopped: 강제 종료다(request_stop(force=True), 또는 메인 스레드가
        끝났다), 또는 기동 중(startup)이고 서버가 끝나는 중이다(request_stop) — 분석 중이면 request_stop만으로는 그만두지 않는다
        (정상 종료는 받은 요청에 답한다)."""
        if self._closed:
            return "closed"
        if _force.is_set() or _server_gone() or (startup and _stop.is_set()):
            return "stopped"
        return None

    def _await_ready(self) -> None:
        """`load()`가 끝나기를 기다린다. 서버가 끝나는 중이면(request_stop·close·강제 종료) 더 기다리지 않는다."""
        tag, value = self._recv(self.startup_s, startup=True)
        if tag != "ready":
            raise WorkerCrashed(value)
        self.info, self._ready = value, True

    def _recv(self, limit_s: float, startup: bool = False) -> tuple[str, Any]:
        """자식이 보낸 것 하나. STOP_POLL_S씩 나눠 기다린다: 시간이 다 되면 WorkerTimeout, 그만둘 까닭(_abort_reason)이 생기거나
        자식이 아무것도 보내지 않고 끝났으면 WorkerCrashed. 파이프가 닫히기만 기다리지 않고 프로세스가 끝났는지도 본다 — Windows는
        자식이 파이프 끝을 넘겨받기 전에 죽으면(기동 중 import 실패, 가드 없는 실행 스크립트) 그 끝의 사본이 서버 쪽에 남아 파이프가
        닫히지 않는다. 예전에는 기동 제한(300초)을 다 기다렸다."""
        deadline = time.monotonic() + limit_s
        while True:
            reason = self._abort_reason(startup)
            if reason:
                raise WorkerCrashed(reason)
            left = deadline - time.monotonic()
            if left <= 0:
                raise WorkerTimeout()
            try:
                ready = _wait([self._conn, self._proc.sentinel], min(left, STOP_POLL_S))
            except InterruptedError:
                # Windows: 메인 스레드의 기다림(WaitForMultipleObjects)은 Ctrl+C가 깨우면 처리기를 돌린 뒤 이 예외를 낸다(POSIX는
                # 다시 기다린다). 예전에는 '파이프가 닫혔다'로 읽고 제한 없는 recv에 들어가, 자식이 파이프 끝을 넘겨받기 전에 죽었으면
                # 두 번째 Ctrl+C까지 기동이 멈췄다 — 그만둘 까닭(처리기가 이미 표시했다)부터 다시 본다
                continue
            except OSError:   # 기다릴 수 없다(파이프가 망가졌다) — 제한 없이 막히는 recv로 가지 않는다
                raise WorkerCrashed(self._abort_reason(startup) or "exited") from None
            if self._conn in ready:
                break
            if self._proc.sentinel in ready:   # 아무것도 보내지 않고 끝났다
                raise WorkerCrashed(self._abort_reason(startup) or "exited")
        try:
            return self._conn.recv()
        except (EOFError, OSError):
            raise WorkerCrashed(self._abort_reason(startup) or "exited") from None

    def _kill(self) -> None:
        if self._proc is not None:
            self._proc.kill()
            self._proc.join(5)
        if self._conn is not None:
            self._conn.close()
        self._proc = self._conn = None
        self._ready = False
