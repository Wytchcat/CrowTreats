"""Get a YouTube video with yt-dlp. The only module in the app that uses the network.
Not signed in unless the user signs in, in the app's own page, for that one fetch. Subtitles only if the creator
uploaded them."""
import contextlib
import datetime
import glob
import hashlib
import importlib
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.error
import threading
import time
import urllib.parse
import urllib.request
import zipfile
import zipimport

import clips_android as engine
import clips_core as core
import clips_ffmpeg as fx

RELEASE = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/"
LIMIT = 40_000_000          # the plain-Python release is a few MB


def _updated_path():
    """Where the app keeps a newer yt-dlp it downloaded: in its own private folder."""
    return os.path.join(os.path.dirname(os.environ["CLIPS_FFMPEG_DIR"]), "ytdlp", "yt-dlp")


def _numbers(version):
    return tuple(int(n) for n in re.findall(r"\d+", version))


def _zip_version(path):
    with zipfile.ZipFile(path) as z:
        return re.search(r"__version__\s*=\s*'([^']+)'", z.read("yt_dlp/version.py").decode()).group(1)


def _forget(path):
    """Drop every loaded part of yt-dlp, so the next import reads it afresh."""
    for name in [n for n in sys.modules if n == "yt_dlp" or n.startswith("yt_dlp.")]:
        del sys.modules[name]
    while path in sys.path:
        sys.path.remove(path)
    sys.path_importer_cache.pop(path, None)
    zipimport._zip_directory_cache.pop(path, None)
    importlib.invalidate_caches()


def _load():
    """The yt-dlp downloaded later, if it is there and newer than the one inside the app; else the app's own."""
    path = _updated_path()
    _forget(path)
    import yt_dlp
    if os.path.isfile(path):
        try:
            if _numbers(_zip_version(path)) > _numbers(yt_dlp.version.__version__):
                _forget(path)
                sys.path.insert(0, path)
                import yt_dlp
        except Exception:            # a damaged file must not stop fetching: fall back to the app's own
            _forget(path)
            os.remove(path)
            import yt_dlp
    return yt_dlp


yt_dlp = _load()


def version():
    return yt_dlp.version.__version__


def update(open_url=urllib.request.urlopen):
    """Download the official newest yt-dlp and use it only if its published SHA-256 matches. Returns JSON
    {version, changed}."""
    global yt_dlp
    path = _updated_path()

    def get(name):
        with open_url(RELEASE + name, timeout=60) as r:
            data = r.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise core.ClipsError("yt-dlp could not be updated: the download is far bigger than expected.")
        return data
    before = version()
    try:
        sums = dict(reversed(x.split()) for x in get("SHA2-256SUMS").decode("ascii").splitlines() if len(x.split()) == 2)
        want = sums["yt-dlp"].lower()
        if os.path.isfile(path):
            with open(path, "rb") as f:
                if hashlib.sha256(f.read()).hexdigest() == want:
                    return json.dumps({"version": before, "changed": False})
        data = get("yt-dlp")
        if hashlib.sha256(data).hexdigest() != want:
            raise core.ClipsError("The download did not match its published checksum, so yt-dlp was not changed.")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".new", "wb") as f:
            f.write(data)
        if _numbers(_zip_version(path + ".new")) <= _numbers(before):
            os.remove(path + ".new")
            return json.dumps({"version": before, "changed": False})
        os.replace(path + ".new", path)
    except (OSError, KeyError, ValueError, AttributeError, zipfile.BadZipFile) as e:
        raise core.ClipsError("yt-dlp could not be updated: %s" % e)
    yt_dlp = _load()
    _looked.clear()
    return json.dumps({"version": version(), "changed": True})

FORMATS = {  # H.264 and AAC first: every phone can play them and they decode fastest
    "1080p": "bv*[height<=1080][vcodec^=avc]+ba[acodec^=mp4a]/bv*[height<=1080][vcodec!^=av01]+ba/b[height<=1080]",
    "720p": "bv*[height<=720][vcodec^=avc]+ba[acodec^=mp4a]/bv*[height<=720][vcodec!^=av01]+ba/b[height<=720]",
    "best": "bv*[vcodec!^=av01]+ba/b",      # AV1 is left out: this ffmpeg cannot read it without a helper library
}


STOP = threading.Event()       # ends a live recording; what was recorded is kept
LOW_DISK = 10 ** 9             # a recording stops by itself before the phone is full
_looked = {}      # (url, quality) -> what look() found, so fetching does not ask YouTube twice
LIVE = {"is_upcoming": "That stream has not started yet."}


def _size(info):
    """Bytes YouTube's answer suggests the download will be, or 0 if it does not say."""
    total = 0
    for f in info.get("requested_formats") or [info]:
        n = f.get("filesize") or f.get("filesize_approx") or (f.get("tbr") or 0) * 125 * (info.get("duration") or 0)
        if not n:
            return 0
        total += n
    return int(total)


@contextlib.contextmanager
def _signed(opts, cookies):
    """cookies is cookies.txt text from the app's own sign-in page, or "". It is a file only while this one run of
    yt-dlp lasts."""
    if not cookies:
        yield opts
        return
    folder = tempfile.mkdtemp(prefix="signin-")
    try:
        path = os.path.join(folder, "cookies.txt")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(cookies)
        yield dict(opts, cookiefile=path, sleep_interval_requests=1)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _explain(e):
    if "not a bot" in str(e) or "Sign in" in str(e) or "members" in str(e).lower() or "Private video" in str(e):
        return core.ClipsError("YouTube wants a sign-in for this, or the account signed in may not watch it. Tick "
                               "Sign in to YouTube and try again.")
    return core.ClipsError("YouTube did not give the video: %s" % str(e).replace("ERROR: ", "")[-300:])


GOOGLE = ("youtube.com", "google.com", "googlevideo.com", "googleusercontent.com")


def _from_google(url):
    """The address, if it is a secure one of YouTube's or Google's; a signed-in request goes nowhere else."""
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not any(host == d or host.endswith("." + d) for d in GOOGLE):
        raise core.ClipsError("That download is not from YouTube, so it was not taken.")
    return url


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _from_google(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def studio_download(url, cookie, agent, name, folder, listener):
    """The file YouTube Studio offered in the app's page (the owner's own video). Returns the saved path."""
    name = re.sub(r"[^\w .()\[\]-]", "_", name).strip(" .")[-80:] or "video"
    stem, ext = os.path.splitext(name)
    if ext.lower() not in (".mp4", ".mov", ".mkv", ".webm"):
        stem, ext = name, ".mp4"
    os.makedirs(folder, exist_ok=True)
    path, n = os.path.join(folder, stem + ext), 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, "%s (%d)%s" % (stem, n, ext))
    request = urllib.request.Request(_from_google(url), headers={"Cookie": cookie, "User-Agent": agent})
    part = path + ".part"
    try:
        with urllib.request.build_opener(_Redirects).open(request, timeout=60) as r, open(part, "wb") as f:
            if "text/html" in r.headers.get("Content-Type", ""):
                raise core.ClipsError("YouTube sent a web page, not the video. Try the download again.")
            total, done = int(r.headers.get("Content-Length") or 0), 0
            while True:
                data = r.read(262144)
                if not data:
                    break
                if engine.CANCEL.is_set():
                    raise core.ClipsError("Cancelled.")
                if shutil.disk_usage(folder).free < LOW_DISK:
                    raise core.ClipsError("The phone is nearly full, so the download was stopped.")
                f.write(data)
                done += len(data)
                listener.progress(float(done), float(total), "Downloading: %d MB" % (done // 1000000))
        if not done or (total and done < total):
            raise core.ClipsError("The download ended early. Try again.")
        os.replace(part, path)
    except OSError as e:
        raise core.ClipsError("The download failed: %s" % e)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return path


def listing(url, cookies=""):
    """The videos of a playlist or channel as JSON [{url, title, seconds}]; nothing is downloaded. url is the plain
    link SharedLink made. Each video's address is rebuilt from its id, never passed through."""
    if "/@" in url or "/channel/" in url or "/c/" in url or "/user/" in url:
        parts = url.split("youtube.com/", 1)[1].split("/")
        size = 1 if parts[0].startswith("@") else 2
        tab = parts[size] if parts[size:size + 1] and parts[size] in ("videos", "streams", "shorts") else "videos"
        url = "https://www.youtube.com/%s/%s" % ("/".join(parts[:size]), tab)
    opts = {"extract_flat": True, "quiet": True, "cachedir": False, "playlistend": 2000}
    try:
        with _signed(opts, cookies) as signed, yt_dlp.YoutubeDL(signed) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as e:
        raise _explain(e)
    found = []
    for e in info.get("entries") or []:
        video = (e or {}).get("id") or ""
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
            found.append({"url": "https://www.youtube.com/watch?v=" + video, "title": e.get("title") or video,
                          "seconds": int(e.get("duration") or 0),
                          "live": e.get("live_status") in ("is_live", "is_upcoming")})
    if not found:
        raise core.ClipsError("No videos were found there.")
    return json.dumps(found)


def video_day(url, cookies=""):
    """The day one video was streamed or published, as this phone's date. Nothing is downloaded."""
    opts = {"quiet": True, "cachedir": False, "noplaylist": True}
    try:
        with _signed(opts, cookies) as signed, yt_dlp.YoutubeDL(signed) as ydl:
            info = ydl.extract_info(url, download=False, process=False)
    except yt_dlp.utils.DownloadError as e:
        raise _explain(e)
    stamp, day = info.get("release_timestamp") or info.get("timestamp"), info.get("upload_date") or ""
    if stamp:
        return datetime.date.fromtimestamp(int(stamp))
    if len(day) == 8 and day.isdigit():
        return datetime.date(int(day[:4]), int(day[4:6]), int(day[6:]))
    raise core.ClipsError("YouTube did not say the date of a video, so dates could not be used. Use numbers instead.")


def choose(videos, first, last, start, end, newest_first, listener, cookies=""):
    """Which videos of a listing (its JSON) were asked for by number or date; returns JSON indexes."""
    looked = []

    def day_of(video):
        if engine.CANCEL.is_set():
            raise core.ClipsError("Cancelled.")
        looked.append(1)
        listener.progress(0.0, 0.0, "Checking dates (%d looked up)" % len(looked))
        return video_day(video["url"], cookies)
    return json.dumps(core.choose_videos(json.loads(videos), first, last, start, end, day_of, bool(newest_first)))


def _reader(fmt):
    """read(first, last) for one of the addresses yt-dlp gave: a secure one of YouTube's or Google's, nothing else."""
    url, headers = _from_google(fmt.get("url") or ""), dict(fmt.get("http_headers") or {})
    opener = urllib.request.build_opener(_Redirects)

    def read(first, last):
        request = urllib.request.Request(url, headers=dict(headers, Range="bytes=%d-%d" % (first, last)))
        for attempt in (1, 2, 3):
            try:
                with opener.open(request, timeout=60) as r:
                    return r.read()
            except urllib.error.HTTPError as e:
                if e.code == 416:
                    return b""      # past the end
                raise core.ClipsError("YouTube refused part of the video (%d). Untick Only fetch the clips." % e.code)
            except OSError as e:
                if attempt == 3:
                    raise core.ClipsError("The download failed: %s" % e)
                time.sleep(2)
    return read


def clips_only(url, quality, out_dir, options, shape, n, listener, cookies=""):
    """The best n clips of one video, without fetching the whole of it. Returns JSON {files, title, mb}."""
    o = json.loads(options)
    picture = "bv*[height<=%d][ext=mp4][protocol=https]" % (720 if quality == "720p" else 1080)
    opts = {"format": "%s[vcodec^=avc]+ba[ext=m4a][protocol=https]/%s[vcodec!^=av01]+ba[ext=m4a][protocol=https]" % (picture, picture),
            "noplaylist": True, "quiet": True, "cachedir": False, "writesubtitles": True, "writeautomaticsub": False,
            "subtitleslangs": ["en.*", "-live_chat"], "subtitlesformat": "vtt/srt/best"}
    listener.progress(0.0, 0.0, "Looking up the video")
    try:
        with _signed(opts, cookies) as signed, yt_dlp.YoutubeDL(signed) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as e:
        raise _explain(e)
    if info.get("live_status") in ("is_live", "is_upcoming"):
        raise core.ClipsError("That stream is not over. Untick Only fetch the clips to record it.")
    made, size = fx.link_clips(info, _reader, out_dir, int(n), preset=o["preset"], weights=o["weights"],
                               min_len=float(o["min_len"]), max_len=float(o["max_len"]), spread=bool(o["spread"]),
                               reframe=shape, cancel=engine.CANCEL,
                               progress=lambda done, of, what: listener.progress(float(done), float(of), what))
    return json.dumps({"files": made, "title": info.get("title") or "video", "mb": size // 1000000})


def look(url, quality, cookies=""):
    """What fetching would get, without downloading: JSON {title, seconds, bytes, live}. A stream that has not
    started is refused; one that is live now is recorded, not fetched."""
    opts = {"format": FORMATS[quality], "noplaylist": True, "quiet": True, "cachedir": False}
    try:
        with _signed(opts, cookies) as signed, yt_dlp.YoutubeDL(signed) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as e:
        raise _explain(e)
    if info.get("live_status") in LIVE:
        raise core.ClipsError(LIVE[info["live_status"]])
    _looked.clear()
    _looked[(url, quality)] = info
    live = info.get("live_status") == "is_live"
    if live:
        _looked.clear()
    return json.dumps({"title": info.get("title") or "", "seconds": int(info.get("duration") or 0), "bytes": _size(info),
                       "live": live})


def live_folder(url, folder):
    """A new folder of its own for one recording."""
    video = re.fullmatch(r"https://www\.youtube\.com/watch\?v=([A-Za-z0-9_-]{11})", url).group(1)
    work = os.path.join(folder, "live-%s-%s" % (video, time.strftime("%Y%m%d-%H%M%S")))
    os.makedirs(work, exist_ok=True)
    return work


def stop_recording():
    STOP.set()


def so_far(work):
    """A playable copy of what is recorded, while the recording goes on."""
    return fx.join_parts(work, "so far")


def record(url, work, listener, cookies=""):
    """Record a stream that is live now, from its start, until it ends or stop_recording is called.
    Returns JSON {video, problem}."""
    STOP.clear()

    def hook(d):
        if shutil.disk_usage(work).free < LOW_DISK:
            STOP.set()
        if STOP.is_set():
            raise yt_dlp.utils.DownloadCancelled("Stopped.")
        listener.progress(float(fx.size_of(work)), 0.0, "")

    opts = {
        "format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]", "live_from_start": True, "noplaylist": True,
        "quiet": True, "noprogress": True, "cachedir": False,
        "concurrent_fragment_downloads": 4,       # streams that come in pieces are fetched four at a time
        "outtmpl": os.path.join(work, "%(title).80B [%(id)s].%(ext)s"),
        "ffmpeg_location": os.environ["CLIPS_FFMPEG_DIR"], "progress_hooks": [hook],
    }
    problem = ""
    try:
        with _signed(opts, cookies) as signed, yt_dlp.YoutubeDL(signed) as ydl:
            ydl.download([url])
    except Exception as e:
        if not STOP.is_set():
            if not fx.size_of(work):
                raise _explain(e)
            problem = "The recording ended early: %s" % str(e).replace("ERROR: ", "")[-200:]
    return json.dumps({"video": fx.join_parts(work, "recorded"), "problem": problem})


def fetch(url, folder, quality, listener, cookies=""):
    """url is the plain link of one video (SharedLink made it), already looked up. Returns JSON {video, subs, title}."""
    os.makedirs(folder, exist_ok=True)

    def hook(d):
        if engine.CANCEL.is_set():
            raise yt_dlp.utils.DownloadCancelled("Cancelled.")
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            listener.progress(float(done), float(total), "Fetching: %d MB" % (done // 1000000))

    opts = {
        "format": FORMATS[quality], "noplaylist": True, "quiet": True, "noprogress": True, "cachedir": False,
        "outtmpl": os.path.join(folder, "%(title).80B [%(id)s].%(ext)s"),
        "ffmpeg_location": os.environ["CLIPS_FFMPEG_DIR"], "progress_hooks": [hook],
        "writesubtitles": True, "writeautomaticsub": False, "subtitleslangs": ["en.*", "-live_chat"],
        "postprocessors": [{"key": "FFmpegSubtitlesConvertor", "format": "srt", "when": "before_dl"}],
    }
    listener.progress(0.0, 0.0, "Fetching the video")
    if (url, quality) not in _looked:
        look(url, quality, cookies)
    try:
        with _signed(opts, cookies) as signed, yt_dlp.YoutubeDL(signed) as ydl:
            info = ydl.process_ie_result(_looked.pop((url, quality)), download=True)
    except yt_dlp.utils.DownloadCancelled:
        raise core.ClipsError("Cancelled.")
    except yt_dlp.utils.DownloadError as e:
        raise _explain(e)
    video = info["requested_downloads"][0]["filepath"]
    srt = sorted(glob.glob(glob.escape(os.path.splitext(video)[0]) + "*.srt"))
    return json.dumps({"video": video, "subs": srt[0] if srt else "", "title": info.get("title") or ""})
