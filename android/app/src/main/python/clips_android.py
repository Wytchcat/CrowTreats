"""The phone side of the clip engine: points the PC tool's own modules at the phone's ffmpeg. No network."""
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


def suggest(video, subs, listener):
    """Measure the video and return up to 20 suggestions, as JSON. listener.progress(done, of, what)."""
    global _cues
    m = fx.measure(video, cancel=CANCEL, progress=lambda done, of, what: listener.progress(float(done), float(of), what))
    cues, hint_times, hint_words, chat, notes = fx.load_inputs(video, m, subs or None, cancel=CANCEL)
    found = core.suggest(m, count=100000, hint_times=hint_times, hint_words=hint_words, chat=chat, cues=cues)
    if not found:
        raise core.ClipsError("Nothing to clip: no stretch fits the length range.")
    _cues = cues
    return json.dumps({"notes": notes, "clips": [{"start": c["start"], "end": c["end"], "why": c["why"]} for c in core.distinct(found, 20)]})


def cut(video, picks_json, shape, out_dir, listener):
    """Cut the ticked suggestions into out_dir; returns the file names as JSON."""
    picks = json.loads(picks_json)
    listener.progress(0.0, float(len(picks)), "Cutting clip 1 of %d" % len(picks))
    made, _ = fx.cut_clips(video, out_dir, picks, cues=_cues, reframe=shape, overwrite=True, cancel=CANCEL,
                           progress=lambda i, n: listener.progress(float(i), float(n), "Cut %d of %d" % (i, n)))
    return json.dumps(made)


def _lower_half(ff, path):
    """One grey frame's middle half (where the captions sit), small, to see whether they were drawn."""
    raw = path + ".gray"
    rc, _, err = fx._run([ff, "-nostdin", "-y", "-v", "error", "-ss", "2", "-i", path, "-frames:v", "1",
                          "-vf", "crop=iw:ih/2:0:ih/4,scale=270:240,format=gray", "-f", "rawvideo", raw])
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


def ytdlp_version():
    import yt_dlp.version
    return yt_dlp.version.__version__
