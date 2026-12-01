"""시간 제한 작업 프로세스: 제한을 넘기면 죽이고 새로 띄운다. 표준 라이브러리 함수만 맡겨 모델 없이 돈다."""
import os
import time

import pytest

from pixelclean.server.worker import Worker, WorkerCrashed, WorkerTimeout


@pytest.fixture()
def worker(request):
    made = []

    def make(load, handle, timeout_s):
        made.append(Worker(load, handle, timeout_s, startup_s=60))
        return made[-1]

    yield make
    for w in made:
        w.close()


def test_runs_in_another_process_and_returns_the_result(worker):
    w = worker(os.getpid, abs, 30)
    assert w.start() != os.getpid()   # load()가 돌려준 값 = 자식의 pid
    assert w.call(-3) == 3 and w.restarts == 0


def test_timeout_kills_the_worker_and_the_next_request_still_works(worker):
    w = worker(os.getpid, time.sleep, 1.0)
    first = w.start()
    t0 = time.perf_counter()
    with pytest.raises(WorkerTimeout):
        w.call(60)                    # 60초짜리 일 — 1초에서 끊긴다
    assert time.perf_counter() - t0 < 10
    assert w.call(0) is None          # 새 프로세스가 받는다
    assert w.restarts == 1 and w.info != first


def test_an_exception_reports_its_kind_without_the_input(worker):
    w = worker(os.getpid, int, 30)
    pid = w.start()
    with pytest.raises(WorkerCrashed) as e:
        w.call("FAKE-SECRET-TEXT")
    assert "ValueError" in str(e.value) and "FAKE-SECRET-TEXT" not in str(e.value)
    assert w.call("7") == 7 and w.info == pid and w.restarts == 0   # 프로세스는 그대로


def test_a_worker_that_died_is_replaced(worker):
    w = worker(os.getpid, os._exit, 30)
    w.start()
    with pytest.raises(WorkerCrashed):
        w.call(1)                     # 자식이 스스로 끝난다
    assert w.restarts == 1
