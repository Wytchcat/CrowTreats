"""The only file in the clips tool that uses the network: get a video from YouTube with yt-dlp, and update yt-dlp.
Imported only when asked for. Not signed in unless the user picks a browser; then they sign in inside a separate,
empty window (clips_signin) and yt-dlp is given that sign-in only, in a file deleted when it is done.
No automatic subtitles, no user yt-dlp config."""
import atexit
import datetime
import hashlib
import json
import os
import urllib.error
import re
import queue
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

import clips_core as core
import clips_ffmpeg as fx
import clips_signin as signin

NOTE = "Only fetch videos you own or have permission to use; YouTube's terms restrict downloading otherwise."
RELEASE = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/"
QUALITY = {"1080p": "bv*[height<=1080]+ba/b[height<=1080]", "720p": "bv*[height<=720]+ba/b[height<=720]", "best": "bv*+ba/b"}
_ID = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
BROWSERS = signin.BROWSERS
SIGNIN_NOTE = ("Signed in: when you press Get, a separate, empty Chrome or Opera window opens for you to sign in to YouTube. "
               "Your everyday browser is never opened or read. The sign-in is used for that fetch only and then deleted; "
               "this app never sees your password. YouTube may restrict an account that downloads with other programs, so "
               "fetch only your own videos, one at a time. Choose Not signed in to stop.")
_running = set()


@atexit.register
def _stop_all():
    for p in list(_running):       # closing the app never leaves a download or a recording running
        if p.poll() is None:
            _stop(p)


TABS = ("videos", "streams", "shorts")      # a channel's Videos, Live and Shorts pages


def parse(url, tab="videos"):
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
        if tab == "videos" and parts[len(name):len(name) + 1] and parts[len(name)] in TABS:
            tab = parts[len(name)]        # the link says which part of the channel, unless the window's choice says otherwise
        return "list", "https://www.youtube.com/%s/%s" % (urllib.parse.quote("/".join(name), safe="/@-_.%"), tab)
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


def find_deno():
    """Deno (CLIPS_DENO, else the one installed beside the app, else the installer's copy in the user's programs folder),
    or None: yt-dlp then looks on PATH itself."""
    here = os.path.dirname(os.path.abspath(__file__))
    base = os.environ.get("LOCALAPPDATA")
    installed = os.path.join(base, "Programs", "ClipsNoAI", "deno", "deno.exe") if base else None
    for p in (os.environ.get("CLIPS_DENO"), os.path.join(here, "..", "deno", "deno.exe"), installed):
        if p and os.path.isfile(p):
            return os.path.abspath(p)
    return None


def _env():
    """Deno keeps its cache beside itself, so removing the app removes it too."""
    deno = find_deno()
    return dict(os.environ, DENO_DIR=os.path.join(os.path.dirname(deno), "cache"), DENO_NO_UPDATE_CHECK="1") if deno else None


def _base(cookies=""):
    """cookies is the file of the sign-in made in this app's own window (clips_signin); "" is not signed in."""
    if cookies and not os.path.isfile(cookies):
        raise core.ClipsError("The sign-in is gone. Sign in again.")
    # signed in: that sign-in only, go gently, keep no cache
    who = ["--cookies", cookies, "--sleep-requests", "1", "--no-cache-dir"] if cookies else ["--no-cookies"]
    tool = find_ytdlp()
    run = [tool] if tool.lower().endswith(".exe") else [_python(), tool]       # the plain release and test stand-ins
    deno = find_deno()
    js = ["--js-runtimes", "deno:" + deno] if deno else []
    return run + ["--ignore-config", "--no-cookies-from-browser"] + who + js + ["--no-plugin-dirs", "--encoding", "utf-8"]


def _stop(p):
    """yt-dlp starts helpers of its own, so the whole tree is stopped."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=fx.CREATE_NO_WINDOW)
    p.kill()


def explain(message, signed=False):
    """yt-dlp's sign-in errors in plain words, with its own line kept after them."""
    low = message.lower()
    why = None
    if any(x in low for x in ("private video", "members-only", "members only", "confirm your age", "age-restricted",
                              "not a bot", "join this channel")):
        why = ("YouTube refused, even signed in: the account you signed in with may not watch this video." if signed else
               "YouTube wants a sign-in for this (private, members-only, age-restricted or a robot check). "
               "Choose Chrome or Opera under Sign in.")
    return "%s (yt-dlp: %s)" % (why, message) if why else message


def _run(args, cancel, on_line, cookies=""):
    """Every output line goes to on_line; returns the error and warning lines. Cancel is noticed within half a second."""
    p = subprocess.Popen(_base(cookies) + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         encoding="utf-8", errors="replace", creationflags=fx.CREATE_NO_WINDOW, env=_env())
    _running.add(p)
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
            raise core.ClipsError("YouTube fetch failed. " + (explain(errors[-1], bool(cookies)) if errors else "yt-dlp gave no reason."))
    finally:
        if p.poll() is None:
            _stop(p)
        _running.discard(p)
        p.stdout.close()
    return problems


def listing(url, cancel=None, cookies=""):
    """[{'url', 'title', 'seconds'}] for a playlist or channel. Nothing is downloaded."""
    kind, address = parse(url)
    if kind != "list":
        raise core.ClipsError("That link is a single video.")
    out = []
    _run(["--flat-playlist", "-J", "--", address], cancel, out.append, cookies)
    try:
        entries = json.loads("\n".join(out))["entries"]
        found = [{"url": parse("https://www.youtube.com/watch?v=" + e["id"])[1], "title": e.get("title") or e["id"],
                  "seconds": e.get("duration") or 0, "live": e.get("live_status") in ("is_live", "is_upcoming")}
                 for e in entries]
    except (ValueError, KeyError, TypeError):
        raise core.ClipsError("The list of videos could not be read.")
    if not found:
        raise core.ClipsError("No videos were found there.")
    return found


def live_status(url, cancel=None, cookies=""):
    """'is_live', 'is_upcoming', 'was_live', 'not_live'... Nothing is downloaded."""
    kind, address = parse(url)
    out = []
    _run(["--no-playlist", "--simulate", "--print", "clips-live|%(live_status)s", "--", address], cancel, out.append, cookies)
    return next((x.split("|", 1)[1] for x in out if x.startswith("clips-live|")), "")


def video_day(url, cancel=None, cookies=""):
    """The day one video was streamed or published, as this computer's date. Nothing is downloaded."""
    out = []
    _run(["--no-playlist", "--simulate", "--print", "clips-date|%(release_timestamp,timestamp)s|%(upload_date)s",
          "--", parse(url)[1]], cancel, out.append, cookies)
    for line in out:
        if line.startswith("clips-date|"):
            stamp, day = line.split("|")[1:3]
            if stamp.isdigit():
                return datetime.date.fromtimestamp(int(stamp))
            if len(day) == 8 and day.isdigit():
                return datetime.date(int(day[:4]), int(day[4:6]), int(day[6:]))
    raise core.ClipsError("YouTube did not say the date of a video, so dates could not be used. Use numbers instead.")


def _reader(fmt):
    """read(first, last) for one of the addresses yt-dlp gave: YouTube's or Google's, over https, and nothing else."""
    url, headers = fmt.get("url") or "", dict(fmt.get("http_headers") or {})
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if not url.startswith("https://") or not host.endswith((".googlevideo.com", ".youtube.com")):
        raise core.ClipsError("That video's address is not YouTube's, so it was not fetched.")

    def read(first, last):
        request = urllib.request.Request(url, headers=dict(headers, Range="bytes=%d-%d" % (first, last)))
        for attempt in (1, 2, 3):
            try:
                with urllib.request.urlopen(request, timeout=60) as r:
                    return r.read()
            except urllib.error.HTTPError as e:
                if e.code == 416:
                    return b""      # past the end
                raise core.ClipsError("YouTube refused part of the video (%d). Get the whole video instead." % e.code)
            except OSError as e:
                if attempt == 3:
                    raise core.ClipsError("The download failed: %s" % e)
                time.sleep(2)
    return read


def clips_only(url, folder, quality="1080p", n=5, cancel=None, progress=None, cookies="", **settings):
    """The best n clips of one video, without fetching the whole of it. Returns (clip files, their folder, MB fetched).
    progress(done, of, what); settings as clips_ffmpeg.link_clips."""
    kind, address = parse(url)
    if kind != "video":
        raise core.ClipsError("That link is a playlist or channel. Pick videos from its list.")
    top = 720 if quality == "720p" else 1080
    picture = "bv*[height<=%d][ext=mp4][protocol=https]" % top
    out = []
    if progress:
        progress(0, 0, "Looking up the video")
    _run(["--no-playlist", "--simulate", "-J", "-f", "%s[vcodec^=avc]+ba[ext=m4a][protocol=https]/%s+ba[ext=m4a][protocol=https]"
          % (picture, picture), "--write-subs", "--no-write-auto-subs", "--sub-langs", "en.*,-live_chat",
          "--sub-format", "vtt/srt/best", "--", address], cancel, out.append, cookies)
    try:
        info = json.loads(next(x for x in out if x.startswith("{")))
    except (StopIteration, ValueError):
        raise core.ClipsError("YouTube did not say what this video is.")
    if info.get("live_status") in ("is_live", "is_upcoming"):
        raise core.ClipsError("That stream is not over. Untick 'Only fetch the clips' to record it.")
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", info.get("title") or "video")[:80].strip(" .") or "video"
    where = os.path.join(folder, "clips", "%s [%s]" % (name, address.rsplit("=", 1)[1]))
    settings.setdefault("spare", fx.SPARE)
    made, size = fx.link_clips(info, _reader, where, n, cancel=cancel, progress=progress, **settings)
    return made, where, size / 1e6


def fetch(url, folder, quality="1080p", cancel=None, progress=None, cookies=""):
    """Download one video. Returns (video file, subtitle file or None, warnings). Only subtitles the creator uploaded."""
    kind, address = parse(url)
    if kind != "video":
        raise core.ClipsError("That link is a playlist or channel. Pick videos from its list.")
    os.makedirs(folder, exist_ok=True)
    done, live = [], []

    def line(text):
        if "does not pass filter" in text and "is_live" in text:
            live.append(text)
        if text.startswith("clips-file|"):
            done.append(text[len("clips-file|"):])
        elif progress and text.startswith("clips-progress|"):
            progress(text.split("|", 1)[1].strip())
    ffmpeg_dir = os.path.dirname(fx.find_ffmpeg("ffmpeg"))
    problems = _run(["--no-playlist", "--match-filter", "!is_live", "--concurrent-fragments", "4", "--newline", "--progress", "--windows-filenames", "-f", QUALITY[quality],
                     "--ffmpeg-location", ffmpeg_dir, "-P", folder, "-o", "%(title).80s [%(id)s].%(ext)s",
                     "--write-subs", "--no-write-auto-subs", "--sub-langs", "en.*,-live_chat", "--convert-subs", "srt",
                     "--progress-template", "download:clips-progress|%(progress._default_template)s",
                     "--print", "after_move:clips-file|%(filepath)s", "--", address], cancel, line, cookies)
    if live:
        raise core.ClipsError("That stream is still live. Record it from the window, or fetch it after it ends.")
    if not done or not os.path.isfile(done[-1]):
        raise core.ClipsError("yt-dlp finished but no video file was saved.")
    stem = os.path.splitext(os.path.basename(done[-1]))[0]
    subs = sorted(f for f in os.listdir(folder) if f.startswith(stem + ".") and f.endswith(".srt"))
    return done[-1], (os.path.join(folder, subs[0]) if subs else None), problems


# ---- a stream that is live now ----
def live_folder(folder, url):
    """A new folder of its own for one recording, so its growing parts are easy to find."""
    video = parse(url)[1].rsplit("=", 1)[1]
    work = os.path.join(folder, "live-%s-%s" % (video, time.strftime("%Y%m%d-%H%M%S")))
    os.makedirs(work, exist_ok=True)
    return work


size_of, join_parts = fx.size_of, fx.join_parts      # shared with the Android app


def record(url, work, stop, progress=None, cookies=""):
    """Record a stream that is live now, from its start, until it ends or stop is set. Returns (video file, warnings)."""
    kind, address = parse(url)
    if kind != "video":
        raise core.ClipsError("That link is a playlist or channel.")
    problems = []

    def line(text):
        if progress and text.startswith("clips-progress|"):
            progress(text.split("|", 1)[1].strip())
    try:
        problems = _run(["--no-playlist", "--newline", "--progress", "--windows-filenames", "--live-from-start",
                         "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]",
                         "--ffmpeg-location", os.path.dirname(fx.find_ffmpeg("ffmpeg")), "-P", work,
                         "-o", "%(title).80s [%(id)s].%(ext)s",
                         "--progress-template", "download:clips-progress|%(progress._default_template)s",
                         "--", address], stop, line, cookies)
    except core.ClipsError as e:
        if not (stop is not None and stop.is_set()):
            if not size_of(work):
                raise
            problems = ["The recording ended early: %s" % e]
    return join_parts(work, "recorded"), problems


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
