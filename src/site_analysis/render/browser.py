"""A headless Microsoft Edge driven over the DevTools protocol, using only the standard library.

Used to render Animation frames: each frame is an SVG in the House Style, drawn by Edge with the installed
HK Grotesk Pro, and captured as a PNG at exactly the video's pixel size. It runs in its own throwaway
profile so it never touches the architect's Edge.
"""
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request

from ..export import ExportProblem, find_edge


class Browser:
    def __init__(self, width=1920, height=1080, timeout=60):
        self.width, self.height, self.timeout = width, height, timeout
        self.profile = tempfile.mkdtemp(prefix="site-analysis-cdp-")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.proc = subprocess.Popen(
            [find_edge(), "--headless=new", f"--remote-debugging-port={self.port}", "--hide-scrollbars",
             "--no-first-run", "--disable-extensions", "--mute-audio", f"--user-data-dir={self.profile}",
             f"--window-size={width},{height}", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.sock = None
        self._buf = b""
        self._id = 0
        try:
            self._connect()
        except Exception:
            self.close()
            raise

    # ------------------------------------------------------------ websocket plumbing
    def _connect(self):
        deadline = time.time() + 20
        page = None
        while time.time() < deadline and page is None:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json", timeout=2) as r:
                    targets = json.load(r)
                page = next((t for t in targets if t.get("type") == "page"), None)
            except OSError:
                time.sleep(0.2)
        if page is None:
            raise ExportProblem("Headless Edge didn't start.")
        url = page["webSocketDebuggerUrl"]
        hostport, path = url.split("://", 1)[1].split("/", 1)
        host, port = hostport.split(":")
        self.sock = socket.create_connection((host, int(port)), timeout=self.timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
                          .encode())
        while b"\r\n\r\n" not in self._buf:
            self._buf += self.sock.recv(4096)
        self._buf = self._buf.split(b"\r\n\r\n", 1)[1]
        self.call("Page.enable")
        self.call("Emulation.setDeviceMetricsOverride", width=self.width, height=self.height, deviceScaleFactor=1,
                  mobile=False)

    def _read(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(1 << 20)
            if not chunk:
                raise ExportProblem("Headless Edge closed the connection.")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _send(self, obj):
        data = json.dumps(obj).encode()
        head = bytearray([0x81])
        n = len(data)
        if n < 126:
            head.append(0x80 | n)
        elif n < 65536:
            head.append(0x80 | 126)
            head += struct.pack(">H", n)
        else:
            head.append(0x80 | 127)
            head += struct.pack(">Q", n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data)) if n < 4096 else \
            (int.from_bytes(data, "big") ^ int.from_bytes((mask * (n // 4 + 1))[:n], "big")).to_bytes(n, "big")
        self.sock.sendall(bytes(head) + mask + masked)

    def _recv(self):
        msg = b""
        while True:
            b1, b2 = self._read(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            payload = self._read(n)
            opcode = b1 & 0x0F
            if opcode == 0x8:
                raise ExportProblem("Headless Edge closed the connection.")
            if opcode in (0x9, 0xA):  # ping / pong
                continue
            msg += payload
            if b1 & 0x80:
                return json.loads(msg)

    def call(self, method, **params):
        self._id += 1
        my_id = self._id
        self._send({"id": my_id, "method": method, "params": params})
        while True:
            m = self._recv()
            if m.get("id") == my_id:
                if "error" in m:
                    raise ExportProblem(f"Edge: {m['error'].get('message')}")
                return m.get("result", {})

    # ------------------------------------------------------------ what callers use
    def evaluate(self, expression):
        r = self.call("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise ExportProblem(f"Edge script error: {r['exceptionDetails'].get('text')}")
        return r.get("result", {}).get("value")

    def goto(self, url, settle=0.5):
        self.call("Page.navigate", url=url)
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            if self.evaluate("document.readyState") == "complete":
                break
            time.sleep(0.1)
        time.sleep(settle)

    def show_svg(self, svg):
        """Replace the page with one SVG filling the viewport, and wait until fonts are ready."""
        # Wrapped in a function: top-level const declarations would clash on the second frame
        self.evaluate("(()=>{document.body.style.margin='0';document.body.style.background='#fff';"
                      f"document.body.innerHTML={json.dumps(svg)};"
                      "const s=document.querySelector('svg');"
                      f"s.setAttribute('width','{self.width}px');s.setAttribute('height','{self.height}px');"
                      "return document.fonts.ready.then(()=>new Promise(r=>requestAnimationFrame(()=>r(1))))})()")

    def screenshot(self):
        data = self.call("Page.captureScreenshot", format="png",
                         clip={"x": 0, "y": 0, "width": self.width, "height": self.height, "scale": 1})["data"]
        return base64.b64decode(data)

    def close(self):
        try:
            if self.sock:
                self.call("Browser.close")
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
        shutil.rmtree(self.profile, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
