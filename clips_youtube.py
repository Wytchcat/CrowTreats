"""The only file in the clips tool that uses the network: get a video from YouTube with yt-dlp, and update yt-dlp.
Imported only when asked for. No cookies, no logins, no automatic subtitles, no user yt-dlp config."""
import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import urllib.parse
import urllib.request

import clips_core as core
import clips_ffmpeg as fx

NOTE = "Only fetch videos you own or have permission to use; YouTube's terms restrict downloading otherwise."
RELEASE = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/"
QUALITY = {"1080p": "bv*[height<=1080]+ba/b[height<=1080]", "best": "bv*+ba/b"}
_ID = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")


def parse(url):
    """('video', the video's address) or ('list', the playlist's or channel's address). Anything else is refused.
    A video link that also names a playlist means that one video. The address is rebuilt, never passed through."""
    text = url.strip()
    u = urllib.parse.urlsplit(text if "://" in text else "https://" + text)
    host = (u.hostname or "").lower()
    bad = core.ClipsError("That is not a YouTube video, playlist or channel link.")
    if u.scheme not in ("http", "https") or host not in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"):
        raise bad
    parts = [p for p in u.path.split("/") if p]
    query = urllib.parse.parse_qs(u.query)
    video = None
    if host == "youtu.be":
        video = parts[0] if parts else None
    elif parts[:1] == ["watch"]:
        video = query.get("v", [None])[0]
    elif len(parts) > 1 and parts[0] in ("shorts", "live"):
        video = parts[1]
    if video:
        if len(video) != 11 or not set(video) <= _ID:
            raise bad
        return "video", "https://www.youtube.com/watch?v=" + video
    if parts[:1] == ["playlist"]:
        lid = query.get("list", [""])[0]
        if lid and set(lid) <= _ID:
            return "list", "https://www.youtube.com/playlist?list=" + lid
    elif parts and (parts[0].startswith("@") or (parts[0] in ("channel", "c", "user") and len(parts) > 1)):
        name = parts[:1] if parts[0].startswith("@") else parts[:2]
        return "list", "https://www.youtube.com/%s/videos" % urllib.parse.quote("/".join(name), safe="/@-_.%")
    raise bad


def find_ytdlp():
    """CLIPS_YTDLP, else the one installed beside the app, else under Documents\\yt-dlp, else PATH. A file called
    yt-dlp is yt-dlp's plain-Python release (run with Python); yt-dlp.exe is its Windows program."""
    here = os.path.dirname(os.path.abspath(__file__))
    docs = os.path.expanduser(os.path.join("~", "Documents", "yt-dlp"))
    for p in (os.environ.get("CLIPS_YTDLP"), os.path.join(here, "..", "yt-dlp", "yt-dlp"),
              os.path.join(here, "..", "yt-dlp", "yt-dlp.exe"), os.path.join(docs, "zipimport", "yt-dlp"),
              os.path.join(docs, "yt-dlp.exe"), shutil.which("yt-dlp")):
        if p and os.path.isfile(p):
            return os.path.abspath(p)
    raise core.ClipsError("yt-dlp was not found, so nothing can be fetched.")


def _python():
    """A Python that has a console to pipe, not the windowed one the app itself runs in."""
    exe = sys.executable
    console = os.path.join(os.path.dirname(exe), "python.exe")
    return console if exe.lower().endswith("pythonw.exe") and os.path.isfile(console) else exe


def _base():
    tool = find_ytdlp()
    run = [tool] if tool.lower().endswith(".exe") else [_python(), tool]       # the plain release and test stand-ins
    return run + ["--ignore-config", "--no-cookies", "--no-cookies-from-browser", "--no-plugin-dirs", "--encoding", "utf-8"]


def _stop(p):
    """yt-dlp starts helpers of its own, so the whole tree is stopped."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=fx.CREATE_NO_WINDOW)
    p.kill()


def _run(args, cancel, on_line):
    """Every output line goes to on_line; returns the error and warning lines. Cancel is noticed within half a second."""
    p = subprocess.Popen(_base() + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         encoding="utf-8", errors="replace", creationflags=fx.CREATE_NO_WINDOW)
    lines = queue.Queue()

    def read():
        for line in p.stdout:
            lines.put(line.rstrip("\r\n"))
        lines.put(None)
    threading.Thread(target=read, daemon=True).start()
    problems = []
    try:
        while True:
            if cancel is not None and cancel.is_set():
                raise core.ClipsError("Cancelled.")
            try:
                line = lines.get(timeout=0.5)
            except queue.Empty:
                continue
            if line is None:
                break
            if line.startswith(("ERROR:", "WARNING:")):
                problems.append(line)
            else:
                on_line(line)
        if p.wait() != 0:
            errors = [x for x in problems if x.startswith("ERROR:")] or problems
            raise core.ClipsError("YouTube fetch failed. " + (errors[-1] if errors else "yt-dlp gave no reason."))
    finally:
        if p.poll() is None:
            _stop(p)
        p.stdout.close()
    return problems


def listing(url, cancel=None):
    """[{'url', 'title', 'seconds'}] for a playlist or channel. Nothing is downloaded."""
    kind, address = parse(url)
    if kind != "list":
        raise core.ClipsError("That link is a single video.")
    out = []
    _run(["--flat-playlist", "-J", "--", address], cancel, out.append)
    try:
        entries = json.loads("\n".join(out))["entries"]
        found = [{"url": parse("https://www.youtube.com/watch?v=" + e["id"])[1], "title": e.get("title") or e["id"],
                  "seconds": e.get("duration") or 0} for e in entries]
    except (ValueError, KeyError, TypeError):
        raise core.ClipsError("The list of videos could not be read.")
    if not found:
        raise core.ClipsError("No videos were found there.")
    return found


def fetch(url, folder, quality="1080p", cancel=None, progress=None):
    """Download one video. Returns (video file, subtitle file or None, warnings). Only subtitles the creator uploaded."""
    kind, address = parse(url)
    if kind != "video":
        raise core.ClipsError("That link is a playlist or channel. Pick videos from its list.")
    os.makedirs(folder, exist_ok=True)
    done = []

    def line(text):
        if text.startswith("clips-file|"):
            done.append(text[len("clips-file|"):])
        elif progress and text.startswith("clips-progress|"):
            progress(text.split("|", 1)[1].strip())
    ffmpeg_dir = os.path.dirname(fx.find_ffmpeg("ffmpeg"))
    problems = _run(["--no-playlist", "--newline", "--progress", "--windows-filenames", "-f", QUALITY[quality],
                     "--ffmpeg-location", ffmpeg_dir, "-P", folder, "-o", "%(title).80s [%(id)s].%(ext)s",
                     "--write-subs", "--no-write-auto-subs", "--sub-langs", "en.*,-live_chat", "--convert-subs", "srt",
                     "--progress-template", "download:clips-progress|%(progress._default_template)s",
                     "--print", "after_move:clips-file|%(filepath)s", "--", address], cancel, line)
    if not done or not os.path.isfile(done[-1]):
        raise core.ClipsError("yt-dlp finished but no video file was saved.")
    stem = os.path.splitext(os.path.basename(done[-1]))[0]
    subs = sorted(f for f in os.listdir(folder) if f.startswith(stem + ".") and f.endswith(".srt"))
    return done[-1], (os.path.join(folder, subs[0]) if subs else None), problems


def update(open_url=urllib.request.urlopen):
    """Replace yt-dlp.exe with the official latest release, only if its published SHA-256 matches.
    Returns True if it changed, False if it was already the latest."""
    tool = find_ytdlp()
    asset = "yt-dlp.exe" if tool.lower().endswith(".exe") else "yt-dlp"

    def get(name):
        with open_url(RELEASE + name, timeout=60) as r:
            return r.read()
    try:
        sums = dict(reversed(x.split()) for x in get("SHA2-256SUMS").decode("ascii").splitlines() if len(x.split()) == 2)
        want = sums[asset].lower()
        with open(tool, "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() == want:
                return False
        data = get(asset)
        if hashlib.sha256(data).hexdigest() != want:
            raise core.ClipsError("The download did not match its published checksum, so yt-dlp was not changed.")
        with open(tool + ".new", "wb") as f:
            f.write(data)
        os.replace(tool + ".new", tool)
    except (OSError, KeyError, ValueError) as e:
        raise core.ClipsError("yt-dlp could not be updated: %s" % e)
    return True
