#!/usr/bin/python3
"""Serve the static browser build on loopback and open it in the default browser.

The game itself is only HTML/JS/assets: this process is a tiny static file server.
The Linglong sandbox shares the host network namespace, so the browser on the
host can reach 127.0.0.1.  The page opened in the browser is a wrapper around
index.html; when that tab is closed it tells the server to stop.
"""
import os
import shutil
import subprocess
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
SITE = APP_ROOT / "share" / "threekindoms-web"
IDLE_SECONDS = 600
BYE_GRACE_SECONDS = 5

WRAPPER = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>三国 HD-2D</title>
<style>
  html, body { margin: 0; width: 100%; height: 100%; overflow: hidden; background: #000; }
  iframe { position: fixed; inset: 0; width: 100%; height: 100%; border: 0; }
</style>
</head>
<body>
<iframe id="game" src="index.html" allow="autoplay; gamepad; fullscreen" allowfullscreen></iframe>
<script>
(() => {
  const frame = document.getElementById('game');
  const ping = () => fetch('/__ping', { cache: 'no-store' }).catch(() => {});
  ping();
  setInterval(ping, 20000);
  addEventListener('pagehide', () => { try { navigator.sendBeacon('/__bye'); } catch (_) {} });
  frame.addEventListener('load', () => { try { frame.focus(); } catch (_) {} });
})();
</script>
</body>
</html>
"""

state = {"last": time.monotonic(), "bye": None}
lock = threading.Lock()


def touch():
    with lock:
        state["last"] = time.monotonic()


def log(message):
    print(message, file=sys.stderr, flush=True)


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _empty(self, code=204):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _path(self):
        return self.path.split("?", 1)[0].split("#", 1)[0]

    def do_GET(self):
        path = self._path()
        if path == "/__ping":
            touch()
            return self._empty()
        if path == "/__bye":
            with lock:
                state["bye"] = time.monotonic()
            return self._empty()
        if path == "/":
            self.send_response(302)
            self.send_header("Location", "/__launch")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path in ("/__launch", "/__launch.html"):
            body = WRAPPER.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        touch()
        super().do_GET()

    def do_POST(self):
        path = self._path()
        if path == "/__ping":
            touch()
            return self._empty()
        if path == "/__bye":
            with lock:
                state["bye"] = time.monotonic()
            return self._empty()
        self.send_error(404)

    def log_message(self, *args):
        pass


def watch(server):
    while True:
        time.sleep(0.5)
        now = time.monotonic()
        with lock:
            bye = state["bye"]
            last = state["last"]
        if bye is not None and now - bye > BYE_GRACE_SECONDS:
            with lock:
                if state["last"] > bye:
                    state["bye"] = None
                else:
                    server.shutdown()
                    return
        if now - last > IDLE_SECONDS:
            server.shutdown()
            return


def open_browser(url, server):
    exe = shutil.which("xdg-open") or "/usr/bin/xdg-open"
    try:
        proc = subprocess.Popen([exe, url], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as err:
        log(f"cannot run {exe}: {err}")
        server.shutdown()
        return

    def wait():
        rc = proc.wait()
        if rc != 0:
            err = proc.stderr.read().decode("utf-8", "replace").strip()
            log(f"xdg-open failed ({rc}): {err}")
            server.shutdown()

    threading.Thread(target=wait, daemon=True).start()


def main():
    if not (SITE / "index.html").is_file():
        log(f"game files missing: {SITE / 'index.html'}")
        return 1
    port = int(os.environ.get("THREEKINDOMS_PORT", "0"))
    server = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=str(SITE)))
    server.daemon_threads = True
    url = f"http://127.0.0.1:{server.server_address[1]}/__launch"
    log(f"serving {SITE} at {url}")
    threading.Thread(target=watch, args=(server,), daemon=True).start()
    if not os.environ.get("THREEKINDOMS_NO_BROWSER"):
        open_browser(url, server)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
