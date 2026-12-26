"""Подставной GitHub для тестов: настоящий HTTP на 127.0.0.1, адреса github.com и raw переписываются на него.

Как настоящий GitHub, архив релиза отдаётся через переадресацию (302). Сбои задаются полями `down`, `status`, `cut`.
"""

from __future__ import annotations

import contextlib
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

PREFIXES = ("https://github.com/", "https://raw.githubusercontent.com/")


class FakeGitHub:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}      # путь без хоста: "o/r/releases/download/v1/x-v1.zip"
        self.down = False                      # нет сети
        self.status: int | None = None         # ошибка сервера на любой запрос
        self.cut = False                       # связь рвётся на середине файла
        self.requests: list[str] = []

    @contextlib.contextmanager
    def running(self):
        hub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                path = self.path.lstrip("/")
                storage = path.startswith("storage/")
                key = path.removeprefix("storage/")
                if hub.status:
                    self.send_error(hub.status)
                elif key not in hub.files:
                    self.send_error(404)
                elif not storage and "/releases/download/" in key:
                    self.send_response(302)
                    self.send_header("Location", f"/storage/{key}")
                    self.end_headers()
                else:
                    body = hub.files[key]
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body[: len(body) // 2] if hub.cut else body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}/"
        real = urllib.request.urlopen

        def urlopen(url, *args, **kwargs):
            if isinstance(url, str):
                for prefix in PREFIXES:
                    if url.startswith(prefix):
                        hub.requests.append(url)
                        if hub.down:
                            url = "http://127.0.0.1:9/"       # никто не слушает: настоящий отказ соединения
                        else:
                            url = base + url[len(prefix):]
            return real(url, *args, **kwargs)

        try:
            with mock.patch("urllib.request.urlopen", urlopen), \
                    mock.patch.dict("os.environ", {"no_proxy": "127.0.0.1", "NO_PROXY": "127.0.0.1"}):
                yield self
        finally:
            server.shutdown()
            server.server_close()
