"""Clips tool, core logic. NO AI, no network, standard library only.

Pure functions: measurements in, suggestions out. Same measurements always give the same clips.
Measurements dict (see clips_ffmpeg.measure):
  duration (s), has_audio (bool), loudness [(t, dB)] every ~0.5 s, silences [(start, end)], scenes [t, ...]
"""
import datetime
import bisect
import re
import statistics

PRESETS = {
    "high energy":    {"peaks": 3.0, "loud": 2.0,  "speech": 0.5, "scenes": 1.5, "swing": 1.5, "opening": 1.0, "chat": 2.0, "hint": 3.0},
    "talk and speech": {"peaks": 0.5, "loud": 0.5,  "speech": 3.0, "scenes": 0.3, "swing": 0.5, "opening": 1.5, "chat": 1.5, "hint": 3.0},
    "quiet and story": {"peaks": 0.3, "loud": 0.2,  "speech": 2.0, "scenes": 0.5, "swing": 2.0, "opening": 1.0, "chat": 1.0, "hint": 3.0},
    "everything":      {"peaks": 1.0, "loud": 1.0,  "speech": 1.0, "scenes": 1.0, "swing": 1.0, "opening": 1.0, "chat": 1.0, "hint": 3.0},
}
DEFAULT_PRESET = "everything"
SPEECH_DB = -35.0       # a half-second louder than this counts as sound, not silence
PEAK_RISE_DB = 8.0      # a jump this far above the previous 2 s is a peak (cheer, laugh)
MAX_CUTS_PER_SECOND = 3  # more scene cuts than this inside one second = "contains flashing"


class ClipsError(Exception):
    """A plain-words refusal, shown to the user as is."""


def parse_time(s):
    """'1:02:03', '2:03', '123.5' -> seconds. Raises ValueError."""
    s = s.strip().replace(",", ".")
    parts = s.split(":")
    if not 1 <= len(parts) <= 3:
        raise ValueError(s)
    total = 0.0
    for p in parts:
        total = total * 60 + float(p)
    if total < 0:
        raise ValueError(s)
    return total


def parse_subtitles(text):
    """SRT or VTT text -> [(start, end, line)]. Unreadable blocks are skipped."""
    cues = []
    ts = re.compile(r"(\d+:)?(\d+):(\d+)[.,](\d+)\s*-->\s*(\d+:)?(\d+):(\d+)[.,](\d+)")
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = block.strip().split("\n")
        for i, ln in enumerate(lines):
            m = ts.search(ln)
            if m:
                g = m.groups()
                def sec(h, mi, s, f):
                    return int((h or "0:")[:-1] or 0) * 3600 + int(mi) * 60 + int(s) + int(f.ljust(3, "0")[:3]) / 1000
                a, b = sec(g[0], g[1], g[2], g[3]), sec(g[4], g[5], g[6], g[7])
                body = " ".join(x.strip() for x in lines[i + 1:] if x.strip())
                body = re.sub(r"<[^>]+>", "", body)
                if body and b > a:
                    cues.append((a, b, body))
                break
    return cues


def parse_hints(text):
    """Hint file: lines that are times ('12:30', '1:02:03', '95') or words. -> (times, words, skipped)."""
    times, words, skipped = [], [], 0
    for raw in text.splitlines()[:5000]:
        ln = raw.strip()
        if not ln or ln.startswith("#"):
            continue
        if len(ln) > 200:
            skipped += 1
            continue
        try:
            times.append(parse_time(ln))
        except ValueError:
            words.append(ln.lower())
    return times, words, skipped


def parse_chat(text):
    """Chat log, lines starting with a time ('12:30 hello' or '12:30,user,hello' or '95.2 ...').
    -> (message_times, skipped). Unreadable lines are skipped and counted, never guessed."""
    times, skipped = [], 0
    for raw in text.splitlines()[:2_000_000]:
        ln = raw.strip()
        if not ln:
            continue
        head = re.split(r"[,\s\t]", ln, maxsplit=1)[0].strip("[]")
        try:
            times.append(parse_time(head))
        except ValueError:
            skipped += 1
    return times, skipped


def silence_flags(m):
    """Is there any audio worth measuring?"""
    if not m.get("has_audio"):
        return "no_audio"
    ld = m.get("loudness") or []
    if not ld or max(db for _, db in ld) <= SPEECH_DB:
        return "silent"
    return None


def _boundaries(m, min_len):
    """Cut points: middles of silence gaps ('gap'), plus quiet dips where no gap is near ('dip')."""
    dur = m["duration"]
    pts = [(0.0, "start")]
    for a, b in m.get("silences", []):
        pts.append(((a + b) / 2, "gap"))
    ld = m.get("loudness") or []
    gaps = sorted(p for p, _ in pts)
    for i in range(2, len(ld) - 2):
        t, db = ld[i]
        if db <= min(x[1] for x in ld[i - 2:i + 3]) and db < SPEECH_DB + 12:
            j = bisect.bisect_left(gaps, t)
            near = min(abs(t - g) for g in gaps[max(0, j - 1):j + 1]) if gaps else 1e9
            if near > 10:
                pts.append((t, "dip"))
                bisect.insort(gaps, t)
    pts.append((dur, "end"))
    pts.sort()
    out, last = [], None
    for p, k in pts:
        if last is None or p - last >= 1.0:
            out.append((round(p, 3), k))
            last = p
    return out


def _quietest_points(m, bounds, step):
    """Add the quietest moment inside every stretch longer than step, until none is left."""
    ld = m["loudness"]
    times = [t for t, _ in ld]
    pts, todo = list(bounds), [(a, b) for (a, _), (b, _) in zip(bounds, bounds[1:])]
    while todo:
        a, b = todo.pop()
        if b - a <= step:
            continue
        i, j = _within(times, a + step / 4, b - step / 4)      # keep the two halves a useful size
        if i == j:
            continue
        mid = round(min(ld[i:j], key=lambda x: (x[1], abs(x[0] - (a + b) / 2)))[0], 3)
        pts.append((mid, "dip"))
        todo += [(a, mid), (mid, b)]
    return sorted(pts)


def _index(m, chat, hint_words, cues):
    """What every candidate needs, worked out once, so hours of video score in seconds."""
    ld = m["loudness"]
    dbs = [db for _, db in ld]
    peak_times = []
    for i, (t, db) in enumerate(ld):
        prev = dbs[max(0, i - 4):i]
        if prev and db - statistics.fmean(prev) >= PEAK_RISE_DB and db > SPEECH_DB:
            peak_times.append(t)
    return {"times": [t for t, _ in ld], "dbs": dbs, "peaks": peak_times,
            "median": statistics.median(db for db in dbs if db > SPEECH_DB),
            "scenes": sorted(m.get("scenes", [])), "chat": sorted(chat),
            "hit_cues": [c for c in cues if any(w in c[2].lower() for w in hint_words)] if hint_words else []}


def _within(times, s, e):
    """Slice bounds of the sorted times with s <= t < e."""
    return bisect.bisect_left(times, s), bisect.bisect_left(times, e)


def _signals(ix, s, e, hint_times):
    i, j = _within(ix["times"], s, e)
    ld = ix["dbs"][i:j]
    dur = e - s
    mins = dur / 60.0
    a, b = _within(ix["peaks"], s, e)
    peaks = b - a
    speech = sum(1 for db in ld if db > SPEECH_DB) / len(ld) if ld else 0.0
    a, b = _within(ix["scenes"], s, e)
    scenes = ix["scenes"][a:b]
    voiced = [db for db in ld if db > SPEECH_DB]
    loud = max(0.0, min(((statistics.fmean(voiced) - ix["median"]) / 10.0) if voiced else 0.0, 1.0))
    swing = (max(ld) - min(ld)) if ld else 0.0
    a, b = _within(ix["times"], s, s + 2)
    opening = 1.0 if any(db > SPEECH_DB for db in ix["dbs"][a:b]) else 0.0
    a, b = _within(ix["chat"], s, e)
    chatn = b - a
    hint = 1.0 if (any(s <= t < e for t in hint_times) or any(c[0] < e and c[1] > s for c in ix["hit_cues"])) else 0.0
    flashing = flashes(scenes)
    return {
        "peaks_n": peaks, "peaks": min(peaks / mins / 6.0, 1.0),
        "speech_pct": round(speech * 100), "speech": speech,
        "scenes_n": len(scenes), "scenes": min(len(scenes) / mins / 12.0, 1.0),
        "swing": min(swing / 40.0, 1.0), "loud": loud,
        "opening": opening,
        "chat_n": chatn, "chat_pm": chatn / mins, "chat": min(chatn / mins / 30.0, 1.0),
        "hint": hint, "flashing": flashing,
    }


def flashes(scenes):
    """True when some one second holds more scene cuts than is safe to watch."""
    return any(sum(1 for x in scenes if x0 <= x < x0 + 1) > MAX_CUTS_PER_SECOND for x0 in {int(x) for x in scenes})


def suggest(m, *, preset=DEFAULT_PRESET, weights=None, min_len=20.0, max_len=60.0, count=20,
            hint_times=(), hint_words=(), chat=(), cues=(), spread=False):
    """Return suggestions, best first: dicts with start, end, score, why, edge ('gap'/'dip'), flashing, overlaps (ranks).
    Raises ClipsError with a plain message for unusable input."""
    if min_len <= 0 or max_len < min_len:
        raise ClipsError("The clip length range is not valid.")
    if m["duration"] < min_len:
        raise ClipsError("Too short: the video is shorter than the minimum clip length (%g s)." % min_len)
    flag = silence_flags(m)
    if flag == "no_audio":
        raise ClipsError("This video has no audio track, so there is nothing to measure.")
    if flag == "silent":
        raise ClipsError("Nothing to clip: the sound is silent all the way through.")
    w = dict(PRESETS[preset])
    w.update(weights or {})
    bounds = _boundaries(m, min_len)
    if not any(min_len <= b - a <= max_len for i, (a, _) in enumerate(bounds) for b, _ in bounds[i + 1:]):
        bounds = _quietest_points(m, bounds, max(5.0, min(min_len, max_len - min_len) / 2))
    ix = _index(m, chat, hint_words, cues)
    cands = []
    for i, (a, ka) in enumerate(bounds):
        for b, kb in bounds[i + 1:]:
            ln = b - a
            if ln < min_len:
                continue
            if ln > max_len:
                break
            sig = _signals(ix, a, b, hint_times)
            score = (w["peaks"] * sig["peaks"] + w["speech"] * sig["speech"] + w["scenes"] * sig["scenes"]
                     + w["swing"] * sig["swing"] + w["loud"] * sig["loud"] + w["opening"] * sig["opening"] + w["chat"] * sig["chat"]
                     + w["hint"] * sig["hint"])
            cands.append({"start": a, "end": b, "score": round(score, 4), "sig": sig,
                          "edge": "dip" if "dip" in (ka, kb) else "gap"})
    cands.sort(key=lambda c: (-c["score"], c["start"], c["end"]))
    if spread:
        n = max(1, count)
        seg = m["duration"] / n
        chosen, taken = [], set()
        for k in range(n):
            lo, hi = k * seg, (k + 1) * seg
            for c in cands:
                mid = (c["start"] + c["end"]) / 2
                if lo <= mid < hi and id(c) not in taken:
                    chosen.append(c); taken.add(id(c)); break
        chosen.sort(key=lambda c: (-c["score"], c["start"]))
    else:
        chosen = cands[:max(1, count)]
    return _numbered(chosen)


def distinct(suggestions, n):
    """The best n that are really different: none shares more than half of the shorter one with a better one."""
    out = []
    for c in suggestions:
        if all(min(c["end"], o["end"]) - max(c["start"], o["start"])
               <= min(c["end"] - c["start"], o["end"] - o["start"]) / 2 for o in out):
            out.append(dict(c))
            if len(out) >= n:
                break
    return _numbered(out)


def _numbered(chosen):
    """Set rank, the ranks each one overlaps, and the why line. chosen is best first."""
    for r, c in enumerate(chosen, 1):
        c["rank"] = r
        c["overlaps"] = []
    by_start = sorted(chosen, key=lambda c: c["start"])
    for i, c in enumerate(by_start):
        for j in range(i + 1, len(by_start)):     # later starts only, until one begins after c ends
            o = by_start[j]
            if o["start"] >= c["end"]:
                break
            c["overlaps"].append(o["rank"])
            o["overlaps"].append(c["rank"])
    for c in chosen:
        c["overlaps"].sort()
        c["why"] = why(c)
    return chosen


def why(c):
    g = c["sig"]
    parts = ["%d peaks" % g["peaks_n"], "%d%% speech" % g["speech_pct"], "%d scene cuts" % g["scenes_n"]]
    if g["chat_n"]:
        parts.append("%d chat messages a minute" % round(g["chat_pm"]))
    if g["hint"]:
        parts.append("matches your hint")
    if c["edge"] == "dip":
        parts.append("cut at a dip, not a gap")
    if c["flashing"] if "flashing" in c else g["flashing"]:
        parts.append("contains flashing")
    return ", ".join(parts)


def pick_best(suggestions, n=5, min_gap=5.0):
    """Quick mode: best N that do not overlap and keep a gap between them."""
    out = []
    for c in suggestions:
        if all(c["start"] >= o["end"] + min_gap or c["end"] + min_gap <= o["start"] for o in out):
            out.append(c)
        if len(out) >= n:
            break
    return out


def choose_videos(videos, first, last, start, end, day_of, newest_first=True):
    """Indexes of the videos of a list asked for by number or by date. first and last count from 1 at the top of the
    list (the newest, on a channel); start and end are dates as YYYY-MM-DD. Fill in numbers or dates; a blank end is
    open. day_of(video) gives its date and is asked for as few videos as possible. Live and upcoming ones do not count."""
    first, last, start, end = (str(x).strip() for x in (first, last, start, end))
    real = [i for i, v in enumerate(videos) if not v.get("live")]
    if (first or last) and (start or end):
        raise ClipsError("Fill in numbers or dates, not both.")
    if first or last:
        try:
            a, b = int(first or 1), int(last or len(real))
        except ValueError:
            raise ClipsError("The numbers must be whole numbers.")
        if not 1 <= a <= b or a > len(real):
            raise ClipsError("There are %d videos, so choose numbers from 1 to %d." % (len(real), len(real)))
        return real[a - 1:b]
    if not (start or end):
        raise ClipsError("Fill in numbers or dates first.")
    try:
        lo = datetime.date.fromisoformat(start) if start else datetime.date.min
        hi = datetime.date.fromisoformat(end) if end else datetime.date.max
    except ValueError:
        raise ClipsError("Write dates as year-month-day, for example 2026-11-30.")
    if lo > hi:
        raise ClipsError("The first date is after the last one.")
    known = {}

    def day(k):
        if k not in known:
            known[k] = day_of(videos[real[k]])
        return known[k]
    window = range(len(real))
    if newest_first:        # find the edges by halving, then look at a few on each side, as a channel is not strictly in order
        def first_where(test):
            a, b = 0, len(real)
            while a < b:
                mid = (a + b) // 2
                if test(day(mid)):
                    b = mid
                else:
                    a = mid + 1
            return a
        window = range(max(0, first_where(lambda d: d <= hi) - 3), min(len(real), first_where(lambda d: d < lo) + 3))
    found = [real[k] for k in window if lo <= day(k) <= hi]
    if not found:
        raise ClipsError("No videos from those dates were found.")
    return found


def cues_for_clip(cues, start, end):
    """Subtitle lines inside a clip, re-timed to the clip's own clock. Text is never changed or invented."""
    out = []
    for a, b, text in cues:
        if b <= start or a >= end:
            continue
        out.append((max(a, start) - start, min(b, end) - start, text))
    return out


def srt_text(cues):
    def f(t):
        ms = int(round(t * 1000)); h, ms = divmod(ms, 3600000); mi, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
        return "%02d:%02d:%02d,%03d" % (h, mi, s, ms)
    return "".join("%d\n%s --> %s\n%s\n\n" % (i, f(a), f(b), t) for i, (a, b, t) in enumerate(cues, 1))


def caption_changes_per_second(cues):
    """Most caption on/off changes inside any one second (safety rule: at most 3)."""
    edges = sorted([a for a, _, _ in cues] + [b for _, b, _ in cues])
    return max((sum(1 for x in edges if t <= x < t + 1) for t in edges), default=0)


def report_md(video_name, m, picks, notes=()):
    lines = ["# Clips report: %s" % video_name, "", "Video length: %.1f s" % m["duration"], ""]
    for n in notes:
        lines.append("- " + n)
    lines += ["", "| Clip | Start | End | Score | Why |", "|---|---|---|---|---|"]
    for i, c in enumerate(picks, 1):
        lines.append("| clip-%d | %.1f | %.1f | %.2f | %s |" % (i, c["start"], c["end"], c["score"], c["why"]))
    return "\n".join(lines) + "\n"
