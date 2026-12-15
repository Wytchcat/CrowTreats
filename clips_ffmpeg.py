"""Clips tool, the ffmpeg side: measure, build cut commands, cut. No AI, no network, original never touched."""
import json
import os
import re
import shutil
import subprocess
import tempfile

import clips_core as core

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# how clips are encoded and captioned here; the Android app sets its own (its ffmpeg is LGPL, without x264 or boxblur)
VIDEO_ENCODE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
BLUR = "boxblur=8:4"
SUBS_OPTIONS = ""       # more options for the subtitles filter
SUBS_STYLE = ""         # more of the caption style


def find_ffmpeg(name="ffmpeg"):
    """In the folder CLIPS_FFMPEG_DIR names, if it is set; else the one installed beside the app; else on the PATH."""
    folder = os.environ.get("CLIPS_FFMPEG_DIR")
    if not folder:
        beside = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ffmpeg", "bin")
        folder = beside if os.path.isdir(beside) else None
    p = shutil.which(name, path=folder) if folder else shutil.which(name)
    if not p:
        raise core.ClipsError("%s was not found. Set CLIPS_FFMPEG_DIR to the folder that holds it, or put it on the PATH." % name)
    return p


def _run(cmd, cancel=None):
    if cancel is not None and cancel.is_set():
        raise core.ClipsError("Cancelled.")
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW)
    out = err = None
    while True:
        try:
            out, err = p.communicate(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel.is_set():
                p.kill(); p.communicate()
                raise core.ClipsError("Cancelled.")
    return p.returncode, out, err


# ---- parsing ffmpeg's text output (pure, tested against recorded output) ----
def parse_silences(stderr, duration):
    out, start = [], None
    for ln in stderr.splitlines():
        m = re.search(r"silence_start: (-?[\d.]+)", ln)
        if m:
            start = max(0.0, float(m.group(1)))
        m = re.search(r"silence_end: ([\d.]+)", ln)
        if m and start is not None:
            out.append((start, float(m.group(1)))); start = None
    if start is not None:
        out.append((start, duration))
    return out


def parse_loudness(text):
    """ametadata print output -> [(t, dB)]; -inf becomes -120."""
    out, t = [], None
    for ln in text.splitlines():
        m = re.search(r"pts_time:([\d.]+)", ln)
        if m:
            t = float(m.group(1))
        m = re.search(r"RMS_level=(\S+)", ln)
        if m and t is not None:
            v = m.group(1)
            out.append((t, -120.0 if v in ("-inf", "inf", "nan") else float(v))); t = None
    return out


def parse_scenes(text):
    return [float(m.group(1)) for m in re.finditer(r"pts_time:([\d.]+)", text)]


def probe(path):
    rc, out, err = _run([find_ffmpeg("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path])
    if rc != 0:
        raise core.ClipsError("This file could not be read as a video, so it was left alone.")
    d = json.loads(out)
    streams = d.get("streams", [])
    if not any(s.get("codec_type") == "video" for s in streams):
        raise core.ClipsError("This file has no picture, so it was left alone.")
    try:
        dur = float(d["format"]["duration"])
    except (KeyError, ValueError):
        raise core.ClipsError("The video's length could not be read.")
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]
    return {"duration": dur, "has_audio": any(s.get("codec_type") == "audio" for s in streams),
            "subtitle_tracks": len(subs)}


# Ways to decode for the scene pass, fastest first. Intel graphics decodes and shrinks without the pictures ever
# leaving the card (several times faster on 4K); "auto" uses any card for decoding, or plain software.
SCENE_PATHS = ((["-hwaccel", "qsv", "-hwaccel_output_format", "qsv"], "vpp_qsv=w=640:h=360,hwdownload,format=nv12,"),
               (["-hwaccel", "auto"], ""))
PIECE = 600.0       # seconds; long videos are done in pieces so progress shows and Cancel is quick


def find_scenes(path, duration, threshold, cancel, step):
    ff, paths, scenes, start = find_ffmpeg(), list(SCENE_PATHS), [], 0.0
    while start < duration:
        step(1 + start / duration, 2, "Finding scene cuts (%d%%)" % (100 * start / duration))
        pre, shrink = paths[0]
        rc, out, _ = _run([ff, "-nostdin", "-v", "error"] + pre + ["-ss", "%.3f" % start, "-t", "%.3f" % PIECE, "-i", path,
                           "-an", "-vf", shrink + "select='gt(scene,%g)',metadata=print:file=-" % threshold,
                           "-f", "null", "-"], cancel)
        if rc != 0 and len(paths) > 1:
            del paths[0]        # this computer or this video can't do it that way: use the next for the rest
            continue
        scenes += [round(start + t, 3) for t in parse_scenes(out)]
        start += PIECE
    return scenes


def measure(path, cancel=None, silence_db=-35, silence_min=0.4, scene_threshold=0.3, progress=None):
    """progress(done, of, what) is called before each measuring pass."""
    step = progress or (lambda *a: None)
    info = probe(path)
    ff = find_ffmpeg()
    m = {"duration": info["duration"], "has_audio": info["has_audio"], "loudness": [], "silences": [], "scenes": [],
         "subtitle_tracks": info["subtitle_tracks"]}
    if info["has_audio"]:
        step(0, 2, "Measuring the sound")
        rc, out, err = _run([ff, "-nostdin", "-nostats", "-i", path, "-vn", "-af",
                             "silencedetect=n=%ddB:d=%g,aresample=16000,asetnsamples=n=8000:p=0,astats=metadata=1:reset=1,"
                             "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-" % (silence_db, silence_min),
                             "-f", "null", "-"], cancel)
        m["silences"] = parse_silences(err, info["duration"])
        m["loudness"] = parse_loudness(out)
    m["scenes"] = find_scenes(path, info["duration"], scene_threshold, cancel, step)
    return m


def extract_subtitles(path, cancel=None):
    """Existing subtitle track -> text, or None. Never speech recognition."""
    tmp = tempfile.mkdtemp(prefix="clips_sub_")
    try:
        out = os.path.join(tmp, "s.srt")
        rc, _, _ = _run([find_ffmpeg(), "-nostdin", "-v", "error", "-i", path, "-map", "0:s:0", out], cancel)
        if rc == 0 and os.path.exists(out):
            return open(out, encoding="utf-8", errors="replace").read()
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def load_inputs(src, m, subs=None, hints=None, chat=None, cancel=None):
    """The optional text files (and the video's own subtitle track) -> (cues, hint_times, hint_words, chat, notes)."""
    def read(p):
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                return f.read(50_000_000)
        except OSError:
            raise core.ClipsError("That file could not be read: %s" % p)
    cues, notes = [], []
    if subs:
        cues = core.parse_subtitles(read(subs))
    elif m["subtitle_tracks"]:
        t = extract_subtitles(src, cancel)
        cues = core.parse_subtitles(t) if t else []
    if not cues:
        notes.append("No subtitle text, so no captions were made (the tool never guesses words).")
    ht, hw, hs = core.parse_hints(read(hints)) if hints else ([], [], 0)
    times, cs = core.parse_chat(read(chat)) if chat else ([], 0)
    if hs or cs:
        notes.append("Skipped unreadable lines: %d in hints, %d in chat." % (hs, cs))
    return cues, ht, hw, times, notes


def watch_command(path, start=None, length=None, title="Clip"):
    """ffplay: a whole file, or length seconds of it from start. Escape closes it; it closes by itself at the end."""
    part = [] if start is None else ["-ss", "%.3f" % start, "-t", "%.3f" % length]
    return [find_ffmpeg("ffplay"), "-autoexit", "-loglevel", "error", "-y", "600", "-window_title", title] + part + ["-i", path]


# ---- the parts of a live recording (the recording itself is in the network modules) ----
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
    cmd = [find_ffmpeg("ffmpeg"), "-nostdin", "-y", "-v", "error"]
    for full, _ in chosen:
        cmd += ["-i", full]
    for i in range(len(chosen)):
        cmd += ["-map", "%d:v?" % i, "-map", "%d:a?" % i]
    tmp = out + ".tmp.mp4"
    r = subprocess.run(cmd + ["-c", "copy", "-shortest", tmp], capture_output=True, creationflags=CREATE_NO_WINDOW)
    if r.returncode or not os.path.isfile(tmp) or not os.path.getsize(tmp):
        if os.path.exists(tmp):
            os.remove(tmp)
        raise nothing
    os.replace(tmp, out)
    return out


# ---- building the cut command (pure, tested without running) ----
def _esc_filter_path(p):
    return p.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def build_cut_command(src, dst, start, end, *, reframe="blur", srt_path=None, ffmpeg="ffmpeg"):
    """reframe: 'blur' (whole picture over a blurred copy, nothing cropped), 'crop' (centre crop) or 'stack'
    (two people side by side: left half on top, right half below)."""
    if reframe == "crop":
        vf = "crop='min(iw,ih*9/16)':'min(ih,iw*16/9)',scale=1080:1920"
        chain = "[0:v]%s[v0]" % vf
    elif reframe == "stack":
        # each half fills half the tall picture; what doesn't fit is taken off the top, so name tags at the bottom stay
        half = "crop=iw/2:ih:%s:0,scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960:(iw-ow)/2:ih-oh"
        chain = "[0:v]split[l][r];[l]%s[t];[r]%s[b];[t][b]vstack[v0]" % (half % "0", half % "iw/2")
    elif reframe == "blur":
        # the background is blurred as a small copy and enlarged: looks the same, several times faster
        chain = ("[0:v]split[a][b];[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,%s,"
                 "scale=1080:1920[bg];[b]scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2[fg];"
                 "[bg][fg]overlay=(W-w)/2:(H-h)/2[v0]") % BLUR
    else:
        raise core.ClipsError("Unknown reframe mode: %s" % reframe)
    last = "v0"
    if srt_path:
        style = "FontSize=14,Alignment=2,MarginV=60,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=3"
        chain += ";[v0]subtitles='%s'%s:force_style='%s'[v1]" % (_esc_filter_path(srt_path), SUBS_OPTIONS, style + SUBS_STYLE)
        last = "v1"
    return [ffmpeg, "-nostdin", "-y", "-v", "error", "-ss", "%.3f" % start, "-t", "%.3f" % (end - start), "-hwaccel", "auto", "-i", src,
            "-filter_complex", chain, "-map", "[%s]" % last, "-map", "0:a?"] + VIDEO_ENCODE + [
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", dst]


def cut_clips(src, outdir, picks, *, cues=(), reframe="blur", overwrite=False, cancel=None, progress=None):
    """Cut each pick into outdir/clip-N.mp4 via a temp file then rename, so no half-written clip is ever left.
    Existing clips are skipped unless overwrite. Returns (made, skipped)."""
    os.makedirs(outdir, exist_ok=True)
    ff = find_ffmpeg()
    made, skipped = [], []
    for i, c in enumerate(picks, 1):
        dst = os.path.join(outdir, "clip-%d.mp4" % i)
        if os.path.exists(dst) and not overwrite:
            skipped.append(dst); continue
        tmpd = tempfile.mkdtemp(prefix="clips_cut_", dir=outdir)
        try:
            srt = None
            cc = core.cues_for_clip(cues, c["start"], c["end"]) if cues else []
            if cc:
                srt = os.path.join(tmpd, "c.srt")
                open(srt, "w", encoding="utf-8").write(core.srt_text(cc))
            tmp = os.path.join(tmpd, "clip.mp4")
            rc, _, err = _run(build_cut_command(src, tmp, c["start"], c["end"], reframe=reframe, srt_path=srt, ffmpeg=ff), cancel)
            if rc != 0:
                raise core.ClipsError("ffmpeg could not cut clip %d: %s" % (i, err.strip()[-300:]))
            os.replace(tmp, dst)
            made.append(dst)
            if progress:
                progress(i, len(picks))
        finally:
            shutil.rmtree(tmpd, ignore_errors=True)
    return made, skipped


def auto_clips(video, subs, outdir, n=5, *, preset=core.DEFAULT_PRESET, weights=None, min_len=20.0, max_len=60.0,
               spread=False, reframe="blur", cancel=None, progress=None):
    """For a batch: measure one video and cut its best n clips that don't overlap. Flashing stretches are never
    picked on their own. Returns (files made, files already there and left alone). progress(done, of, what)."""
    m = measure(video, cancel=cancel, progress=progress)
    cues, hint_times, hint_words, chat, notes = load_inputs(video, m, subs or None, None, None, cancel=cancel)
    count = max(20, n * 4)
    found = core.distinct(core.suggest(m, preset=preset, weights=weights, min_len=min_len, max_len=max_len, spread=spread,
                                       hint_times=hint_times, hint_words=hint_words, chat=chat, cues=cues,
                                       count=count if spread else 100000), count)
    picks = core.pick_best([c for c in found if not c["sig"]["flashing"]], n)
    if not picks:
        raise core.ClipsError("Nothing to clip: no stretch fits the length range.")
    made, skipped = cut_clips(video, outdir, picks, cues=cues, reframe=reframe, cancel=cancel,
                              progress=(lambda i, of: progress(i, of, "Cut %d of %d" % (i, of))) if progress else None)
    name = os.path.splitext(os.path.basename(video))[0]
    with open(os.path.join(outdir, "report.md"), "w", encoding="utf-8") as f:
        f.write(core.report_md(name, m, picks, notes))
    return made, skipped
