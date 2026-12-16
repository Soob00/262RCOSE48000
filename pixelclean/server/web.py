"""빌드된 검수 화면(frontend/dist)의 위치와 내줄 때의 형식. 서버(app.py)와 실행기(__main__.py)가 같이 쓴다 — 무거운 import 없이."""
from __future__ import annotations

import mimetypes
import os
from pathlib import Path

REPO_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
# 빌드 결과물의 Content-Type. 파이썬 mimetypes는 Windows 레지스트리 값을 기본값 위에 덮어쓴다 — `.js`가 text/plain으로 잡힌
# 컴퓨터(흔한 설정 오류)에서는 브라우저가 모듈 스크립트를 거부해 화면이 하얗게 나온다. Vite 개발 서버는 상관없다.
WEB_TYPES = {".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
             ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon",
             ".woff": "font/woff", ".woff2": "font/woff2", ".wasm": "application/wasm"}


def web_dir() -> Path | None:
    """index.html이 있는 화면 폴더. PIXELCLEAN_WEB_DIR로 다른 폴더를 줄 수 있다. 없으면 None(API만 뜬다)."""
    configured = os.environ.get("PIXELCLEAN_WEB_DIR")
    path = Path(configured) if configured else REPO_DIST
    return path if (path / "index.html").is_file() else None


def register_web_types() -> None:
    """화면을 내주기 전에 한 번. 운영체제 설정과 상관없이 표준 형식으로 내준다."""
    for ext, kind in WEB_TYPES.items():
        mimetypes.add_type(kind, ext)
