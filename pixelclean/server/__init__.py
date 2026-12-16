"""탐지 서버(app.py)·작업 프로세스(worker.py)·로컬 실행기(__main__.py).

이 패키지는 app·worker보다 먼저 import되므로 여기서 onnxruntime 원격 수집(텔레메트리)을 끈다. OCR이 쓰는 onnxruntime 1.32는
기본으로 Microsoft 1DS 텔레메트리를 켜고, import하는 순간 $TMPDIR/.ses와
~/Library/Application Support/Microsoft/DeveloperTools/.onnxruntime/deviceid를 만들고 기기 정보 이벤트를 쌓는다(화면 내용은 아니다).
onnxruntime을 import하기 전에 꺼야 효과가 있고, 작업 프로세스는 이 환경 변수를 물려받는다. 사용자가 직접 정한 값은 그대로 둔다.
"""
import os

os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
