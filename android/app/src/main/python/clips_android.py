"""The phone side of the clip engine: points the PC tool's own modules at the phone's ffmpeg. No network."""
import os
import time

import clips_core as core
import clips_ffmpeg as fx


def setup(native_dir, lib_path, bin_dir):
    """ffmpeg and ffprobe ship as libffmpeg.so / libffprobe.so; give them their usual names in bin_dir."""
    os.makedirs(bin_dir, exist_ok=True)
    for name in ("ffmpeg", "ffprobe"):
        link = os.path.join(bin_dir, name)
        if os.path.islink(link):
            os.remove(link)          # the app's folder moves when the app is updated
        os.symlink(os.path.join(native_dir, "lib%s.so" % name), link)
    os.environ["CLIPS_FFMPEG_DIR"] = bin_dir
    os.environ["LD_LIBRARY_PATH"] = lib_path


def self_test(work):
    """Make a 100 s test video, then measure, suggest and cut it in every shape. Returns a text report."""
    os.makedirs(work, exist_ok=True)
    ff = fx.find_ffmpeg()
    src = os.path.join(work, "test.mp4")
    out = []
    t = time.time()
    rc, _, err = fx._run([ff, "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=100",
                          "-f", "lavfi", "-i", "sine=frequency=440:duration=100", "-af", "volume='if(lt(mod(t,7),1),0,1)':eval=frame",
                          "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", src])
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
        for name, c in (("plain", ()), ("captions", cues)):
            t = time.time()
            try:
                made, _ = fx.cut_clips(src, os.path.join(work, shape + "-" + name), picks, cues=c, reframe=shape, overwrite=True)
                out.append("cut %s %s: OK, %.1f s, %d bytes" % (shape, name, time.time() - t, os.path.getsize(made[0])))
            except core.ClipsError as e:
                out.append("cut %s %s: FAILED %s" % (shape, name, str(e)[-200:]))
    return "\n".join(out)


def ytdlp_version():
    import yt_dlp.version
    return yt_dlp.version.__version__
