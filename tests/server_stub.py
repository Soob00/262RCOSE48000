"""서버 테스트의 OCR 스텁(과 서버·작업 프로세스 테스트가 같이 쓰는 멈춤 감시). 작업 프로세스(spawn)도 이 모듈을 import한다 —
자식은 테스트의 monkeypatch를 물려받지 않아서 `load()`가 자식 쪽에서 스텁을 다시 끼운다. 값은 전부 가짜다 — 토큰은 Fakes가
만들고, 전화번호는 예전 서버 테스트에서 그대로 옮긴 예시 번호다(다른 테스트 파일도 같은 번호를 쓴다)."""
import contextlib
import faulthandler
import os
import sys
import time

from pixelclean.data.synth.fakes import Fakes
from pixelclean.schema import TextLine

_f = Fakes(7)
PAT, PHONE = _f.github_pat(), "010-5555-0199"
LINES = [f"export GITHUB_TOKEN={PAT}", f"담당자 연락처 {PHONE}"]
SLOW_S = 3.0


class StubOcr:
    name = "stub"

    def recognize(self, image) -> list[TextLine]:
        return [TextLine(text=t, box=(20, 20 + i * 30, len(t) * 10, 20)) for i, t in enumerate(LINES)]


class SlowOcr(StubOcr):
    """한 건에 SLOW_S초 걸리는 OCR. 기동 때 데우기(첫 호출)는 바로 끝난다."""

    def __init__(self):
        self.calls = 0

    def recognize(self, image) -> list[TextLine]:
        self.calls += 1
        if self.calls > 1:
            time.sleep(SLOW_S)
        return super().recognize(image)


def load() -> dict:
    """작업 프로세스 쪽 `_load` — 실제 OCR 대신 스텁을 올린다."""
    from pixelclean.server import app as server
    server.load_engine = lambda name="auto": StubOcr()
    return server._load()


def load_slow() -> dict:
    """`load`와 같고 OCR만 느리다."""
    from pixelclean.server import app as server
    ocr = SlowOcr()
    server.load_engine = lambda name="auto": ocr
    return server._load()


@contextlib.contextmanager
def hang_guard(config, seconds: float = 300.0):
    """멈춘 테스트는 모든 스레드의 traceback을 찍고 pytest를 끝낸다 — CI가 몇 시간 붙잡히지 않게(작업 프로세스·신호를 쓰는
    테스트가 멈추면 그렇다). traceback은 pytest가 출력을 잡기 전의 stderr로 찍는다: 그냥 sys.stderr면 잡힌 출력과 함께 사라져
    아무 말 없이 끝났다. `-o faulthandler_timeout=…`을 줬으면 그것에 맡긴다(faulthandler의 타이머는 하나뿐이다)."""
    try:
        theirs = float(config.getini("faulthandler_timeout") or 0)
    except ValueError:   # faulthandler 플러그인을 껐다(-p no:faulthandler)
        theirs = 0.0
    if theirs > 0:
        yield
        return
    # pytest 내부 API다 — 이름이 바뀐 pytest면 잡기를 끄지 않고 그대로 간다(traceback이 잡힌 출력에 묻힐 뿐, 테스트는 돈다)
    capture = config.pluginmanager.getplugin("capturemanager")
    disabled = getattr(capture, "global_and_fixture_disabled", None)
    with disabled() if disabled else contextlib.nullcontext():
        fd = os.dup(sys.stderr.fileno())   # 잡기를 잠시 끈 동안 — 진짜 stderr
    faulthandler.dump_traceback_later(seconds, exit=True, file=fd)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()
        os.close(fd)
