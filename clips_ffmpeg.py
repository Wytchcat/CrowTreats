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


def installed_dir(*parts):
    """A folder inside the installed Clips (no AI) app, %LOCALAPPDATA%\\Programs\\ClipsNoAI\\..., or None off Windows."""
    base = os.environ.get("LOCALAPPDATA")
    return os.path.join(base, "Programs", "ClipsNoAI", *parts) if base else None


def find_ffmpeg(name="ffmpeg"):
    """In the folder CLIPS_FFMPEG_DIR names, if it is set; else the one installed beside the app; else on the PATH;
    else the copy the installer put in the user's programs folder (so a source checkout never needs its own download)."""
    folder = os.environ.get("CLIPS_FFMPEG_DIR")
    if not folder:
        beside = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ffmpeg", "bin")
        folder = beside if os.path.isdir(beside) else None
    p = shutil.which(name, path=folder) if folder else shutil.which(name)
    if not p and not os.environ.get("CLIPS_FFMPEG_DIR"):
        p = shutil.which(name, path=installed_dir("ffmpeg", "bin"))
    if not p:
        raise core.ClipsError("%s was not found. Set CLIPS_FFMPEG_DIR to the folder that holds it, or put it on the PATH." % name)
    return p


_live = set()       # the ffmpeg programs running now, so Cancel can always cut them off


def kill_all():
    for p in list(_live):
        try:
            p.kill()
        except OSError:
            pass


def _run(cmd, cancel=None, cwd=None):
    if cancel is not None and cancel.is_set():
        raise core.ClipsError("Cancelled.")
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW, cwd=cwd)
    _live.add(p)
    out = err = None
    try:
        while True:
            try:
                out, err = p.communicate(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel.is_set():
                    p.kill(); p.communicate()
                    raise core.ClipsError("Cancelled.")
    finally:
        _live.discard(p)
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


def probe(path, picture=True):
    rc, out, err = _run([find_ffmpeg("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path])
    if rc != 0:
        raise core.ClipsError("This file could not be read as a video, so it was left alone.")
    d = json.loads(out)
    streams = d.get("streams", [])
    if picture and not any(s.get("codec_type") == "video" for s in streams):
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


def measure(path, cancel=None, silence_db=-35, silence_min=0.4, scene_threshold=0.3, progress=None, picture=True):
    """progress(done, of, what) is called before each measuring pass. picture=False measures a sound file only."""
    step = progress or (lambda *a: None)
    info = probe(path, picture)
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
    if picture:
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


PREVIEW = {   # the clip's shape at a small size, for playing a suggestion before it is saved
    "blur": "split[a][b];[a]scale=180:320:force_original_aspect_ratio=increase,crop=180:320,%s,scale=360:640[bg];"
            "[b]scale=360:640:force_original_aspect_ratio=decrease:force_divisible_by=2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2" % BLUR,
    "crop": "crop='min(iw,ih*9/16)':'min(ih,iw*16/9)',scale=360:640",
    "stack": "split[l][r];[l]crop=iw/2:ih:0:0,scale=360:320:force_original_aspect_ratio=increase,crop=360:320:(iw-ow)/2:ih-oh[t];"
             "[r]crop=iw/2:ih:iw/2:0,scale=360:320:force_original_aspect_ratio=increase,crop=360:320:(iw-ow)/2:ih-oh[b];[t][b]vstack",
}


def watch_command(path, start=None, length=None, title="Clip", reframe=None):
    """ffplay: a whole file, or length seconds of it from start. Escape closes it; it closes by itself at the end.
    With reframe, the picture is shown in the clip's tall shape (the file itself is not changed)."""
    part = [] if start is None else ["-ss", "%.3f" % start, "-t", "%.3f" % length]
    shape = ["-vf", PREVIEW[reframe]] if reframe in PREVIEW else []
    return [find_ffmpeg("ffplay"), "-autoexit", "-loglevel", "error", "-y", "600", "-window_title", title] + part + shape + ["-i", path]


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


# ---- suggested titles, kept beside the clips where they can be corrected ----
def read_titles(folder):
    """{clip file name: title} from titles.txt beside the clips."""
    try:
        with open(os.path.join(folder, "titles.txt"), encoding="utf-8-sig", errors="replace") as f:
            rows = [ln.strip().split(": ", 1) for ln in f]
    except OSError:
        return {}
    return {r[0]: r[1].strip() for r in rows if len(r) == 2 and r[1].strip()}


def write_titles(folder, named):
    """named is [(clip file name, pick)] just cut. Their old titles go; picks that have a title get a new line."""
    old = read_titles(folder)
    new = {k: v for k, v in old.items() if k not in dict(named)}
    new.update({name: c["title"] for name, c in named if c.get("title")})
    if new == old:
        return
    with open(os.path.join(folder, "titles.txt"), "w", encoding="utf-8") as f:
        f.write("".join("%s: %s\n" % kv for kv in sorted(new.items())))


# ---- building the cut command (pure, tested without running) ----
def _esc_filter_path(p):
    return p.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def build_cut_command(src, dst, start, end, *, reframe="blur", srt_path=None, ffmpeg="ffmpeg", sound=None, offset=0.0):
    """reframe: 'blur' (whole picture over a blurred copy, nothing cropped), 'crop' (centre crop) or 'stack'
    (two people side by side: left half on top, right half below). For a piece of a longer video, offset is where the
    piece src begins in it, and sound is the whole sound, to be used in place of the piece's."""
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
    length = "%.3f" % (end - start)
    more = ["-ss", "%.3f" % start, "-t", length, "-i", sound] if sound else []
    return [ffmpeg, "-nostdin", "-y", "-v", "error", "-ss", "%.3f" % max(0.0, start - offset), "-t", length, "-hwaccel", "auto",
            "-i", src] + more + ["-filter_complex", chain, "-map", "[%s]" % last, "-map", "1:a" if sound else "0:a?"] + VIDEO_ENCODE + [
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", dst]


def cut_clips(src, outdir, picks, *, cues=(), reframe="blur", overwrite=False, cancel=None, progress=None, first=1,
              sound=None, offset=0.0):
    """Cut each pick into outdir/clip-N.mp4 via a temp file then rename, so no half-written clip is ever left.
    Existing clips are skipped unless overwrite. Returns (made, skipped)."""
    os.makedirs(outdir, exist_ok=True)
    ff = find_ffmpeg()
    # ffmpeg is run inside the temp folder, so whole paths are given
    src, sound = os.path.abspath(src), os.path.abspath(sound) if sound else None
    made, skipped = [], []
    for i, c in enumerate(picks, first):
        dst = os.path.join(outdir, "clip-%d.mp4" % i)
        if os.path.exists(dst) and not overwrite:
            skipped.append(dst); continue
        tmpd = tempfile.mkdtemp(prefix="clips_cut_", dir=outdir)
        try:
            srt = None
            cc = core.cues_for_clip(cues, c["start"], c["end"]) if cues else []
            if cc:
                # named without its folder: a folder such as "NASA's ..." cannot be written inside ffmpeg's filter text
                srt = "c.srt"
                with open(os.path.join(tmpd, srt), "w", encoding="utf-8") as f:
                    f.write(core.srt_text(cc))
            tmp = os.path.abspath(os.path.join(tmpd, "clip.mp4"))
            rc, _, err = _run(build_cut_command(src, tmp, c["start"], c["end"], reframe=reframe, srt_path=srt, ffmpeg=ff,
                                             sound=sound, offset=offset), cancel, cwd=tmpd)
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
               spread=False, reframe="blur", cancel=None, progress=None, choose=None):
    """For a batch: measure one video and cut its best n clips that don't overlap. Flashing stretches are never
    picked on their own. Returns (files made, files already there and left alone). progress(done, of, what).
    choose, when given, picks the moments and the captions in place of the sound and picture scoring."""
    m = measure(video, cancel=cancel, progress=progress)
    cues, hint_times, hint_words, chat, notes = load_inputs(video, m, subs or None, None, None, cancel=cancel)
    count = max(20, n * 4)
    if choose:
        found, cues = choose(video, m, cues, min_len=min_len, max_len=max_len, count=count, cancel=cancel,
                             progress=progress, keep_captions=True)
    else:
        found = core.distinct(core.suggest(m, preset=preset, weights=weights, min_len=min_len, max_len=max_len,
                                           spread=spread, hint_times=hint_times, hint_words=hint_words, chat=chat,
                                           cues=cues, count=count if spread else 100000), count)
    picks = core.pick_best([c for c in found if not c["sig"]["flashing"]], n)
    if not picks:
        raise core.ClipsError("Nothing to clip: no stretch fits the length range.")
    made, skipped = cut_clips(video, outdir, picks, cues=cues, reframe=reframe, cancel=cancel,
                              progress=(lambda i, of: progress(i, of, "Cut %d of %d" % (i, of))) if progress else None)
    write_titles(outdir, [("clip-%d.mp4" % i, c) for i, c in enumerate(picks, 1) if os.path.join(outdir, "clip-%d.mp4" % i) in made])
    name = os.path.splitext(os.path.basename(video))[0]
    with open(os.path.join(outdir, "report.md"), "w", encoding="utf-8") as f:
        f.write(core.report_md(name, m, picks, notes))
    return made, skipped


# ---- clips straight from a link: the whole video is never fetched ----
# YouTube serves a video as a fragmented MP4 with an index (sidx) near the front, saying which bytes hold which seconds.
# So the whole sound (small) is fetched to choose the moments, and then only those stretches of the picture. Nothing here
# uses the network: the caller gives read(first, last) -> the bytes of that range of a file ("" past its end).

CHUNK = 4 * 1024 * 1024
MARGIN = 1.0        # seconds fetched either side of a clip
SPARE = 15.0        # seconds kept either side on the PC, so a clip can be made longer or moved afterwards


# ---- changing a clip afterwards ----
def read_trims(folder):
    """{clip file name: what it was cut from} for the clips in folder that kept spare footage."""
    try:
        with open(os.path.join(folder, "trim.json"), encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def write_trim(folder, name, trim):
    all_ = read_trims(folder)
    all_[name] = trim
    tmp = os.path.join(folder, "trim.json.new")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(all_, f, indent=1)
    os.replace(tmp, os.path.join(folder, "trim.json"))


def keep_spare(piece, sound, begins, outdir, number):
    """The fetched picture with its sound, as outdir/spare/spare-N.mp4. Its second 0 is begins. Returns its path."""
    os.makedirs(os.path.join(outdir, "spare"), exist_ok=True)
    dst = os.path.join(outdir, "spare", "spare-%d.mp4" % number)
    rc, _, err = _run([find_ffmpeg(), "-nostdin", "-y", "-v", "error", "-i", piece, "-ss", "%.3f" % begins, "-i", sound,
                       "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", "-shortest", "-movflags", "+faststart", dst])
    if rc != 0:
        raise core.ClipsError("The spare footage could not be kept: %s" % err.strip()[-200:])
    return dst


def retrim(dst, trim, start, end, cancel=None):
    """Cut the clip file dst again as start..end (seconds of the video). trim says what from: src, zero (the second
    of the video at which src begins), last (the last second src holds), reframe, cues. Flashing is refused.
    Returns the new (start, end)."""
    src = trim["src"] if os.path.isabs(trim["src"]) else os.path.join(os.path.dirname(dst), trim["src"])
    if not os.path.isfile(src):
        raise core.ClipsError("The footage this clip was cut from is no longer there.")
    zero = float(trim.get("zero", 0.0))
    start, end = max(zero, float(start)), min(float(trim["last"]), float(end))
    if end - start < 1.0:
        raise core.ClipsError("A clip has to be at least one second long.")
    rc, out, _ = _run([find_ffmpeg(), "-nostdin", "-v", "error", "-ss", "%.3f" % (start - zero), "-t", "%.3f" % (end - start),
                       "-i", src, "-an", "-vf", "select='gt(scene,0.3)',metadata=print:file=-", "-f", "null", "-"], cancel)
    if rc != 0:
        raise core.ClipsError("That stretch could not be read.")
    if core.flashes(parse_scenes(out)):
        raise core.ClipsError("That stretch has flashing, so the clip was left as it was.")
    cues = [(a - zero, b - zero, t) for a, b, t in trim.get("cues", [])]
    number = int(re.search(r"(\d+)\.mp4$", dst).group(1))
    cut_clips(src, os.path.dirname(dst), [{"start": start - zero, "end": end - zero}], cues=cues,
              reframe=trim.get("reframe", "blur"), overwrite=True, cancel=cancel, first=number)
    return start, end


def _boxes(data):
    """(type, start, end) of the boxes at the top level of an MP4 whose beginning data is."""
    at = 0
    while at + 8 <= len(data):
        size, kind, head = int.from_bytes(data[at:at + 4], "big"), data[at + 4:at + 8], 8
        if size == 1 and at + 16 <= len(data):
            size, head = int.from_bytes(data[at + 8:at + 16], "big"), 16
        if size < head:
            return
        yield kind, at, at + size
        at += size


def index(read):
    """(the file's opening boxes without the index, [(second, seconds, first byte, bytes)] of its fragments)."""
    bad = core.ClipsError("This video is not stored so that pieces can be fetched. Get the whole video instead.")
    head = read(0, 256 * 1024 - 1)
    while True:
        boxes = list(_boxes(head))
        found = [b for b in boxes if b[0] == b"sidx"]
        if found and found[0][2] <= len(head):
            break
        need = found[0][2] if found else (boxes[-1][2] + 64 * 1024 if boxes else 0)
        if not len(head) < need <= 16 * 1024 * 1024 or any(b[0] == b"moof" for b in boxes):
            raise bad
        more = read(len(head), need - 1)
        if not more:
            raise bad
        head += more
    _, start, end = found[0]
    d = head[start + 8:end]
    wide = 8 if d[0] else 4
    scale = int.from_bytes(d[8:12], "big")
    when = int.from_bytes(d[12:12 + wide], "big")
    at = end + int.from_bytes(d[12 + wide:12 + 2 * wide], "big")
    p = 12 + 2 * wide + 4
    fragments = []
    for i in range(int.from_bytes(d[p - 2:p], "big")):
        size, length = int.from_bytes(d[p:p + 4], "big"), int.from_bytes(d[p + 4:p + 8], "big")
        if size >> 31 or not scale:      # an index of indexes
            raise bad
        fragments.append((when / scale, length / scale, at, size))
        when, at, p = when + length, at + size, p + 12
    if not fragments:
        raise bad
    return b"".join(head[a:b] for k, a, b in boxes if k in (b"ftyp", b"moov")), fragments


def save_range(read, first, last, f, cancel=None, progress=None):
    """Bytes first..last (last None = to the end) written to the open file f, a chunk at a time."""
    at = first
    while last is None or at <= last:
        if cancel is not None and cancel.is_set():
            raise core.ClipsError("Cancelled.")
        want = CHUNK if last is None else min(CHUNK, last - at + 1)
        data = read(at, at + want - 1)
        f.write(data)
        at += len(data)
        if progress:
            progress(at - first)
        if len(data) < want:
            if last is not None:
                raise core.ClipsError("The download ended early. Try again.")
            break
    return at - first


def save_piece(read, opening, fragments, start, end, path, cancel=None):
    """The fragments that cover start..end, as a playable file. Returns the second at which it begins."""
    cover = [f for f in fragments if f[0] + f[1] > start and f[0] < end] or fragments[-1:]
    with open(path, "wb") as f:
        f.write(opening)
        save_range(read, cover[0][2], cover[-1][2] + cover[-1][3] - 1, f, cancel)
    return cover[0][0] - fragments[0][0]      # as ffmpeg counts: from where the video's own clock starts


def link_clips(info, reader, outdir, n=5, *, preset=core.DEFAULT_PRESET, weights=None, min_len=20.0, max_len=60.0,
               spread=False, reframe="blur", cancel=None, progress=None, spare=0.0, choose=None):
    """Cut the best n clips of an online video. info is what yt-dlp says about it, with the picture and the sound chosen
    as two MP4 files; reader(one of those) gives its read function. Flashing stretches are passed over.
    Returns (files made, bytes fetched). progress(done, of, what)."""
    step = progress or (lambda *a: None)
    try:
        formats = info["requested_formats"]
        picture = next(f for f in formats if f.get("vcodec") not in (None, "none"))
        voice = next(f for f in formats if f.get("vcodec") in (None, "none"))
    except (KeyError, StopIteration, TypeError):
        raise core.ClipsError("This video's picture and sound could not be found. Get the whole video instead.")
    os.makedirs(outdir, exist_ok=True)
    work = tempfile.mkdtemp(prefix="clips_link_", dir=outdir)
    try:
        sound, size = os.path.join(work, "sound.m4a"), voice.get("filesize") or voice.get("filesize_approx") or 0
        with open(sound, "wb") as f:
            fetched = save_range(reader(voice), 0, None, f, cancel,
                                 lambda got: step(min(got, size), size, "Fetching the sound: %d MB" % (got // 1000000)))
        subs = None
        for track in (info.get("requested_subtitles") or {}).values():
            subs = os.path.join(work, "subs." + ("srt" if track.get("ext") == "srt" else "vtt"))
            with open(subs, "wb") as f:
                fetched += save_range(reader(track), 0, None, f, cancel)
            break
        m = measure(sound, cancel=cancel, progress=progress, picture=False)
        cues, hint_times, hint_words, chat, notes = load_inputs(sound, m, subs, None, None, cancel=cancel)
        count = max(20, n * 4)
        if choose:
            found, cues = choose(sound, m, cues, min_len=min_len, max_len=max_len, count=count, cancel=cancel,
                                 progress=progress)
        else:
            found = core.distinct(core.suggest(m, preset=preset, weights=weights, min_len=min_len, max_len=max_len,
                                               spread=spread, hint_times=hint_times, hint_words=hint_words, chat=chat,
                                               cues=cues, count=count if spread else 100000), count)
        wanted = core.pick_best(found, n * 2)        # spares, for any that turn out to flash
        if not wanted:
            raise core.ClipsError("Nothing to clip: no stretch fits the length range.")
        read = reader(picture)
        opening, fragments = index(read)
        made, used = [], []
        for c in wanted:
            if len(made) >= n:
                break
            number = len(made) + 1
            step(len(made), n, "Fetching clip %d of %d" % (number, min(n, len(wanted))))
            piece = os.path.join(work, "piece.mp4")
            extra = max(MARGIN, spare)
            begins = save_piece(read, opening, fragments, c["start"] - extra, c["end"] + extra, piece, cancel)
            fetched += os.path.getsize(piece)
            rc, out, _ = _run([find_ffmpeg(), "-nostdin", "-v", "error", "-ss", "%.3f" % max(0.0, c["start"] - begins),
                               "-t", "%.3f" % (c["end"] - c["start"]), "-i", piece, "-an", "-vf",
                               "select='gt(scene,0.3)',metadata=print:file=-", "-f", "null", "-"], cancel)
            if rc != 0:
                raise core.ClipsError("A fetched piece could not be read. Get the whole video instead.")
            if core.flashes(parse_scenes(out)):
                notes = notes + ["Passed over a stretch with flashing at %d s." % c["start"]]
                continue
            step(len(made), n, "Cutting clip %d" % number)
            new, _ = cut_clips(piece, outdir, [c], cues=cues, reframe=reframe, cancel=cancel, first=number,
                               sound=sound, offset=begins)
            if spare and new:
                kept = keep_spare(piece, sound, begins, outdir, number)
                last = begins + probe(kept, picture=False)["duration"]
                write_trim(outdir, "clip-%d.mp4" % number, {
                    "src": "spare/spare-%d.mp4" % number, "zero": begins, "last": last, "start": c["start"], "end": c["end"],
                    "reframe": reframe, "cues": [list(q) for q in cues if q[1] > begins and q[0] < last]})
            made += new or [os.path.join(outdir, "clip-%d.mp4" % number)]
            used.append(c)
        if not made:
            raise core.ClipsError("Every likely stretch has flashing, so no clip was made.")
        write_titles(outdir, [("clip-%d.mp4" % i, c) for i, c in enumerate(used, 1)])
        with open(os.path.join(outdir, "report.md"), "w", encoding="utf-8") as f:
            f.write(core.report_md(info.get("title") or "video", m, used, notes))
        return made, fetched
    finally:
        shutil.rmtree(work, ignore_errors=True)
