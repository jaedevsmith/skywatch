"""Web mode (Docker / headless server): the screen streamed to browsers, their clicks sent back as touches."""
import gzip
import io
import json
import queue
import threading
import time
import zlib

import pygame

from .config import FONT_DIR, HAVE_DEJAVU, SCREEN_H, SCREEN_W


GZIP_TYPES = {"application/json", "text/html", "text/javascript", "text/css", "image/svg+xml",
              "application/manifest+json"}
WEB_FPS = 10                  # most frames per second sent to browsers
WEB_JPEG_QUALITY = 80         # quality of the frames sent to browsers (1-95)

WEB_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>SkyWatch</title>
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes">
<style>
 html,body{margin:0;height:100%;background:#000;overflow:hidden}
 #s{position:absolute;inset:0;margin:auto;max-width:100%;max-height:100%;aspect-ratio:__W__/__H__;
    width:100%;height:auto;touch-action:none;user-select:none;-webkit-user-select:none;cursor:pointer}
 #m{position:absolute;top:8px;right:12px;font:13px sans-serif;color:#7d8c9e}
</style></head><body>
<img id="s" src="stream.mjpg" draggable="false" alt="SkyWatch">
<div id="m"></div>
<script>
const s = document.getElementById('s'), m = document.getElementById('m');
let down = false, lastMove = 0;
function send(k, e) {
  const r = s.getBoundingClientRect();
  const x = Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1);
  const y = Math.min(Math.max((e.clientY - r.top) / r.height, 0), 1);
  fetch('input', {method: 'POST', headers: {'Content-Type': 'application/json'},
                  body: JSON.stringify({k: k, x: x, y: y})}).catch(() => {});
}
s.addEventListener('pointerdown', e => { down = true; s.setPointerCapture(e.pointerId); send('down', e); e.preventDefault(); });
s.addEventListener('pointermove', e => {
  if (!down) return; const t = performance.now(); if (t - lastMove < 33) return; lastMove = t; send('move', e); });
s.addEventListener('pointerup', e => { if (down) { down = false; send('up', e); } });
s.addEventListener('pointercancel', e => { if (down) { down = false; send('up', e); } });
s.addEventListener('contextmenu', e => e.preventDefault());
document.addEventListener('keydown', e => {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  fetch('key', {method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({key: e.key})}).catch(() => {});
});
// The stream dies if the server restarts; reconnect.
s.addEventListener('error', () => { m.textContent = 'reconnecting\\u2026';
  setTimeout(() => { s.src = 'stream.mjpg?' + Date.now(); }, 2000); });
s.addEventListener('load', () => { m.textContent = ''; });
</script></body></html>
"""

WEB_KEYS = {"ArrowLeft": "K_LEFT", "ArrowRight": "K_RIGHT", "Escape": None, "-": "K_MINUS", "=": "K_EQUALS",
            "+": "K_PLUS", "Backspace": "K_BACKSPACE", "Enter": "K_RETURN"}


class WebDisplay:
    """Stands in for FrameBuffer when running headless (Docker): serves the screen to browsers as an MJPEG
    stream and turns their clicks/taps into the same touch events the Pi touchscreen produces.
    Everyone watching shares one screen, like a remote desktop."""

    def __init__(self, port, taps, host="0.0.0.0"):
        import http.server
        import socketserver
        self.size = (SCREEN_W, SCREEN_H)
        self.taps = taps
        self.keys = queue.Queue()
        self.cond = threading.Condition()
        self.jpeg, self.seq = b"", 0
        self.clients = 0
        self.last_raw, self.last_sent = None, 0.0
        self.sleeping = False
        self.api = None               # api.WebApi, set by main() in web mode
        page = WEB_PAGE.replace("__W__", str(SCREEN_W)).replace("__H__", str(SCREEN_H)).encode()
        web = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):          # keep the journal quiet
                pass

            def _send(self, code, body, ctype, cache="no-store", etag=None):
                if etag and self.headers.get("If-None-Match") == etag:
                    self.send_response(304)               # the phone already has this file
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", cache)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                gz = (len(body) > 1024 and "gzip" in (self.headers.get("Accept-Encoding") or "")
                      and ctype.split(";")[0] in GZIP_TYPES)
                if gz:                                    # JSON and text shrink ~5x: kinder to cellular data
                    body = gzip.compress(body, 5)
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", cache)
                if gz:
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Vary", "Accept-Encoding")
                if etag:
                    self.send_header("ETag", etag)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path, _, qs = self.path.partition("?")
                api = web.api
                if path.startswith("/api/") and api is not None:
                    return self._api(api, path, qs)
                if path == "/classic" or (path in ("/", "/index.html") and api is None):
                    self._send(200, page, "text/html; charset=utf-8")
                elif api is not None and path not in ("/healthz", "/snapshot.jpg", "/stream.mjpg") \
                        and api.static(path) is not None:
                    body, ctype = api.static(path)
                    etag = '"%08x"' % zlib.crc32(body)
                    # vendored libraries and fonts never change between releases; our own files are revalidated
                    cache = "public, max-age=604800" if path.startswith("/vendor/") else "no-cache"
                    self._send(200, body, ctype, cache=cache, etag=etag)
                elif path == "/healthz":
                    self._send(200, b"ok\n", "text/plain")
                elif path == "/snapshot.jpg":
                    with web.cond:
                        seq = web.seq
                        web.last_raw = None           # ask the main loop for a fresh frame
                        web.cond.wait_for(lambda: web.seq != seq, timeout=3)
                        body = web.jpeg
                    self._send(200 if body else 503, body or b"no frame yet\n",
                               "image/jpeg" if body else "text/plain")
                elif path == "/stream.mjpg":
                    self.stream()
                else:
                    self._send(404, b"not found\n", "text/plain")

            def _api(self, api, path, qs, method="GET"):
                from urllib.parse import parse_qsl
                q = dict(parse_qsl(qs))
                try:
                    if path == "/api/config":
                        code, body = 200, api.config()
                    elif path == "/api/planes":
                        code, body = api.planes(q)
                    elif path.startswith("/api/plane/"):
                        code, body = api.plane(path[len("/api/plane/"):])
                    elif path == "/api/weather":
                        code, body = api.weather()
                    elif method == "POST" and path in api.post_routes:
                        code, body = api.post_routes[path](self._json())
                    elif method == "GET" and path in api.get_routes:
                        code, body = api.get_routes[path](q)
                    else:
                        code, body = 404, {"error": "not found"}
                except Exception as e:  # noqa: BLE001 - never take the server down
                    import traceback
                    traceback.print_exc()
                    code, body = 500, {"error": type(e).__name__}
                self._send(code, json.dumps(body, default=str, separators=(",", ":")).encode(),
                           "application/json")

            def stream(self):
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                with web.cond:
                    web.clients += 1
                    web.last_raw = None           # make sure the new viewer gets a frame right away
                try:
                    seen = -1
                    while True:
                        with web.cond:
                            # resend the current frame every few seconds so idle screens stay alive
                            web.cond.wait_for(lambda: web.seq != seen, timeout=3)
                            jpeg, seen = web.jpeg, web.seq
                        if not jpeg:
                            continue
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                         + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    with web.cond:
                        web.clients -= 1

            def _json(self):
                try:
                    n = min(int(self.headers.get("Content-Length", 0)), 4096)
                    return json.loads(self.rfile.read(n) or b"{}")
                except (ValueError, OSError):
                    return {}

            def do_POST(self):
                path = self.path.split("?")[0]
                if path.startswith("/api/") and web.api is not None:
                    return self._api(web.api, path, "", "POST")
                d = self._json()
                if path == "/input" and d.get("k") in ("down", "move", "up"):
                    try:
                        x, y = float(d["x"]), float(d["y"])
                    except (KeyError, TypeError, ValueError):
                        return self._send(400, b"bad input\n", "text/plain")
                    web.taps.put((d["k"], min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0)))
                    return self._send(204, b"", "text/plain")
                if path == "/key" and isinstance(d.get("key"), str):
                    web.keys.put(d["key"][:16])
                    return self._send(204, b"", "text/plain")
                self._send(404, b"not found\n", "text/plain")

        class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        self.httpd = Server((host, port), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        print(f"web mode: serving the screen on port {port} (in Docker, the host port is SKYWATCH_PORT)")

    def _publish(self, surf):
        buf = io.BytesIO()
        try:
            pygame.image.save(surf, buf, "frame.jpg")
        except TypeError:                      # very old pygame: no namehint/quality support
            pygame.image.save(surf, buf)
        with self.cond:
            self.jpeg = buf.getvalue()
            self.seq += 1
            self.cond.notify_all()

    def show(self, surf):
        now = time.time()
        # Nobody watching: skip the JPEG work entirely (but keep one frame for /snapshot.jpg).
        if self.sleeping or (self.clients == 0 and self.jpeg and self.last_raw is not None):
            return
        if now - self.last_sent < 1.0 / WEB_FPS:
            return
        raw = pygame.image.tobytes(surf, "RGB")
        if raw == self.last_raw:               # nothing moved: don't resend the same picture
            return
        self.last_raw, self.last_sent = raw, now
        self._publish(surf)

    def blank(self, off):
        """Sleep mode: browsers get a dark 'tap to wake' frame instead of the last picture."""
        self.sleeping = off
        if off:
            s = pygame.Surface(self.size)
            s.fill((0, 0, 0))
            f = pygame.font.Font(FONT_DIR + "DejaVuSans.ttf" if HAVE_DEJAVU else None, 22)
            t = f.render("SkyWatch is asleep - tap to wake", True, (90, 100, 115))
            s.blit(t, t.get_rect(center=(self.size[0] // 2, self.size[1] // 2)))
            self._publish(s)
        else:
            self.last_raw = None
        return True

    def pump_keys(self):
        """Browser key presses become pygame KEYDOWN events for the main loop."""
        while not self.keys.empty():
            k = self.keys.get()
            if k == "Escape":
                continue                        # never let a browser quit the app
            name = WEB_KEYS.get(k)
            key = getattr(pygame, name) if name else (ord(k.lower()) if len(k) == 1 else None)
            if key is None:
                continue
            if k in ("q", "Q"):
                continue                        # q quits on the Pi; ignore it from browsers
            pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key, unicode=k if len(k) == 1 else "",
                                                 mod=0, scancode=0))


