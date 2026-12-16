"""Signing in to YouTube in a browser window of this app's own, for one fetch.

Chrome or Opera is started with a new, empty profile, so your everyday browser and its sign-ins are never opened or
read. It is also used for YouTube Studio's own download of your videos. Once you have signed in there, the YouTube cookies are taken over that window's own debugging connection (this
computer only), the window is closed and the profile is deleted. The cookies stay in memory; a cookie file exists only
while yt-dlp runs.
"""
import base64
import contextlib
import glob
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time

import clips_core as core
import clips_ffmpeg as fx

BROWSERS = {"chrome": "Google Chrome", "opera": "Opera"}
PAGE = ("https://accounts.google.com/ServiceLogin?service=youtube&continue="
        "https%3A%2F%2Fwww.youtube.com%2F")
STUDIO = "https://studio.youtube.com/"
PROFILE = "clips-signin-"
CLOSED = "The sign-in window was closed before you signed in."


def find(browser):
    """The browser's program file, or None."""
    env = os.environ.get
    places = {"chrome": [(env(v), r"Google\Chrome\Application\chrome.exe")
                         for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")],
              "opera": [(env("LOCALAPPDATA"), r"Programs\Opera\opera.exe"), (env("PROGRAMFILES"), r"Opera\opera.exe"),
                        (env("PROGRAMFILES(X86)"), r"Opera\opera.exe")]}
    for base, rest in places[browser]:
        if base and os.path.isfile(os.path.join(base, rest)):
            return os.path.join(base, rest)
    return None


def _of(domain, site):
    domain = domain.lstrip(".").lower()
    return domain == site or domain.endswith("." + site)


def signed_in(cookies):
    """Only a real YouTube sign-in counts: the two cookies yt-dlp needs, on youtube.com itself."""
    names = {c.get("name") for c in cookies if _of(c.get("domain", ""), "youtube.com")}
    return "LOGIN_INFO" in names and bool(names & {"SAPISID", "__Secure-3PAPISID"})


def netscape(cookies):
    """The YouTube and Google cookies as a cookies.txt. Every other site's are left out."""
    lines = ["# Netscape HTTP Cookie File"]
    for c in cookies:
        domain, name, value, path = c.get("domain", ""), c.get("name", ""), c.get("value", ""), c.get("path", "/")
        if not (_of(domain, "youtube.com") or _of(domain, "google.com")):
            continue
        if any(x in s for s in (domain, name, value, path) for x in "\t\r\n"):
            continue
        row = [domain, "TRUE" if domain.startswith(".") else "FALSE", path, "TRUE" if c.get("secure") else "FALSE",
               str(max(0, int(c.get("expires") or 0))), name, value]
        lines.append(("#HttpOnly_" if c.get("httpOnly") else "") + "\t".join(row))
    return "\n".join(lines) + "\n"


class DevTools:
    """Just enough of a WebSocket to ask the browser, on 127.0.0.1, for its cookies and to close."""

    def __init__(self, port, path):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.n, self.buf = 0, b""
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(("GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (path, port, key)).encode())
        while b"\r\n\r\n" not in self.buf:
            self._more()
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise OSError("the browser refused the connection")

    def _more(self):
        data = self.sock.recv(65536)
        if not data:
            raise OSError("the browser closed the connection")
        self.buf += data

    def _take(self, n):
        while len(self.buf) < n:
            self._more()
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _send(self, op, data):
        n, mask = len(data), os.urandom(4)
        size = bytes([0x80 | n]) if n < 126 else (b"\xfe" + struct.pack(">H", n)) if n < 65536 else (b"\xff" + struct.pack(">Q", n))
        self.sock.sendall(bytes([0x80 | op]) + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _message(self):
        whole = b""
        while True:
            a, b = self._take(2)
            n = b & 0x7f
            if n == 126:
                n = struct.unpack(">H", self._take(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._take(8))[0]
            data = self._take(n)
            op = a & 0x0f
            if op == 8:
                raise OSError("the browser closed the connection")
            if op == 9:
                self._send(10, data)
            elif op in (0, 1):
                whole += data
                if a & 0x80:
                    return json.loads(whole.decode("utf-8"))

    def call(self, method, **params):
        self.n += 1
        self._send(1, json.dumps({"id": self.n, "method": method, "params": params}).encode("utf-8"))
        while True:
            m = self._message()
            if m.get("id") == self.n:
                if "error" in m:
                    raise OSError(m["error"].get("message", "refused"))
                return m.get("result", {})

    def close(self):
        self.sock.close()


def _centred(width=1000, height=760):
    """Switches that open the sign-in window in the middle of the screen, not in its top left corner."""
    if os.name != "nt":
        return []
    import ctypes
    r = (ctypes.c_long * 4)()                   # the screen without the taskbar
    if not ctypes.windll.user32.SystemParametersInfoW(0x30, 0, r, 0):
        return []
    left, top, right, bottom = r
    width, height = min(width, right - left), min(height, bottom - top)
    return ["--window-size=%d,%d" % (width, height),
            "--window-position=%d,%d" % (left + (right - left - width) // 2, top + (bottom - top - height) // 2)]


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _browser_path(port):
    """The address of the browser's debugging connection, asked of the browser itself on this computer."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(("GET /json/version HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\n\r\n" % port).encode())
        got = b""
        while True:
            body = got.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in got else b""
            if body.rstrip().endswith(b"}"):
                break
            data = s.recv(65536)
            if not data:
                break
            got += data
    url = json.loads(body.decode("utf-8"))["webSocketDebuggerUrl"]
    return "/" + url.split("/", 3)[3]


def _remove(folder):
    """The browser lets go of its files a moment after it ends."""
    for _ in range(40):
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            return
        time.sleep(0.25)


def forget_old(temp=None):
    """Profiles left by a run that was killed part way."""
    for folder in glob.glob(os.path.join(temp or tempfile.gettempdir(), PROFILE + "*")):
        shutil.rmtree(folder, ignore_errors=True)


@contextlib.contextmanager
def window(browser, page, cancel=None, extra=()):
    """The app's own browser window with an empty profile. Yields its DevTools connection; on the way out the window is
    closed and the profile, with any sign-in in it, deleted."""
    if browser not in BROWSERS:
        raise core.ClipsError("Unknown browser: %s" % browser)
    name, program = BROWSERS[browser], find(browser)
    if not program:
        raise core.ClipsError("%s was not found on this computer." % name)
    forget_old()
    profile = tempfile.mkdtemp(prefix=PROFILE)
    port = _free_port()        # a chosen port: with port 0 the browser marks itself as automated
    proc = subprocess.Popen([program, "--user-data-dir=" + profile, "--remote-debugging-port=%d" % port, "--no-first-run",
                             "--no-default-browser-check", "--disable-background-mode", "--disable-sync"]
                            + _centred() + list(extra) + ["--new-window", page],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    tools = None
    try:
        start = time.time()
        while tools is None:
            if cancel is not None and cancel.is_set():
                raise core.ClipsError("Cancelled.")
            try:
                tools = DevTools(port, _browser_path(port))
            except (OSError, ValueError, KeyError, IndexError):
                if time.time() - start > 45:
                    raise core.ClipsError("%s did not open a window this app can use." % name)
                time.sleep(0.25)
        yield tools
    finally:
        if tools:
            with contextlib.suppress(OSError, ValueError):
                tools.call("Browser.close")
            tools.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, creationflags=fx.CREATE_NO_WINDOW)
        _remove(profile)


def _closed(tools, seen):
    """True once the window has had no page for three looks in a row. seen is a one-item counter."""
    pages = [t for t in tools.call("Target.getTargets").get("targetInfos", []) if t.get("type") == "page"]
    seen[0] = 0 if pages else seen[0] + 1
    return seen[0] >= 3


def sign_in(browser, cancel=None, page=PAGE, extra=(), ready=None, wait=900, done=None, signed=None):
    """Open the window, wait for the sign-in, and return it as cookies.txt text. extra and ready are for tests.
    With done (an Event) the window stays open after the sign-in, so the user can switch to another of their channels:
    signed() is called once, and the sign-in is taken when done is set, or when the user closes the window."""
    with window(browser, page, cancel, extra) as tools:
        if ready:
            ready(tools)
        start, empty, last = time.time(), [0], None
        while time.time() - start < wait:
            if cancel is not None and cancel.is_set():
                raise core.ClipsError("Cancelled.")
            try:
                cookies = tools.call("Storage.getCookies").get("cookies", [])
                if signed_in(cookies):
                    if done is None or done.is_set():
                        time.sleep(2)      # let the rest of the sign-in arrive
                        return netscape(tools.call("Storage.getCookies").get("cookies", []))
                    if last is None and signed:
                        signed()
                    last = cookies
                else:
                    last = None
                if _closed(tools, empty):
                    if last:
                        break
                    raise core.ClipsError(CLOSED)
            except (OSError, ValueError):
                if last:
                    break
                raise core.ClipsError(CLOSED)
            time.sleep(1)
        if last:
            return netscape(last)
        raise core.ClipsError("No sign-in happened in %d minutes, so the window was closed." % (wait // 60))


VIDEO = (".mp4", ".mov", ".mkv", ".webm")      # a browser names a half-done download something else


def _free_name(folder, name):
    stem, ext = os.path.splitext(name)
    path, n = os.path.join(folder, name), 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, "%s (%d)%s" % (stem, n, ext))
    return path


def studio(browser, folder, cancel=None, page=STUDIO, extra=(), ready=None, wait=3600):
    """YouTube Studio in the app's own window. The first video downloaded there is saved in folder, the window closes,
    and its path is returned. This is YouTube's own download of your own video; yt-dlp is not used."""
    os.makedirs(folder, exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".studio-", dir=folder)
    try:
        with window(browser, "about:blank", cancel, extra) as tools:
            tools.call("Browser.setDownloadBehavior", behavior="allow", downloadPath=os.path.abspath(staging))
            tools.call("Target.createTarget", url=page)
            for t in tools.call("Target.getTargets").get("targetInfos", []):
                if t.get("type") == "page" and t.get("url") == "about:blank":
                    tools.call("Target.closeTarget", targetId=t["targetId"])
            if ready:
                ready(tools)
            start, empty, gone = time.time(), [0], False
            while True:
                if cancel is not None and cancel.is_set():
                    raise core.ClipsError("Cancelled.")
                files = os.listdir(staging)
                done = sorted(f for f in files if f.lower().endswith(VIDEO))
                if done:
                    path = _free_name(folder, done[0])
                    os.replace(os.path.join(staging, done[0]), path)
                    return path
                if gone or (not files and time.time() - start > wait):
                    raise core.ClipsError("The Studio window was closed before a video was downloaded."
                                          if gone else "Nothing was downloaded, so the Studio window was closed.")
                try:
                    gone = _closed(tools, empty)
                except (OSError, ValueError):
                    gone = True
                time.sleep(1)
    finally:
        _remove(staging)


@contextlib.contextmanager
def cookie_file(text):
    """A cookies.txt for one yt-dlp run; "" when not signed in."""
    if not text:
        yield ""
        return
    folder = tempfile.mkdtemp(prefix=PROFILE)
    try:
        path = os.path.join(folder, "cookies.txt")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        yield path
    finally:
        _remove(folder)
