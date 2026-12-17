"""The phone side of the clip engine: points the PC tool's own modules at the phone's ffmpeg. No network of its own;
uploading goes through the PC's clips_upload."""
import datetime as dt
import json
import os
import shutil
import threading
import time

import clips_core as core
import clips_ffmpeg as fx

CANCEL = threading.Event()
_cues = []


def setup(native_dir, bin_dir):
    """ffmpeg and ffprobe ship as libffmpeg.so / libffprobe.so; give them their usual names in bin_dir.
    They are the app's own LGPL build (android/ffmpeg): the phone's hardware H.264 encoder and a Gaussian blur stand in
    for the PC's x264 and box blur, and captions use a copy of the phone's Roboto font."""
    os.makedirs(bin_dir, exist_ok=True)
    for name in ("ffmpeg", "ffprobe"):
        link = os.path.join(bin_dir, name)
        if os.path.islink(link):
            os.remove(link)          # the app's folder moves when the app is updated
        os.symlink(os.path.join(native_dir, "lib%s.so" % name), link)
    os.environ["CLIPS_FFMPEG_DIR"] = bin_dir
    fx.VIDEO_ENCODE = ["-c:v", "h264_mediacodec", "-ndk_codec", "1", "-ndk_async", "1", "-b:v", "8M", "-pix_fmt", "nv12"]
    fx.BLUR = "gblur=sigma=12"
    fonts = os.path.join(bin_dir, "fonts")      # only this one font: loading every phone font would take much memory
    os.makedirs(fonts, exist_ok=True)
    for name in ("Roboto-Regular.ttf", "RobotoStatic-Regular.ttf", "DroidSans.ttf"):
        if os.path.isfile("/system/fonts/" + name):
            shutil.copyfile("/system/fonts/" + name, os.path.join(fonts, "caption.ttf"))
            break
    fx.SUBS_OPTIONS = ":fontsdir='%s'" % fonts
    fx.SUBS_STYLE = ",FontName=Roboto"


def start_job():
    CANCEL.clear()


def cancel():
    CANCEL.set()


def defaults():
    """What the options start as, taken from the PC tool's own presets."""
    return json.dumps({"presets": core.PRESETS, "default": core.DEFAULT_PRESET})


def read_weights(path):
    """A weights file, as on the PC: only the known signals are taken."""
    try:
        with open(path, encoding="utf-8") as f:
            w = {k: float(v) for k, v in json.load(f).items() if k in core.PRESETS[core.DEFAULT_PRESET]}
    except (OSError, ValueError, TypeError, AttributeError):
        raise core.ClipsError("That file is not a weights file, so nothing was changed.")
    return json.dumps(w)


def suggest(video, subs, hints, chat, options, listener):
    """Measure the video and return suggestions, as JSON. options holds preset, weights, min_len, max_len, count and
    spread, as the PC window passes them. listener.progress(done, of, what)."""
    global _cues
    o = json.loads(options)
    count = int(o["count"])
    m = fx.measure(video, cancel=CANCEL, progress=lambda done, of, what: listener.progress(float(done), float(of), what))
    cues, hint_times, hint_words, times, notes = fx.load_inputs(video, m, subs or None, hints or None, chat or None, cancel=CANCEL)
    found = core.distinct(core.suggest(m, preset=o["preset"], weights=o["weights"], min_len=float(o["min_len"]),
                                       max_len=float(o["max_len"]), spread=bool(o["spread"]), hint_times=hint_times,
                                       hint_words=hint_words, chat=times, cues=cues,
                                       count=count if o["spread"] else 100000), count)
    if not found:
        raise core.ClipsError("Nothing to clip: no stretch fits the length range.")
    _cues = cues
    ticked = [c["rank"] for c in core.pick_best([c for c in found if not c["sig"]["flashing"]], 5)]
    return json.dumps({"notes": notes, "ticked": ticked,
                       "clips": [{"start": c["start"], "end": c["end"], "why": c["why"], "overlaps": c["overlaps"],
                                  "flashing": bool(c["sig"]["flashing"])} for c in found]})


def flashing(video, start, end):
    """True when the stretch start..end of video has fast enough scene changes to warn about (after a trim)."""
    rc, out, _ = fx._run([fx.find_ffmpeg(), "-nostdin", "-v", "error", "-ss", "%.3f" % start, "-t", "%.3f" % (end - start),
                          "-i", video, "-an", "-vf", "select='gt(scene,0.3)',metadata=print:file=-", "-f", "null", "-"], CANCEL)
    if rc != 0:
        raise core.ClipsError("That stretch could not be read.")
    return core.flashes(fx.parse_scenes(out))


def cut(video, picks_json, shape, out_dir, listener):
    """Cut the ticked suggestions into out_dir; returns the file names as JSON."""
    picks = json.loads(picks_json)
    listener.progress(0.0, float(len(picks)), "Cutting clip 1 of %d" % len(picks))
    made, _ = fx.cut_clips(video, out_dir, picks, cues=_cues, reframe=shape, overwrite=True, cancel=CANCEL,
                           progress=lambda i, n: listener.progress(float(i), float(n), "Cut %d of %d" % (i, n)))
    return json.dumps(made)


def auto(video, subs, options, shape, out_dir, n, listener):
    """For a batch: cut the best n clips of one video into out_dir; returns the file names as JSON."""
    o = json.loads(options)
    made, _ = fx.auto_clips(video, subs or None, out_dir, int(n), preset=o["preset"], weights=o["weights"],
                            min_len=float(o["min_len"]), max_len=float(o["max_len"]), spread=bool(o["spread"]),
                            reframe=shape, cancel=CANCEL,
                            progress=lambda done, of, what: listener.progress(float(done), float(of), what))
    return json.dumps(made)


def _lower_half(ff, path):
    """One grey frame's lower half (where the captions sit), small, to see whether they were drawn."""
    raw = path + ".gray"
    rc, _, err = fx._run([ff, "-nostdin", "-y", "-v", "error", "-ss", "2", "-i", path, "-frames:v", "1",
                          "-vf", "crop=iw:ih/2:0:ih/2,scale=270:240,format=gray", "-f", "rawvideo", raw])
    if rc != 0:
        raise core.ClipsError("frame: " + err[-300:])
    with open(raw, "rb") as f:
        data = f.read()
    os.remove(raw)
    return data


def make_test_video(path, seconds=100):
    """For the on-device tests only: moving picture, a tone with a pause every 7 seconds."""
    rc, _, err = fx._run([fx.find_ffmpeg(), "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i",
                          "testsrc2=size=640x360:rate=25:duration=%d" % seconds, "-f", "lavfi", "-i", "sine=frequency=440:duration=%d" % seconds,
                          "-af", "volume='if(lt(mod(t,7),1),0,1)':eval=frame", "-c:v", "mpeg4", "-q:v", "4", "-c:a", "aac",
                          "-shortest", path])
    if rc != 0:
        raise core.ClipsError("test video: " + err[-500:])


def self_test(work):
    """Make a 100 s test video, then measure, suggest and cut it in every shape. Returns a text report."""
    os.makedirs(work, exist_ok=True)
    ff = fx.find_ffmpeg()
    src = os.path.join(work, "test.mp4")
    out = []
    t = time.time()
    rc, _, err = fx._run([ff, "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=100",
                          "-f", "lavfi", "-i", "sine=frequency=440:duration=100", "-af", "volume='if(lt(mod(t,7),1),0,1)':eval=frame",
                          "-c:v", "mpeg4", "-q:v", "4", "-c:a", "aac", "-shortest", src])
    if rc != 0:
        raise core.ClipsError("test video: " + err[-500:])
    out.append("made 100 s 360p test video in %.1f s" % (time.time() - t))
    t = time.time()
    m = fx.measure(src)
    out.append("measured in %.1f s: %d silences, %d loudness points" % (time.time() - t, len(m["silences"]), len(m["loudness"])))
    sug = core.suggest(m, count=100000)
    picks = core.pick_best(sug, 1)
    out.append("%d suggestions; best: %.1f-%.1f %s" % (len(sug), picks[0]["start"], picks[0]["end"], picks[0]["why"]))
    cues = core.parse_subtitles("1\n00:00:00,000 --> 00:01:40,000\nCaption test\n")
    for shape in ("blur", "crop", "stack"):
        looks = {}
        for name, c in (("plain", ()), ("captions", cues)):
            t = time.time()
            try:
                made, _ = fx.cut_clips(src, os.path.join(work, shape + "-" + name), picks, cues=c, reframe=shape, overwrite=True)
                out.append("cut %s %s: OK, %.1f s, %d bytes" % (shape, name, time.time() - t, os.path.getsize(made[0])))
                looks[name] = _lower_half(ff, made[0])
            except core.ClipsError as e:
                out.append("cut %s %s: FAILED %s" % (shape, name, str(e)[-200:]))
        if len(looks) == 2:      # many pixels must differ strongly where the caption sits
            changed = sum(1 for a, b in zip(looks["plain"], looks["captions"]) if abs(a - b) > 80)
            out.append("captions %s %s: %d pixels differ" % (shape, "drawn" if changed > 150 else "FAILED", changed))
    return "\n".join(out)


def upload_times(folder, start, hours, count):
    """When the next count uploads go public (seconds since 1970), hours apart from start, clear of those in folder."""
    import clips_upload as up
    taken = [dt.datetime.fromisoformat(v["publish_at"]) for v in up.read_uploaded(folder).values()]
    at = dt.datetime.fromtimestamp(float(start)).astimezone()
    return json.dumps([int(t.timestamp()) for t in up.slots(at, int(hours), int(count), taken)])


def uploaded(folder):
    """The keys of the clips already sent."""
    import clips_upload as up
    return json.dumps(list(up.read_uploaded(folder)))


def upload(token, path, title, at, made_for_kids, folder, key, listener, open_url=None):
    """One clip to the signed-in channel, private until the time at; noted in folder under key."""
    import clips_upload as up
    when = dt.datetime.fromtimestamp(float(at), dt.timezone.utc)
    extra = {"open_url": open_url} if open_url else {}
    video = up.upload(token, path, title, when, bool(made_for_kids), CANCEL,
                      lambda got, size: listener.progress(float(got), float(size), "Uploading " + title), **extra)
    up.note_uploaded(folder, key, video, when)


def ytdlp_version():
    import yt_dlp.version
    return yt_dlp.version.__version__
