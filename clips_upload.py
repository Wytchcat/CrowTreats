"""Sends approved clips to the user's own YouTube channel, each private with a time at which YouTube makes it public.

Loaded only when Upload is pressed. Uses YouTube's official upload connection (OAuth for a desktop app, with PKCE).
The client ID and secret are from the user's own Google project, pasted into the app. What is kept is that client and the sign-in's refresh token,
encrypted by Windows for this user (DPAPI); the app never sees a password. Only upload permission is asked for.
"""
import base64
import datetime as dt
import hashlib
import http.server
import json
import os
import secrets
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

import clips_core as core

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
SCOPE = "https://www.googleapis.com/auth/youtube.upload"
CHUNK = 8 * 1024 * 1024
BUILTIN = "google_client.json"      # written into a built copy by packaging/build.py; never in the source


class SignedOut(core.ClipsError):
    """The kept sign-in no longer works: connect again."""


def store_path():
    return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "ClipsNoAI", "youtube.dat")


def _dpapi(data, protect):
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("n", wintypes.DWORD), ("p", ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    call = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not call(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):      # 1: never show a window
        raise OSError("Windows could not %s the sign-in." % ("lock" if protect else "unlock"))
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        ctypes.windll.kernel32.LocalFree(out.p)


def kept(path=None):
    """{"client_id", "client_secret", "refresh_token"} or None."""
    try:
        with open(path or store_path(), "rb") as f:
            got = json.loads(_dpapi(f.read(), False))
        return got if got.get("refresh_token") else None
    except (OSError, ValueError, AttributeError):
        return None


def keep(data, path=None):
    path = path or store_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "wb") as f:
        f.write(_dpapi(json.dumps(data).encode(), True))
    os.replace(path + ".new", path)


def forget(path=None):
    try:
        os.remove(path or store_path())
    except OSError:
        pass


def builtin(folder=None):
    """The Google connection built into this copy, or None: then the setup box asks for it, once."""
    try:
        with open(os.path.join(folder or os.path.dirname(os.path.abspath(__file__)), BUILTIN), encoding="utf-8") as f:
            got = json.load(f)
        return {"client_id": str(got["client_id"]), "client_secret": str(got["client_secret"])}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _open(request, open_url, timeout=60):
    try:
        with open_url(request, timeout=timeout) as r:
            return r.read(), r.headers
    except urllib.error.HTTPError as e:
        if e.code == 308:                       # "send the rest"
            return b"", e.headers
        body = e.read(2000).decode("utf-8", "replace")
        if e.code == 401 or "invalid_grant" in body:
            raise SignedOut("YouTube signed this app out. Press Upload and connect the channel again.")
        if "quotaExceeded" in body or "uploadLimitExceeded" in body:
            raise core.ClipsError("YouTube's upload limit for today is used up. Upload the rest tomorrow.")
        raise core.ClipsError("YouTube refused (%d): %s" % (e.code, body[:300]))
    except OSError as e:
        raise core.ClipsError("YouTube could not be reached: %s" % e)


def _token(fields, open_url):
    body, _ = _open(urllib.request.Request(TOKEN, urllib.parse.urlencode(fields).encode()), open_url)
    return json.loads(body)


def access_token(data, open_url=urllib.request.urlopen):
    return _token({"client_id": data["client_id"], "client_secret": data["client_secret"],
                   "refresh_token": data["refresh_token"], "grant_type": "refresh_token"}, open_url)["access_token"]


def default_browser():
    """"chrome" or "opera" when that is what Windows opens web pages with, else None."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice") as k:
            chosen = winreg.QueryValueEx(k, "ProgId")[0].lower()
    except (ImportError, OSError):
        return None
    import clips_signin as signin
    return next((name for name in signin.BROWSERS if chosen.startswith(name)), None)


def open_browser(address):
    """In the user's own default if that is Chrome or Opera, else whichever of the two is there; never another."""
    import clips_signin as signin
    mine = default_browser()
    for name in sorted(signin.BROWSERS, key=lambda n: n != mine):
        program = signin.find(name)
        if program:
            subprocess.Popen([program, address])
            return
    raise core.ClipsError("Chrome or Opera is needed to connect the channel.")


def connect(client, cancel=None, show=open_browser, open_url=urllib.request.urlopen, wait=600):
    """The user signs in on Google's own page; returns what to keep."""
    got = {}

    class Back(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            if q.get("state") == state:
                got.update(q)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<body style='background:#1e1b19;color:#e8e3df;font-family:sans-serif'>"
                             b"<p>Done. You can close this tab and go back to Clips.</p>")

        def log_message(self, *a):
            pass
    state, verifier = secrets.token_urlsafe(16), secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    with http.server.HTTPServer(("127.0.0.1", 0), Back) as server:
        server.timeout = 0.5
        back = "http://127.0.0.1:%d/" % server.server_address[1]
        show(AUTH + "?" + urllib.parse.urlencode({
            "client_id": client["client_id"], "redirect_uri": back, "response_type": "code", "scope": SCOPE,
            "state": state, "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline",
            "prompt": "consent"}))
        end = time.time() + wait
        while not got:
            if cancel is not None and cancel.is_set():
                raise core.ClipsError("Cancelled.")
            if time.time() > end:
                raise core.ClipsError("The sign-in was not finished in time.")
            server.handle_request()
    if "code" not in got:
        raise core.ClipsError("The channel was not connected (%s)." % got.get("error", "no permission given"))
    reply = _token(dict(client, code=got["code"], code_verifier=verifier, redirect_uri=back,
                        grant_type="authorization_code"), open_url)
    if "refresh_token" not in reply:
        raise core.ClipsError("Google did not give a lasting sign-in. Try connecting again.")
    return dict(client, refresh_token=reply["refresh_token"])


def upload(token, path, title, publish_at, made_for_kids, cancel=None, progress=None, open_url=urllib.request.urlopen):
    """Sends one clip as private, to go public at publish_at (aware datetime). Returns YouTube's id for it."""
    size = os.path.getsize(path)
    meta = {"snippet": {"title": clean_title(title), "description": "#Shorts"},
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": bool(made_for_kids),
                       "publishAt": publish_at.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}}
    auth = {"Authorization": "Bearer " + token}
    _, headers = _open(urllib.request.Request(UPLOAD, json.dumps(meta).encode(), dict(
        auth, **{"Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Length": str(size),
                 "X-Upload-Content-Type": "video/mp4"}), method="POST"), open_url)
    where = headers.get("Location") or ""
    if not where.startswith("https://www.googleapis.com/"):
        raise core.ClipsError("YouTube did not accept the upload.")
    with open(path, "rb") as f:
        at = 0
        while at < size:
            if cancel is not None and cancel.is_set():
                raise core.ClipsError("Cancelled.")
            f.seek(at)
            block = f.read(CHUNK)
            body, headers = _open(urllib.request.Request(where, block, dict(
                auth, **{"Content-Type": "video/mp4", "Content-Range": "bytes %d-%d/%d" % (at, at + len(block) - 1, size)}),
                method="PUT"), open_url, timeout=300)
            if body:
                return json.loads(body)["id"]
            got = headers.get("Range") or ""
            if not got.startswith("bytes=0-") or int(got[8:]) + 1 <= at:
                raise core.ClipsError("The upload stopped part way.")
            at = int(got[8:]) + 1
            if progress:
                progress(at, size)
    raise core.ClipsError("YouTube did not confirm the upload.")


def clean_title(title):
    return (title.replace("<", "(").replace(">", ")").strip() or "Clip")[:100]


# ---- when each one goes up, and what has already gone ----
def read_uploaded(folder):
    """{clip file name: {"id", "publish_at"}}"""
    try:
        with open(os.path.join(folder, "uploaded.json"), encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def note_uploaded(folder, name, video_id, publish_at):
    got = read_uploaded(folder)
    got[name] = {"id": video_id, "publish_at": publish_at.astimezone().isoformat(timespec="minutes")}
    tmp = os.path.join(folder, "uploaded.json.new")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(got, f, indent=1)
    for wait in (0.05, 0.2, 1, None):       # the window may be reading it just now
        try:
            return os.replace(tmp, os.path.join(folder, "uploaded.json"))
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def slots(start, hours, count, taken=(), now=None):
    """count times, hours apart, from start; none in the past or closer than the spacing to one already taken."""
    now = now or dt.datetime.now().astimezone()
    step, out = dt.timedelta(hours=hours), []
    at = start
    while at < now + dt.timedelta(minutes=15):
        at += step
    while len(out) < count:
        near = [t for t in taken if abs(t - at) < step]
        if near:
            at = max(near) + step
            continue
        out.append(at)
        at += step
    return out


def send_all(clips, times, made_for_kids, cancel=None, progress=None, open_url=urllib.request.urlopen, data=None):
    """clips is [(file, title)]; already-sent ones are the caller's to leave out. Returns how many went.
    progress(done, of, what). Each is written down as soon as it is up, so nothing is sent twice."""
    data = data or kept()
    if not data:
        raise SignedOut("Connect the YouTube channel first.")
    token, since = access_token(data, open_url), time.time()
    for n, ((path, title), when) in enumerate(zip(clips, times)):
        if time.time() - since > 1800:      # a sign-in token lasts an hour
            token, since = access_token(data, open_url), time.time()
        what = "Uploading clip %d of %d" % (n + 1, len(clips))
        if progress:
            progress(n, len(clips), what)
        video = upload(token, path, title, when, made_for_kids, cancel,
                       lambda got, size: progress and progress(n, len(clips), "%s, %d%%" % (what, got * 100 // size)), open_url)
        note_uploaded(os.path.dirname(path), os.path.basename(path), video, when)
    return len(clips)
