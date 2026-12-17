"""For UpdateTest only: a made-up yt-dlp release, served from memory."""
import time
import hashlib
import importlib
import io
import json
import os
import shutil
import sys
import zipfile


def release(good):
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("yt_dlp/__init__.py", "from . import version\nclass utils: pass\n")
        f.writestr("yt_dlp/version.py", "__version__ = '2099.1.1'\n")
    data = b"#!/usr/bin/env python3\n" + z.getvalue()
    digest = hashlib.sha256(data if good else b"other").hexdigest()

    def open_url(url, timeout=0):
        return io.BytesIO(("%s  yt-dlp\n" % digest).encode() if url.endswith("SHA2-256SUMS") else data)
    return open_url


def fetcher():
    sys.modules.pop("clips_fetch", None)
    return importlib.import_module("clips_fetch")


def lists():
    """A made-up playlist: only real video ids become addresses, and a channel link is read at its videos page."""
    f = fetcher()
    asked = []

    class Fake:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download):
            asked.append(url)
            return {"entries": [{"id": "dQw4w9WgXcQ", "title": "One", "duration": 61}, {"id": "../../x", "title": "bad"}, None]}
    real = f.yt_dlp.YoutubeDL
    f.yt_dlp.YoutubeDL = Fake
    try:
        got = json.loads(f.listing("https://www.youtube.com/@someone/about"))
    finally:
        f.yt_dlp.YoutubeDL = real
    return "%s %s" % (asked[0], ["%s %s %d" % (v["url"], v["title"], v["seconds"]) for v in got])


def signed():
    """The sign-in is given to yt-dlp as a file, and the file is gone afterwards."""
    f = fetcher()
    seen = []

    class Fake:
        def __init__(self, opts):
            self.path = opts.get("cookiefile")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download):
            seen.append((self.path, self.path and open(self.path, encoding="utf-8").read()))
            return {"entries": [{"id": "dQw4w9WgXcQ"}]}
    real = f.yt_dlp.YoutubeDL
    f.yt_dlp.YoutubeDL = Fake
    try:
        f.listing("https://www.youtube.com/playlist?list=x", "made up")
        f.listing("https://www.youtube.com/playlist?list=x")
    finally:
        f.yt_dlp.YoutubeDL = real
    return "%s %s %s" % (seen[0][1], os.path.exists(seen[0][0]), seen[1][0])


def from_link(folder):
    """Two clips from a fragmented picture and sound on the phone, read by ranges as the real ones are. No network."""
    import json, os
    import clips_ffmpeg as fx
    ff = fx.find_ffmpeg()
    picture, voice = os.path.join(folder, "v.mp4"), os.path.join(folder, "a.m4a")
    shape = ["-movflags", "+dash+global_sidx+frag_keyframe", "-frag_duration", "4000000"]
    for args in (["-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=90", "-c:v", "mpeg4", "-g", "100"] + shape + [picture],
                 ["-f", "lavfi", "-i", "sine=d=90", "-af", "volume='if(lt(mod(t,9),1),0,1)':eval=frame", "-c:a", "aac"] + shape + [voice]):
        rc, _, err = fx._run([ff, "-nostdin", "-v", "error", "-y"] + args)
        assert rc == 0, err[-500:]

    def reader(fmt):
        def read(first, last):
            with open(fmt["url"], "rb") as f:
                f.seek(first)
                return f.read(last - first + 1)
        return read
    info = {"title": "t", "requested_formats": [{"url": picture, "vcodec": "avc1"}, {"url": voice, "vcodec": "none"}]}
    made, size = fx.link_clips(info, reader, os.path.join(folder, "out"), 2, min_len=8, max_len=12, reframe="blur")
    return "%d %s" % (len(made), all(os.path.getsize(m) > 0 for m in made))


def numbered():
    """Videos 2 to 3 of a listing, by number; no network is used for numbers."""
    import json
    videos = json.dumps([{"url": "u%d" % i, "live": i == 0} for i in range(6)])
    return fetcher().choose(videos, "2", "3", "", "", True, None)


def studio():
    """Only a secure YouTube or Google address is given the sign-in, redirects included."""
    f = fetcher()
    out = []
    for url in ("https://www.youtube.com/download_my_video?v=x", "https://r1.googlevideo.com/x",
                "http://www.youtube.com/x", "https://youtube.com.evil.example/x", "https://evilgoogle.com/x",
                "https://google.com@evil.example/x", "file:///x"):
        try:
            f._from_google(url)
            out.append("yes")
        except Exception:
            out.append("no")
    return " ".join(out)


def recording():
    """A made-up live stream that writes its picture and sound apart, as YouTube's does, until it is stopped."""
    import clips_ffmpeg as fx
    f = fetcher()
    base = os.path.dirname(f._updated_path()) + "-live"
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base)
    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    work = f.live_folder(url, base)

    class Fake:
        def __init__(self, opts):
            self.hook = opts["progress_hooks"][0]
            assert opts["live_from_start"]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def download(self, urls):
            ff = fx.find_ffmpeg()
            for name, source, codec in (("T.f137.mp4", "testsrc2=size=320x240:rate=25:duration=3", "mpeg4"),
                                        ("T.f140.m4a", "sine=duration=3", "aac")):
                rc, _, err = fx._run([ff, "-nostdin", "-v", "error", "-f", "lavfi", "-i", source, "-c", codec,
                                      "-f", "mp4", os.path.join(work, name + ".part")])
                assert rc == 0, err
            self.hook({"status": "downloading"})
            f.stop_recording()
            self.hook({"status": "downloading"})
            raise AssertionError("stop was ignored")

    class Listener:
        def progress(self, done, of, what):
            seen.append(done)
    seen = []
    real = f.yt_dlp.YoutubeDL
    f.yt_dlp.YoutubeDL = Fake
    try:
        got = json.loads(f.record(url, work, Listener()))
    finally:
        f.yt_dlp.YoutubeDL = real
    info = fx.probe(got["video"])
    out = "%s|%s|%d|%s|%s" % (os.path.basename(got["video"]), got["problem"], round(info["duration"]), info["has_audio"],
                              bool(seen and seen[0] > 0))
    shutil.rmtree(base, ignore_errors=True)
    return out


def scheduled(folder):
    """An upload against a stand-in for YouTube: private, timed, noted once, and the next time is clear of it."""
    import clips_android as phone
    path = os.path.join(folder, "c.mp4")
    with open(path, "wb") as f:
        f.write(b"x" * 1000)
    seen = []

    class Reply:
        def __init__(self, body, headers):
            self.body, self.headers = body, headers

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def youtube(request, timeout=60):
        seen.append(request)
        if request.get_method() == "POST":
            return Reply(b"", {"Location": "https://www.googleapis.com/upload/there"})
        return Reply(b'{"id": "abc"}', {})

    class Quiet:
        def progress(self, *a):
            pass
    first = int(time.time()) // 3600 * 3600 + 7200
    phone.upload("token", path, "T <1>", first, False, folder, "k", Quiet(), youtube)
    meta = json.loads(seen[0].data)
    times = json.loads(phone.upload_times(folder, first, 4, 2))
    return "%s %s %s %s %s" % (meta["snippet"]["title"], meta["status"]["privacyStatus"],
                              meta["status"]["selfDeclaredMadeForKids"], phone.uploaded(folder),
                              [(t - first) // 3600 for t in times])


def run():
    folder = os.path.dirname(fetcher()._updated_path())
    shutil.rmtree(folder, ignore_errors=True)
    out = []
    f = fetcher()
    try:
        f.update(release(False))
        out.append("bad accepted")
    except Exception:
        out.append("bad refused, %s" % f.version())
    got = json.loads(f.update(release(True)))
    out.append("good %s %s" % (got["changed"], got["version"]))
    out.append("again %s" % json.loads(f.update(release(True)))["changed"])
    out.append("reloaded %s" % fetcher().version())
    with open(f._updated_path(), "wb") as broken:
        broken.write(b"not a zip")
    out.append("damaged %s" % fetcher().version())
    shutil.rmtree(folder, ignore_errors=True)
    fetcher()
    return "; ".join(out)
