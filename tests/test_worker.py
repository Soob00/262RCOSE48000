"""시간 제한 작업 프로세스: 제한을 넘기면 죽이고 새로 띄운다. 표준 라이브러리 함수만 맡겨 모델 없이 돈다."""
import functools
import multiprocessing as mp
import os
import signal
import subprocess
import sys
import textwrap
import threading
import time
from multiprocessing.context import SpawnProcess
from pathlib import Path

import pytest

import server_stub
from pixelclean.server import worker as worker_module
from pixelclean.server.worker import Worker, WorkerCancelled, WorkerCrashed, WorkerTimeout

ROOT = Path(__file__).resolve().parents[1]


def _slow_load():
    """모델 로드 흉내(자식이 import해 부른다 — 모듈 맨 위에 둔다)."""
    time.sleep(30)


@pytest.fixture(autouse=True)
def _hang_guard_and_stop_flag(pytestconfig):
    """멈춘 테스트는 traceback을 찍고 끝낸다(server_stub.hang_guard). 서버 종료 표시(request_stop)는 테스트마다 지운다."""
    with server_stub.hang_guard(pytestconfig):
        yield
    worker_module._stop.clear()
    worker_module._force.clear()


class _OwnedLock:
    """threading.Lock에 쥔 스레드를 더한 것 — Worker가 쓰는 만큼만(acquire·release·with·locked)."""

    def __init__(self):
        self._lock, self.owner = threading.Lock(), None

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        got = self._lock.acquire(blocking, timeout)
        if got:
            self.owner = threading.get_ident()
        return got

    def release(self) -> None:
        self.owner = None
        self._lock.release()

    def locked(self) -> bool:
        return self._lock.locked()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()


@pytest.fixture()
def worker(request):
    made = []

    def make(load, handle, timeout_s):
        made.append(Worker(load, handle, timeout_s, startup_s=60))
        return made[-1]

    yield make
    for w in made:
        if w._lock.acquire(timeout=10):   # 잠금이 샌 회귀면 close()가 영영 기다린다 — 10초 뒤 그대로 정리한다
            w._lock.release()
        else:
            w._lock = threading.Lock()
        w.close()


def test_runs_in_another_process_and_returns_the_result(worker):
    w = worker(os.getpid, abs, 30)
    assert w.start() != os.getpid()   # load()가 돌려준 값 = 자식의 pid
    assert w.call(-3) == 3 and w.restarts == 0


def test_timeout_kills_the_worker_and_the_next_request_still_works(worker):
    w = worker(os.getpid, time.sleep, 1.0)
    first = w.start()
    stuck = w._proc
    t0 = time.perf_counter()
    with pytest.raises(WorkerTimeout):
        w.call(60)                    # 60초짜리 일 — 1초에서 끊긴다
    assert time.perf_counter() - t0 < 10
    assert not stuck.is_alive()       # 멈춘 프로세스는 죽였다(남아서 CPU를 쓰지 않는다)
    assert w.call(0) is None          # 새 프로세스가 받는다
    assert w.restarts == 1 and w.info != first


def test_an_exception_reports_its_kind_without_the_input(worker, capfd):
    """부모에는 예외 종류·위치만 간다. 자식도 콘솔(stderr)에 메시지·traceback을 찍지 않는다 — 예외 메시지에 입력 글자가 섞인다."""
    w = worker(os.getpid, int, 30)
    pid = w.start()
    with pytest.raises(WorkerCrashed) as e:
        w.call("FAKE-SECRET-TEXT")
    assert "ValueError" in str(e.value) and "FAKE-SECRET-TEXT" not in str(e.value)
    assert w.call("7") == 7 and w.info == pid and w.restarts == 0   # 프로세스는 그대로
    out, err = capfd.readouterr()
    assert "FAKE-SECRET-TEXT" not in out + err and "Traceback" not in err


def test_a_worker_that_died_is_replaced(worker):
    w = worker(os.getpid, os._exit, 30)
    w.start()
    with pytest.raises(WorkerCrashed):
        w.call(1)                     # 자식이 스스로 끝난다
    assert w.restarts == 1


def _wait_dead(w: Worker) -> None:
    deadline = time.monotonic() + 10
    while w.alive() and time.monotonic() < deadline:
        time.sleep(0.05)


def test_a_worker_that_died_while_idle_is_replaced_before_the_next_request(worker):
    """쉬는 동안 죽은 작업 프로세스(메모리 부족으로 운영체제가 죽이는 등) — 예전에는 다음 요청이 그대로 500이었다."""
    w = worker(os.getpid, abs, 30)
    pid = w.start()
    os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    _wait_dead(w)
    assert not w.alive()
    assert w.call(-4) == 4
    assert w.restarts == 1 and w.alive() and w.info != pid


def test_a_replacement_that_died_before_its_first_request_is_replaced_again(worker):
    """시간 초과 뒤 미리 띄워 둔(아직 준비 확인 전인) 프로세스가 다음 요청 전에 죽어도 그 요청은 새 프로세스가 받는다 — 예전에는
    죽은 줄 모르고 보내 500이었다."""
    w = worker(os.getpid, time.sleep, 1.0)
    w.start()
    with pytest.raises(WorkerTimeout):
        w.call(60)
    spare = w._proc
    assert spare is not None and not w._ready
    os.kill(spare.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    spare.join(10)
    assert w.call(0) is None and w.restarts == 2 and w._proc is not spare


def test_close_ends_the_worker_and_later_requests_do_not_start_a_new_one(worker):
    """종료(close) 뒤에 온 요청은 프로세스를 다시 띄우지 않는다 — 종료 중에 대기열이 하나씩 모델을 다시 올렸다."""
    w = worker(os.getpid, abs, 30)
    w.start()
    proc = w._proc
    w.close()
    assert not proc.is_alive()
    with pytest.raises(WorkerCrashed, match="closed"):
        w.call(-1)
    assert w._proc is None and w.restarts == 0


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 신호로 확인한다")
def test_ctrl_c_is_left_to_the_server(worker):
    """터미널의 Ctrl+C는 프로세스 묶음 전체에 간다. 작업 프로세스는 무시하고, 정리는 서버가 close()로 한다."""
    w = worker(os.getpid, abs, 30)
    pid = w.start()
    os.kill(pid, signal.SIGINT)
    time.sleep(0.5)
    assert w.alive() and w.call(-2) == 2 and w.restarts == 0


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 신호로 확인한다")
def test_ctrl_c_while_the_models_load_stops_startup_at_once(worker):
    """기동 중(모델 로드)의 Ctrl+C는 로드가 끝날 때까지 기다리지 않는다 — 첫 실행이면 OCR 모델 다운로드까지 기다렸다."""
    w = worker(_slow_load, abs, 30)
    failed = []

    def start():
        try:
            w.start()
        except WorkerCrashed as e:
            failed.append(e)
    t = threading.Thread(target=start)
    t.start()
    deadline = time.monotonic() + 10
    while w._proc is None and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(2)                       # 자식이 load()에 들어갈 때까지
    t0 = time.perf_counter()
    os.kill(w._proc.pid, signal.SIGINT)
    t.join(10)
    assert not t.is_alive() and failed and time.perf_counter() - t0 < 5


def test_a_server_shutdown_while_the_models_load_stops_startup(worker):
    """서버가 끝나는 중이면(request_stop — 실행기·신호 처리기가 부른다) 모델 로드를 기다리지 않고, 띄운 자식은 죽인다.
    자식이 아직 없을 때 온 Ctrl+C나 서버 PID에만 보낸 종료 신호는 자식에 닿지 않는다 — 예전에는 로드가 끝날 때까지 기다렸다."""
    w = worker(_slow_load, abs, 30)
    failed = []

    def start():
        try:
            w.start()
        except WorkerCrashed as e:
            failed.append(str(e))
    t = threading.Thread(target=start)
    t.start()
    deadline = time.monotonic() + 10
    while w._proc is None and time.monotonic() < deadline:
        time.sleep(0.05)
    child = w._proc
    t0 = time.perf_counter()
    worker_module.request_stop()
    t.join(10)
    assert not t.is_alive() and failed == ["stopped"] and time.perf_counter() - t0 < 2
    assert not child.is_alive() and w._proc is None
    with pytest.raises(WorkerCrashed, match="stopped"):   # 끝나는 중에는 새로 띄우지도 않는다
        worker(os.getpid, abs, 30).start()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 신호로 확인한다")
def test_a_stop_signal_to_the_server_process_reaches_the_startup_wait():
    """서버 PID에만 보낸 종료 신호: 기동을 기다리던 서버(메인 스레드)가 원래 처리기(uvicorn의 것)도 부르고 바로 멈춘다.
    잇는 처리기는 기다리는 동안만 걸고 끝나면 되돌린다."""
    got = []

    def uvicorn_like(signum, frame):
        got.append(signum)
    previous = signal.signal(signal.SIGTERM, uvicorn_like)
    w = Worker(_slow_load, abs, 30, startup_s=20)
    timer = threading.Timer(1.0, os.kill, (os.getpid(), signal.SIGTERM))
    try:
        timer.start()
        t0 = time.perf_counter()
        with pytest.raises(WorkerCrashed, match="stopped"):
            w.start()
        assert time.perf_counter() - t0 < 5 and got == [signal.SIGTERM] and w._proc is None
        assert signal.getsignal(signal.SIGTERM) is uvicorn_like
    finally:
        # start()가 신호 전에 실패하는 회귀면 신호가 기본 처리기로 돌아간 뒤에 날아가 pytest 전체가 죽었다(보고도 없이) — 거둔다
        timer.cancel()
        timer.join()
        signal.signal(signal.SIGTERM, previous)
        w.close()


def _exists(pid: int) -> bool:
    """프로세스가 아직 있는가. 끝났지만 거둬지지 않은 좀비(남겨진 자식을 거두는 init이 없는 컨테이너)는 없는 것으로 본다."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):   # ps가 없다 — 있다고 본다
        return True
    return bool(state.strip()) and not state.strip().startswith("Z")


@pytest.mark.skipif(sys.platform == "win32", reason="kill -9와 남겨진 자식은 POSIX로 확인한다(Windows에서 os.kill(pid, 0)은 죽인다)")
def test_the_worker_ends_when_the_server_process_is_killed():
    """서버가 kill -9·강제 종료로 사라지면 작업 프로세스도 끝난다 — 예전에는 주인 없이 남아 맡은 분석(멈춘 분석이면 영영)을
    돌며 CPU를 썼다. 모델을 올리는 중(load)에 죽여 본다."""
    code = textwrap.dedent('''
        import functools, time
        from pixelclean.server.worker import Worker
        w = Worker(functools.partial(time.sleep, 60), abs, 30, startup_s=120)
        w._spawn()
        print(w._proc.pid, flush=True)
        time.sleep(120)
    ''')
    server = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    child = None
    try:
        child = int(server.stdout.readline())
        time.sleep(1.0)                  # 자식이 load()에 들어갈 때까지
        assert _exists(child)
        server.kill()
        server.wait(10)
        deadline = time.monotonic() + 10
        while _exists(child) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not _exists(child)
    finally:
        server.kill()
        server.wait(10)
        if child is not None and _exists(child):
            os.kill(child, signal.SIGKILL)


def test_a_failed_spawn_leaves_the_worker_usable(worker, monkeypatch):
    """운영체제가 프로세스를 못 만들어 줘도(EAGAIN·ENOMEM) 그 요청만 실패한다 — 예전에는 서버를 다시 켤 때까지 모든 요청이
    실패하고 close()도 죽었다."""
    w = worker(os.getpid, abs, 30)
    pid = w.start()
    os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    _wait_dead(w)
    real, failures = SpawnProcess.start, []

    def flaky(self):
        if len(failures) < 2:            # 보내기 전 재기동과 그 직후 재시도, 둘 다 실패
            failures.append(1)
            raise BlockingIOError(11, "Resource temporarily unavailable")
        return real(self)
    monkeypatch.setattr(SpawnProcess, "start", flaky)
    with pytest.raises(WorkerCrashed, match="spawn"):
        w.call(-1)
    assert not w.alive() and not w._lock.locked()
    assert w.call(-6) == 6 and w.restarts == 1   # 다음 요청이 새로 띄운다
    w.close()


def test_running_out_of_file_descriptors_is_a_clean_failure(worker, monkeypatch):
    """파이프를 못 만들면(EMFILE) 그 요청만 WorkerCrashed(→ JSON 500) — 예전에는 OSError가 그대로 올라가 traceback과
    JSON이 아닌 500이 나갔다. 다음 요청이 다시 띄운다."""
    w = worker(os.getpid, abs, 30)
    pid = w.start()
    os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    _wait_dead(w)
    context = type(w._ctx)
    real, failures = context.Pipe, []

    def no_fds(self, *a, **k):
        if len(failures) < 2:            # 보내기 전 재기동과 그 직후 재시도, 둘 다 실패
            failures.append(1)
            raise OSError(24, "Too many open files")
        return real(self, *a, **k)
    monkeypatch.setattr(context, "Pipe", no_fds)
    with pytest.raises(WorkerCrashed, match="spawn OSError"):
        w.call(-1)
    assert w._proc is None and not w._lock.locked()
    assert w.call(-5) == 5 and w.restarts == 1


def test_a_cancel_check_that_raises_does_not_keep_the_lock(worker):
    w = worker(os.getpid, abs, 30)
    w.start()

    def broken() -> bool:
        raise RuntimeError("이벤트 루프가 닫혔다")
    with pytest.raises(RuntimeError):
        w.call(-1, cancelled=broken)
    leaked = w._lock.locked()
    if leaked:
        w._lock.release()   # 회귀면 여기서 실패로 끝낸다 — 그대로 두면 정리(close)가 영영 기다린다
    assert not leaked and w.call(-2) == 2


def test_a_client_that_left_before_its_turn_is_skipped(worker):
    """줄이 비어 있어도 잠금을 쥐기 전에 한 번 묻는다 — 이미 끊긴 요청은 돌리지 않는다."""
    w = worker(os.getpid, abs, 30)
    w.start()
    with pytest.raises(WorkerCancelled):
        w.call(-9, cancelled=lambda: True)
    assert not w._lock.locked() and w.call(-3) == 3


def test_a_request_never_asks_the_event_loop_while_holding_the_lock(worker):
    """요청이 끊겼는지 묻는 일(cancelled)은 이벤트 루프를 기다린다. 잠금을 쥔 채 물으면, 잠금을 기다리는 종료 처리(close)와
    서로 기다리며 서버가 멈췄다(남은 Ctrl+C·SIGTERM도 듣지 않았다 — 고치기 전에는 8번 중 7번 재현). 묻기는 잠금을 쥐기 전에만 한다."""
    w = worker(os.getpid, time.sleep, 30)
    w.poll_s = 0.05
    w.start()
    w._lock = lock = _OwnedLock()
    holding = []

    def check() -> bool:
        holding.append(lock.owner == threading.get_ident())
        return False
    busy = threading.Thread(target=w.call, args=(1.0,))
    busy.start()
    deadline = time.monotonic() + 10    # 앞 요청이 잠금을 쥘 때까지 — 정한 시간만 자면 느린 CI에서 앞지를 수 있다
    while not lock.locked() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert lock.locked()                # 앞 요청이 잠금을 쥐고 있다 — 기다리며 여러 번 묻는다
    assert w.call(0, cancelled=check) is None
    busy.join(10)
    assert len(holding) > 1 and not any(holding)


def test_close_ends_a_running_analysis_without_waiting_for_it(worker):
    """종료 처리(close)는 돌던 분석을 기다리지 않는다 — 받을 쪽이 없다. 잠금을 기다리기 전에 자식부터 죽여 그 분석이 바로
    끝나고(WorkerCrashed("closed")), 새로 띄우지 않는다."""
    w = worker(os.getpid, time.sleep, 30)
    w.start()
    failed = []

    def run() -> None:
        try:
            w.call(20)
        except WorkerCrashed as e:
            failed.append(str(e))
    busy = threading.Thread(target=run)
    busy.start()
    time.sleep(0.5)                     # 분석이 자식에서 도는 중
    t0 = time.perf_counter()
    w.close()
    took = time.perf_counter() - t0
    busy.join(10)
    assert took < 5 and failed == ["closed"] and w._proc is None and w.restarts == 0


def test_close_kills_the_child_before_waiting_for_the_lock(worker):
    """close()는 잠금을 기다리기 전에 자식부터 죽인다 — 잠금을 쥔 쪽이 STOP_POLL_S마다 돌아보지 않는 곳(가득 찬 파이프에
    보내기처럼 자식이 끝나야 풀리는 기다림)에 막혀 있어도 종료가 그쪽을 기다리며 멈추지 않는다."""
    w = worker(os.getpid, abs, 30)
    w.start()
    proc, holding = w._proc, threading.Event()

    def blocked_on_the_child() -> None:   # 잠금을 쥐고, 자식이 끝나야 풀리는 일을 기다린다
        with w._lock:
            holding.set()
            proc.join(10)
    held = threading.Thread(target=blocked_on_the_child)
    held.start()
    assert holding.wait(5)
    t0 = time.perf_counter()
    w.close()
    took = time.perf_counter() - t0
    held.join(15)
    assert took < 5 and not proc.is_alive() and w._proc is None


def test_no_new_worker_is_started_once_the_server_is_stopping(worker):
    """서버가 끝나는 중이면(request_stop) 죽은 작업 프로세스를 새로 띄우지 않는다 — 예전에는 종료를 기다리는 대기열이 요청마다
    프로세스를 둘씩 띄우고(하나는 죽이고 하나는 모델을 올리는 채로 남기고) 500을 냈다. 살아 있는 작업 프로세스는 받은 요청을
    끝까지 처리한다(정상 종료)."""
    w = worker(os.getpid, time.sleep, 3.0)   # 0.2초 분석에 넉넉한 제한 — 느린 CI에서도 첫 요청은 시간 안에 끝난다
    w.start()
    worker_module.request_stop()
    assert w.call(0.2) is None          # 살아 있으면 그대로 받는다
    with pytest.raises(WorkerTimeout):
        w.call(60)                      # 시간 초과 — 죽이고, 새로 띄우지 않는다
    assert w._proc is None and w.restarts == 0
    with pytest.raises(WorkerCrashed, match="stopped"):
        w.call(0)                       # 작업 프로세스가 없다 — 띄우지 않고 실패
    assert w._proc is None and w.restarts == 0


def test_a_forced_quit_drops_the_running_analysis_and_the_queue(worker):
    """강제 종료(끄는 중의 두 번째 Ctrl+C — 실행기가 request_stop(force=True)로 알린다): 돌던 분석은 STOP_POLL_S 안에 버리고
    (자식을 죽이고 새로 띄우지 않는다) 줄 선 요청은 돌리지 않는다. asyncio 루프의 uvicorn(Windows — uvloop이 없다)은 강제
    종료여도 열린 연결이 다 닫히기를 기다려 메인 스레드가 끝나지 않는다 — 예전에는 돌던 분석과 줄 선 분석이 차례로 다 끝나야
    (하나에 제한 시간까지) 서버가 끝났다."""
    w = worker(os.getpid, time.sleep, 60)
    w.poll_s = 0.05
    w.start()
    child, ended = w._proc, []

    def analysis():
        try:
            w.call(30)
        except WorkerCrashed as e:
            ended.append(str(e))
    # 데몬 스레드: 회귀로 이 테스트가 실패하면 남은 스레드를 파이썬이 끝날 때 기다리지 않는다(fixture가 잠금을 바꿔 끼우면 영영 돈다)
    threads = [threading.Thread(target=analysis, daemon=True) for _ in range(3)]
    for t in threads:
        t.start()
    time.sleep(0.5)                     # 하나는 자식에서 돌고, 둘은 차례를 기다린다
    t0 = time.perf_counter()
    worker_module.request_stop(force=True)
    for t in threads:
        t.join(10)
    assert time.perf_counter() - t0 < 3 and ended == ["stopped"] * 3
    assert not child.is_alive() and w._proc is None and w.restarts == 0


def test_after_a_forced_quit_a_queued_request_is_not_sent_to_the_worker(worker):
    """강제 종료 뒤 차례가 온 요청은 작업 프로세스에 보내지도 않는다 — 쉬고 있던 작업 프로세스는 그대로 둔다(끝날 때 정리된다).
    보낸 뒤에 그만두면 자식이 그 분석을 시작했다가 죽었다."""
    w = worker(os.getpid, time.sleep, 60)
    w.start()
    child, ended = w._proc, []

    def queued():
        try:
            w.call(30)
            ended.append("ran")
        except WorkerCrashed as e:
            ended.append(str(e))
    w._lock.acquire()                   # 앞 요청이 잠금을 쥐고 있다(그 분석은 막 끝났다)
    t = threading.Thread(target=queued, daemon=True)
    t.start()
    time.sleep(0.3)                     # 차례를 기다린다
    worker_module.request_stop(force=True)
    w._lock.release()
    t.join(10)
    assert ended == ["stopped"] and child.is_alive() and w._proc is child and w.restarts == 0


def test_ctrl_c_waking_the_startup_wait_stops_startup(worker, monkeypatch):
    """Windows: 메인 스레드의 기다림(WaitForMultipleObjects)은 Ctrl+C가 깨우면 처리기를 돌린 뒤 InterruptedError를 낸다. 예전에는
    그것을 '파이프가 닫혔다'로 읽고 제한 없는 recv에 들어가 모델 로드가 끝날 때까지(자식이 파이프 끝을 넘겨받기 전에 죽었으면
    두 번째 Ctrl+C까지) 기다렸다. 그만둘 까닭(처리기가 이미 표시했다)부터 다시 본다."""
    real, woken = worker_module._wait, []

    def interrupted(objects, timeout=None):
        woken.append(1)
        if len(woken) == 1:
            raise InterruptedError             # 깨기만 했다(다른 신호) — 자식이 죽은 것이 아니다, 계속 기다린다
        if len(woken) == 2:
            worker_module.request_stop()       # Ctrl+C 처리기가 한 일
            raise InterruptedError
        return real(objects, timeout)
    monkeypatch.setattr(worker_module, "_wait", interrupted)
    w = worker(_slow_load, abs, 30)
    t0 = time.perf_counter()
    with pytest.raises(WorkerCrashed, match="stopped"):
        w.start()
    assert time.perf_counter() - t0 < 5 and len(woken) == 2 and w._proc is None


def test_a_forced_quit_does_not_wait_for_the_analysis_that_is_running():
    """두 번째 Ctrl+C(강제 종료)면 uvicorn은 정리(close)를 건너뛰고 메인 스레드를 끝낸다. 파이썬은 분석을 기다리는 스레드풀
    스레드(비데몬)를 기다린다 — 예전에는 그 분석이 끝나거나 제한 시간(30초)이 지날 때까지 프로세스가 남았고, 시간 초과면 끝나는
    중에 작업 프로세스를 새로 띄웠다. 메인 스레드가 끝나면 그 분석은 받을 쪽이 없다 — 자식을 죽이고 바로 끝난다."""
    code = textwrap.dedent('''
        import os, threading, time
        from pixelclean.server.worker import Worker, WorkerCrashed
        w = Worker(os.getpid, time.sleep, 60, startup_s=60)
        print(w.start(), flush=True)

        def analysis():   # 스레드풀의 요청 스레드처럼 비데몬
            try:
                w.call(45)
            except WorkerCrashed as e:
                print("ended", e, "restarts", w.restarts, flush=True)
        threading.Thread(target=analysis).start()
        time.sleep(1.0)   # 분석이 자식에서 도는 중에 메인 스레드가 끝난다
    ''')
    t0 = time.perf_counter()
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    took = time.perf_counter() - t0
    assert out.returncode == 0 and "ended stopped restarts 0" in out.stdout, out.stdout + out.stderr[-2000:]
    assert took < 20                    # 예전에는 분석(45초)이 끝날 때까지
    if sys.platform != "win32":         # Windows의 os.kill(pid, 0)은 프로세스를 죽인다
        assert not _exists(int(out.stdout.split()[0]))


@pytest.mark.skipif(sys.platform == "win32", reason="Windows의 파이프 사본을 POSIX의 dup으로 흉내 낸다")
def test_a_child_that_dies_before_taking_over_its_pipe_end_is_noticed(monkeypatch):
    """Windows는 자식 쪽 파이프 끝의 사본을 서버가 쥐고 있다가 자식이 넘겨받는다. 그 전에 자식이 죽으면(기동 중 import 실패,
    가드 없는 실행 스크립트) 파이프가 닫히지 않는다 — 예전에는 기동 제한(300초)을 다 기다렸다. 프로세스가 끝난 것도 본다."""
    context = type(mp.get_context("spawn"))
    real, copies = context.Pipe, []

    def pipe_with_a_copy(self, *a, **k):
        parent, child = real(self, *a, **k)
        copies.append(os.dup(child.fileno()))   # 서버 쪽에 남은 자식 끝의 사본
        return parent, child
    monkeypatch.setattr(context, "Pipe", pipe_with_a_copy)
    w = Worker(functools.partial(os._exit, 3), abs, 30, startup_s=30)   # 자식이 바로 죽는다
    try:
        t0 = time.perf_counter()
        with pytest.raises(WorkerCrashed, match="exited"):
            w.start()
        assert time.perf_counter() - t0 < 10 and copies
    finally:
        for fd in copies:
            os.close(fd)
        w.close()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 프로세스 묶음 신호로 확인한다")
def test_ctrl_c_in_the_terminal_during_startup_reports_stopped():
    """터미널의 Ctrl+C는 프로세스 묶음 전체에 간다 — 자식이 먼저 끝나 파이프가 닫혀도, 서버도 멈추라는 신호를 받았으니
    "stopped"다. 예전에는 대개 "exited"라 기동 실패 traceback이 작업 프로세스가 죽은 것처럼 읽혔다(고치기 전에는 5번 중 4번)."""
    code = textwrap.dedent('''
        import functools, os, signal, threading, time
        from pixelclean.server.worker import Worker, WorkerCrashed
        signal.signal(signal.SIGINT, lambda signum, frame: None)   # uvicorn처럼 파이썬 처리기가 걸려 있다
        w = Worker(functools.partial(time.sleep, 60), abs, 30, startup_s=60)
        threading.Timer(2.0, os.killpg, (os.getpgid(0), signal.SIGINT)).start()   # 자식이 모델을 올리는 중
        try:
            w.start()
        except WorkerCrashed as e:
            print("reason", e, flush=True)
    ''')
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60,
                         start_new_session=True)   # 이 테스트 프로세스(pytest)는 묶음 밖
    assert "reason stopped" in out.stdout, out.stdout + out.stderr[-2000:]


def test_the_child_ends_quietly_when_the_server_is_gone(monkeypatch):
    """부모가 먼저 떠나면(시간 초과로 버렸거나 종료) 자식은 답을 못 보내고 traceback 없이 끝난다."""
    monkeypatch.setattr(worker_module.signal, "signal", lambda *a: None)   # 테스트 프로세스의 Ctrl+C는 건드리지 않는다
    monkeypatch.setattr(worker_module, "_exit_with_parent", lambda: None)  # 부모 감시 스레드도 띄우지 않는다

    class Pipe:
        def __init__(self, fail_at: int):
            self.sent, self.fail_at, self.inbox = [], fail_at, [-7]

        def send(self, message):
            if len(self.sent) == self.fail_at:
                raise BrokenPipeError
            self.sent.append(message)

        def recv(self):
            if not self.inbox:
                raise EOFError
            return self.inbox.pop()
    worker_module._loop(Pipe(fail_at=0), None, abs)    # 준비됐다는 말부터 못 보낸다
    answered = Pipe(fail_at=1)
    worker_module._loop(answered, None, abs)           # 답을 못 보낸다
    assert answered.sent == [("ready", None)]


def test_a_request_whose_client_left_while_queued_is_skipped(worker):
    """차례를 기다리던 요청의 연결이 끊기면 돌리지 않는다 — 떠난 요청이 뒤 요청의 줄을 막지 않게."""
    w = worker(os.getpid, time.sleep, 30)
    w.poll_s = 0.05
    w.start()
    busy = threading.Thread(target=w.call, args=(1.0,))
    busy.start()
    time.sleep(0.2)                    # 앞 요청이 잠금을 잡고 1초짜리 일을 하는 중
    asked = []

    def gone() -> bool:
        asked.append(1)
        return True
    t0 = time.perf_counter()
    with pytest.raises(WorkerCancelled):
        w.call(5, cancelled=gone)      # 돌았다면 5초 넘게 걸린다
    took, still_busy = time.perf_counter() - t0, busy.is_alive()
    # 앞 요청이 끝나기 전에 빠졌다 — 차례가 온 뒤에야 빠지면 그동안 스레드풀 스레드를 쥐고 있었다
    assert took < 0.9 and asked and still_busy
    busy.join()
    assert w.call(0, cancelled=lambda: False) is None and w.restarts == 0
