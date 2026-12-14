"""The only file in the clips tool that uses the network: get a video from YouTube with yt-dlp, and update yt-dlp.
Imported only when asked for. Not signed in unless the user picks a browser; then yt-dlp reads that browser's YouTube
session while it runs. No password is asked for or stored, and no cookie is written to a file by this tool.
No automatic subtitles, no user yt-dlp config."""
import atexit
import hashlib
import json
import os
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

NOTE = "Only fetch videos you own or have permission to use; YouTube's terms restrict downloading otherwise."
RELEASE = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/"
QUALITY = {"1080p": "bv*[height<=1080]+ba/b[height<=1080]", "best": "bv*+ba/b"}
_ID = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
BROWSERS = {"firefox": "Firefox", "edge": "Microsoft Edge", "chrome": "Google Chrome"}
SIGNIN_NOTE = ("Signed in: when you press Get, yt-dlp reads your YouTube sign-in from that browser on this computer and sends it "
               "only to YouTube. This app never sees your password and saves no copy. YouTube may restrict an account that "
               "downloads with other programs, so fetch only your own videos, one at a time. Choose Not signed in to stop.")
_running = set()


@atexit.register
def _stop_all():
    for p in list(_running):       # closing the app never leaves a download or a recording running
        if p.poll() is None:
            _stop(p)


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


def find_deno():
    """Deno (CLIPS_DENO, else the one installed beside the app), or None: yt-dlp then looks on PATH itself."""
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.environ.get("CLIPS_DENO"), os.path.join(here, "..", "deno", "deno.exe")):
        if p and os.path.isfile(p):
            return os.path.abspath(p)
    return None


def _env():
    """Deno keeps its cache beside itself, so removing the app removes it too."""
    deno = find_deno()
    return dict(os.environ, DENO_DIR=os.path.join(os.path.dirname(deno), "cache"), DENO_NO_UPDATE_CHECK="1") if deno else None


def _base(browser=""):
    if browser and browser not in BROWSERS:
        raise core.ClipsError("Unknown browser: %s" % browser)
    # signed in: read that browser's session, go gently, keep no cache
    who = ["--cookies-from-browser", browser, "--sleep-requests", "1", "--no-cache-dir"] if browser else ["--no-cookies-from-browser"]
    tool = find_ytdlp()
    run = [tool] if tool.lower().endswith(".exe") else [_python(), tool]       # the plain release and test stand-ins
    deno = find_deno()
    js = ["--js-runtimes", "deno:" + deno] if deno else []
    return run + ["--ignore-config", "--no-cookies"] + who + js + ["--no-plugin-dirs", "--encoding", "utf-8"]


def _stop(p):
    """yt-dlp starts helpers of its own, so the whole tree is stopped."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=fx.CREATE_NO_WINDOW)
    p.kill()


def explain(message, browser=""):
    """yt-dlp's sign-in and browser errors in plain words, with its own line kept after them."""
    low, name = message.lower(), BROWSERS.get(browser, "")
    why = None
    if browser and "could not copy" in low and "cookie" in low:
        why = "Close %s completely (also in the tray) and try again: it keeps its sign-in file locked while open." % name
    elif browser and ("dpapi" in low or "decrypt" in low):
        why = ("%s keeps its sign-in encrypted so that other programs cannot read it. Sign in to YouTube in Firefox "
               "and choose Firefox instead." % name)
    elif browser and "could not find" in low and "cookie" in low:
        why = "%s's sign-in was not found on this computer. Open %s, sign in to YouTube there, then try again." % (name, name)
    elif any(x in low for x in ("private video", "members-only", "members only", "confirm your age", "age-restricted", "not a bot",
                                "join this channel")):
        why = ("YouTube refused, even signed in: the account in %s may not watch this video, or the sign-in there has "
               "run out." % name if browser else
               "YouTube wants a sign-in for this (private, members-only, age-restricted or a robot check). "
               "Choose the browser you are signed in to under Sign in.")
    return "%s (yt-dlp: %s)" % (why, message) if why else message


def _run(args, cancel, on_line, browser=""):
    """Every output line goes to on_line; returns the error and warning lines. Cancel is noticed within half a second."""
    p = subprocess.Popen(_base(browser) + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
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
            raise core.ClipsError("YouTube fetch failed. " + (explain(errors[-1], browser) if errors else "yt-dlp gave no reason."))
    finally:
        if p.poll() is None:
            _stop(p)
        _running.discard(p)
        p.stdout.close()
    return problems


def listing(url, cancel=None, browser=""):
    """[{'url', 'title', 'seconds'}] for a playlist or channel. Nothing is downloaded."""
    kind, address = parse(url)
    if kind != "list":
        raise core.ClipsError("That link is a single video.")
    out = []
    _run(["--flat-playlist", "-J", "--", address], cancel, out.append, browser)
    try:
        entries = json.loads("\n".join(out))["entries"]
        found = [{"url": parse("https://www.youtube.com/watch?v=" + e["id"])[1], "title": e.get("title") or e["id"],
                  "seconds": e.get("duration") or 0} for e in entries]
    except (ValueError, KeyError, TypeError):
        raise core.ClipsError("The list of videos could not be read.")
    if not found:
        raise core.ClipsError("No videos were found there.")
    return found


def live_status(url, cancel=None, browser=""):
    """'is_live', 'is_upcoming', 'was_live', 'not_live'... Nothing is downloaded."""
    kind, address = parse(url)
    out = []
    _run(["--no-playlist", "--simulate", "--print", "clips-live|%(live_status)s", "--", address], cancel, out.append, browser)
    return next((x.split("|", 1)[1] for x in out if x.startswith("clips-live|")), "")


def fetch(url, folder, quality="1080p", cancel=None, progress=None, browser=""):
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
    problems = _run(["--no-playlist", "--match-filter", "!is_live", "--newline", "--progress", "--windows-filenames", "-f", QUALITY[quality],
                     "--ffmpeg-location", ffmpeg_dir, "-P", folder, "-o", "%(title).80s [%(id)s].%(ext)s",
                     "--write-subs", "--no-write-auto-subs", "--sub-langs", "en.*,-live_chat", "--convert-subs", "srt",
                     "--progress-template", "download:clips-progress|%(progress._default_template)s",
                     "--print", "after_move:clips-file|%(filepath)s", "--", address], cancel, line, browser)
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


def size_of(work):
    total = 0
    for name in os.listdir(work):
        try:
            total += os.path.getsize(os.path.join(work, name))
        except OSError:
            pass
    return total


def join_parts(work, label):
    """What has been recorded so far, as one playable file beside the work folder. Works while recording goes on:
    the parts are only read. label is 'so far' or 'recorded'."""
    parts = {}
    for name in sorted(os.listdir(work)):
        full = os.path.join(work, name)
        plain = name[:-5] if name.endswith(".part") else name
        stem, ext = os.path.splitext(plain)
        if "-Frag" in name or ext.lower() not in (".mp4", ".m4a", ".webm") or not os.path.getsize(full):
            continue
        front, dot, fmt = stem.rpartition(".f")
        key = fmt if dot and fmt.split("-")[0].isdigit() else ""
        if key not in parts or not name.endswith(".part"):
            parts[key] = (full, front if key else stem)
    nothing = core.ClipsError("Nothing usable has been recorded yet. Wait a little and try again.")
    if not parts:
        raise nothing
    chosen = [parts[""]] if "" in parts else [parts[k] for k in sorted(parts)][:2]      # a finished file, else video and audio
    title = chosen[0][1]
    n = 1
    while True:
        out = os.path.join(os.path.dirname(work), "%s (%s %d).mp4" % (title, label, n))
        if not os.path.exists(out):
            break
        n += 1
    if label == "recorded" and "" in parts and not chosen[0][0].endswith(".part"):      # ended by itself: move, don't double it
        os.replace(chosen[0][0], out)
        if not os.listdir(work):
            os.rmdir(work)
        return out
    cmd = [fx.find_ffmpeg("ffmpeg"), "-nostdin", "-y", "-v", "error"]
    for full, _ in chosen:
        cmd += ["-i", full]
    for i in range(len(chosen)):
        cmd += ["-map", "%d:v?" % i, "-map", "%d:a?" % i]
    tmp = out + ".tmp.mp4"
    r = subprocess.run(cmd + ["-c", "copy", "-shortest", tmp], capture_output=True, creationflags=fx.CREATE_NO_WINDOW)
    if r.returncode or not os.path.isfile(tmp) or not os.path.getsize(tmp):
        if os.path.exists(tmp):
            os.remove(tmp)
        raise nothing
    os.replace(tmp, out)
    return out


def record(url, work, stop, progress=None, browser=""):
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
                         "--", address], stop, line, browser)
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
