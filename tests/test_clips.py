import glob, hashlib, os, shutil, socket, subprocess, sys, tempfile, unittest
import contextlib
import zipfile
import urllib.error, urllib.parse, urllib.request
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import hashlib
import io
import json
import threading
import time
import clips_signin
import clips_core as core
import clips_update
import clips_upload
import datetime as dt
import clips_ffmpeg as fx
import clips_cli

HERE = os.path.join(os.path.dirname(__file__), "..")


def synth(duration=300, quiet_at=(), loud_at=()):
    """Measurements: sound for 9 s, gap 3 s, repeating; optional loud stretches."""
    ld, sil = [], []
    t = 0.0
    while t < duration:
        ph = t % 12
        db = -20.0 if ph < 9 else -90.0
        if any(a <= t < b for a, b in loud_at):
            db = -5.0 if ph < 9 else -90.0
        ld.append((t, db)); t += 0.5
    for k in range(0, int(duration // 12) + 1):
        a, b = k * 12 + 9, k * 12 + 12
        if a < duration:
            sil.append((a, min(b, duration)))
    return {"duration": float(duration), "has_audio": True, "loudness": ld, "silences": sil, "scenes": []}


class Windows(unittest.TestCase):
    def test_edges_at_gaps_and_length_range(self):
        m = synth()
        for c in core.suggest(m, count=50):
            self.assertTrue(20 <= c["end"] - c["start"] <= 60)
            self.assertTrue(c["start"] == 0 or any(a <= c["start"] <= b for a, b in m["silences"]))
    def test_deterministic(self):
        m = synth()
        self.assertEqual(core.suggest(m), core.suggest(m))
    def test_picks_never_overlap_and_keep_gap(self):
        p = core.pick_best(core.suggest(synth(), count=1000), 6)
        for i, a in enumerate(p):
            for b in p[i + 1:]:
                self.assertTrue(a["end"] + 5 <= b["start"] or b["end"] + 5 <= a["start"])
    def test_lower_threshold_never_fewer(self):
        m = synth()
        self.assertGreaterEqual(len(core.suggest(m, count=50)), len(core.suggest(m, count=10)))
    def test_overlapping_flagged(self):
        s = core.suggest(synth(), count=20)
        self.assertTrue(any(c["overlaps"] for c in s))
        for c in s:
            for r in c["overlaps"]:
                self.assertIn(c["rank"], s[r - 1]["overlaps"])
    def test_loud_stretch_wins(self):
        m = synth(loud_at=[(120, 160)])
        top = core.suggest(m, preset="high energy")[0]
        self.assertTrue(top["start"] < 160 and top["end"] > 120)
    def test_weight_zero_removes_signal(self):
        m = synth(loud_at=[(120, 160)])
        a = core.suggest(m, weights={k: 0 for k in core.PRESETS["everything"]} | {"speech": 1})
        self.assertTrue(all(abs(c["score"] - c["sig"]["speech"]) < 1e-3 for c in a))
    def test_spread_picks_different_parts(self):
        s = core.suggest(synth(600), count=5, spread=True)
        self.assertEqual(len({int((c["start"] + c["end"]) / 2 // 120) for c in s}), len(s))
    def test_never_outside_video(self):
        m = synth(75)
        for c in core.suggest(m, count=100):
            self.assertTrue(0 <= c["start"] and c["end"] <= 75)
    def test_every_suggestion_has_why(self):
        self.assertTrue(all(c["why"] for c in core.suggest(synth())))
    def test_dip_edges_when_no_gaps(self):
        m = synth(); m["silences"] = []
        m["loudness"] = [(t, -20.0 if int(t) % 15 else -60.0) for t, _ in m["loudness"]]
        s = core.suggest(m, count=100)
        self.assertTrue(s and any("dip" in c["why"] for c in s))


class RealVideoFindings(unittest.TestCase):
    def test_music_all_through_still_gives_clips(self):
        m = {"duration": 82.0, "has_audio": True, "loudness": [(i * 0.5, -12.0 - (i % 7)) for i in range(164)],
             "silences": [], "scenes": []}
        s = core.suggest(m, count=1000)
        self.assertTrue(s and all(20 <= c["end"] - c["start"] <= 60 and "dip" in c["why"] for c in s))
    def test_distinct_list_is_really_different(self):
        d = core.distinct(core.suggest(synth(600), count=100000), 20)
        self.assertEqual([c["rank"] for c in d], list(range(1, len(d) + 1)))
        self.assertTrue(len(core.pick_best(d, 5)) == 5)
        for i, a in enumerate(d):
            for b in d[i + 1:]:
                shared = min(a["end"], b["end"]) - max(a["start"], b["start"])
                self.assertLessEqual(shared, min(a["end"] - a["start"], b["end"] - b["start"]) / 2)


class Refusals(unittest.TestCase):
    def test_silent(self):
        m = synth(); m["loudness"] = [(t, -90.0) for t, _ in m["loudness"]]
        with self.assertRaisesRegex(core.ClipsError, "Nothing to clip"):
            core.suggest(m)
    def test_no_audio(self):
        m = synth(); m["has_audio"] = False
        with self.assertRaisesRegex(core.ClipsError, "no audio"):
            core.suggest(m)
    def test_too_short(self):
        with self.assertRaisesRegex(core.ClipsError, "Too short"):
            core.suggest(synth(10))


class TextInputs(unittest.TestCase):
    def test_hint_time_and_word_raise_score(self):
        m = synth()
        base = {(c["start"], c["end"]): c["score"] for c in core.suggest(m, count=1000)}
        hit = core.suggest(m, count=1000, hint_times=[130.0])
        for c in hit:
            was = base[(c["start"], c["end"])]
            self.assertEqual(c["score"] > was, c["start"] <= 130 < c["end"])
        cues = [(100.0, 105.0, "the secret word here")]
        hw = core.suggest(m, count=1000, hint_words=["secret"], cues=cues)
        self.assertTrue(any(c["score"] > base[(c["start"], c["end"])] for c in hw))
    def test_chat_spike_raises_only_containing_window(self):
        m = synth(); chat = [200 + i * 0.1 for i in range(200)]
        base = {(c["start"], c["end"]): c["score"] for c in core.suggest(m, count=1000)}
        for c in core.suggest(m, count=1000, chat=chat):
            raised = c["score"] > base[(c["start"], c["end"])]
            self.assertEqual(raised, c["start"] <= 200 < c["end"] or c["start"] <= 220 < c["end"] and c["sig"]["chat_n"] > 0)
    def test_chat_unreadable_lines_skipped_and_counted(self):
        t, sk = core.parse_chat("12:30 hello\nnonsense here\n95.5,user,hi\n\n[1:02:03] x")
        self.assertEqual((t, sk), ([750.0, 95.5, 3723.0], 1))
    def test_hints_odd_input_does_not_crash(self):
        t, w, sk = core.parse_hints("# c\n1:00\n\x00\x01 weird ☃\n" + "x" * 500 + "\n12")
        self.assertEqual(t, [60.0, 12.0]); self.assertEqual(sk, 1)
    def test_missing_hint_or_chat_is_fine(self):
        self.assertTrue(core.suggest(synth(), hint_times=(), chat=()))
    def test_subtitles_srt_vtt_and_garbage(self):
        srt = "1\n00:00:01,000 --> 00:00:03,500\nHello <i>there</i>\n\ngarbage\n\n2\n00:01:00,000 --> 00:01:02,000\nBye\n"
        self.assertEqual(core.parse_subtitles(srt), [(1.0, 3.5, "Hello there"), (60.0, 62.0, "Bye")])
        vtt = "WEBVTT\n\n00:05.000 --> 00:07.000\nHi\n"
        self.assertEqual(core.parse_subtitles(vtt), [(5.0, 7.0, "Hi")])
    def test_clip_caption_text_equals_source_lines(self):
        cues = [(10.0, 12.0, "a"), (25.0, 27.0, "b"), (70.0, 72.0, "c")]
        got = core.cues_for_clip(cues, 20.0, 60.0)
        self.assertEqual([t for *_, t in got], ["b"]); self.assertEqual(got[0][:2], (5.0, 7.0))
    def test_caption_never_flashes(self):
        cues = [(i * 0.5, i * 0.5 + 0.45, "w%d" % i) for i in range(40)]
        # dense source cues are fine to cut, but the rule is measurable:
        self.assertGreater(core.caption_changes_per_second(cues), 3)
        slow = [(i * 2.0, i * 2.0 + 1.5, "w") for i in range(10)]
        self.assertLessEqual(core.caption_changes_per_second(slow), 3)
    def test_no_captions_invented(self):
        self.assertEqual(core.cues_for_clip([], 0, 30), [])
    def test_flashing_marked(self):
        m = synth(); m["scenes"] = [100 + i * 0.2 for i in range(10)]
        f = [c for c in core.suggest(m, count=1000) if c["start"] <= 100 < c["end"]]
        self.assertTrue(f and all(c["sig"]["flashing"] and "contains flashing" in c["why"] for c in f))


class FfmpegParsing(unittest.TestCase):
    def test_recorded_output(self):
        err = "[silencedetect @ 0x1] silence_start: 9.0\n[silencedetect @ 0x1] silence_end: 12.0 | silence_duration: 3\n[silencedetect @ 0x1] silence_start: 21"
        self.assertEqual(fx.parse_silences(err, 30.0), [(9.0, 12.0), (21.0, 30.0)])
        txt = "frame:0 pts:0 pts_time:0\nlavfi.astats.Overall.RMS_level=-20.5\nframe:1 pts:8000 pts_time:0.5\nlavfi.astats.Overall.RMS_level=-inf\n"
        self.assertEqual(fx.parse_loudness(txt), [(0.0, -20.5), (0.5, -120.0)])
        self.assertEqual(fx.parse_scenes("frame:3 pts:4 pts_time:1.2\nlavfi.scene_score=0.5\n"), [1.2])
    def test_command_builder_does_not_run(self):
        c = fx.build_cut_command("in.mp4", "out.mp4", 10, 40, reframe="blur", srt_path="/t/c.srt")
        j = " ".join(c)
        self.assertIn("-ss 10.000 -t 30.000", j); self.assertIn("1080:1920", j); self.assertIn("boxblur", j); self.assertIn("subtitles", j)
        self.assertNotIn("subtitles", " ".join(fx.build_cut_command("i", "o", 0, 20)))
        self.assertIn("ih*9/16", " ".join(fx.build_cut_command("i", "o", 0, 20, reframe="crop")))


class Launcher(unittest.TestCase):
    def test_double_click_finds_ffmpeg_under_documents_and_keeps_a_set_one(self):
        import runpy, types
        home = tempfile.mkdtemp(prefix="clipshome_")
        want = os.path.join(home, "Documents", "ffmpeg-1", "build", "bin")
        os.makedirs(want)
        saved, real = dict(os.environ), sys.modules.get("clips_window")
        sys.modules["clips_window"] = types.SimpleNamespace(main=lambda: None)
        try:
            os.environ["USERPROFILE"] = os.environ["HOME"] = home
            os.environ.pop("CLIPS_FFMPEG_DIR", None)
            runpy.run_path(os.path.join(HERE, "Clips.pyw"))
            self.assertEqual(os.environ["CLIPS_FFMPEG_DIR"], want)
            os.environ["CLIPS_FFMPEG_DIR"] = "mine"
            runpy.run_path(os.path.join(HERE, "Clips.pyw"))
            self.assertEqual(os.environ["CLIPS_FFMPEG_DIR"], "mine")
        finally:
            os.environ.clear(); os.environ.update(saved)
            sys.modules.pop("clips_window", None)
            if real:
                sys.modules["clips_window"] = real
            shutil.rmtree(home, ignore_errors=True)


class NoAIorNetwork(unittest.TestCase):
    def test_code_has_no_model_or_network_calls(self):
        bad = ["import socket", "urllib", "requests", "http.client", "torch", "whisper", "onnx", "transformers", "llama", "openai", "ftplib", "smtplib", "urlopen"]
        # clips_youtube.py uses the network, clips_update.py only asks the release page; clips_signin.py talks to the browser window it opens, on this computer only
        for f in sorted(x for x in os.listdir(HERE) if x.endswith((".py", ".pyw")) and x not in ("clips_youtube.py", "clips_signin.py", "clips_update.py", "clips_upload.py")):
            src = open(os.path.join(HERE, f), encoding="utf-8").read().lower()
            for b in bad:
                self.assertNotIn(b.lower(), src, "%s mentions %s" % (f, b))


class YouTube(unittest.TestCase):
    """No network: yt-dlp is a stand-in script, and the update's downloads are made up."""

    def setUp(self):
        import clips_youtube
        self.yt = clips_youtube
        self.d = tempfile.mkdtemp(prefix="clipsyt_")
        self.fake = os.path.join(self.d, "fake_ytdlp.py")
        with open(self.fake, "w", encoding="utf-8") as f:
            f.write(FAKE)
        self.saved = dict(os.environ)
        os.environ["CLIPS_YTDLP"] = self.fake
        self.real_ff = fx.find_ffmpeg
        fx.find_ffmpeg = lambda name: os.path.join(self.d, name)

    def tearDown(self):
        fx.find_ffmpeg = self.real_ff
        os.environ.clear()
        os.environ.update(self.saved)
        shutil.rmtree(self.d, ignore_errors=True)

    def test_links(self):
        one = ("video", "https://www.youtube.com/watch?v=abcdefghijk")
        for u in ("https://www.youtube.com/watch?v=abcdefghijk&list=PPSV", "youtu.be/abcdefghijk?t=3",
                  "https://m.youtube.com/shorts/abcdefghijk"):
            self.assertEqual(self.yt.parse(u), one, u)
        self.assertEqual(self.yt.parse("https://www.youtube.com/@Some.One/featured"),
                         ("list", "https://www.youtube.com/@Some.One/videos"))
        self.assertEqual(self.yt.parse("https://youtube.com/playlist?list=PL_x-1")[0], "list")
        for u in ("", "https://evil.example/watch?v=abcdefghijk", "https://youtube.com.evil.example/@a",
                  "file:///c:/x", "--exec calc", "https://www.youtube.com/watch?v=short", "https://www.youtube.com/"):
            with self.assertRaises(core.ClipsError, msg=u):
                self.yt.parse(u)

    def test_fetch_takes_one_video_and_only_creator_subtitles(self):
        got = []
        video, subs, warnings = self.yt.fetch("https://youtu.be/abcdefghijk", self.d, progress=got.append)
        self.assertTrue(video.endswith("a video [abcdefghijk].mp4"))
        self.assertTrue(subs.endswith(".en.srt"))
        self.assertEqual(got, ["50%"])
        self.assertEqual(warnings, ["WARNING: something minor"])
        with open(os.path.join(self.d, "args.json"), encoding="utf-8") as f:
            args = json.load(f)
        for must in ("--ignore-config", "--no-cookies", "--no-cookies-from-browser", "--no-playlist", "--no-write-auto-subs", "!is_live"):
            self.assertIn(must, args)
        for never in ("--write-auto-subs", "--cookies", "--cookies-from-browser", "--username", "--password", "--netrc"):
            self.assertNotIn(never, args)
        self.assertEqual(args[-2:], ["--", "https://www.youtube.com/watch?v=abcdefghijk"])

    def args(self):
        with open(os.path.join(self.d, "args.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_signed_in_only_with_the_sign_in_file(self):
        jar = os.path.join(self.d, "jar.txt")
        open(jar, "w").close()
        self.yt.fetch("https://youtu.be/abcdefghijk", self.d, cookies=jar)
        a = self.args()
        self.assertEqual(a[a.index("--cookies") + 1], jar)
        self.assertIn("--no-cookies-from-browser", a)      # the everyday browser is never read
        for never in ("--cookies-from-browser", "--no-cookies", "--username", "--password", "--netrc"):
            self.assertNotIn(never, a)
        with self.assertRaises(core.ClipsError):
            self.yt.fetch("https://youtu.be/abcdefghijk", self.d, cookies=os.path.join(self.d, "gone.txt"))
        self.assertEqual(self.yt.live_status("https://youtu.be/abcdefghijk"), "not_live")
        with open(os.path.join(self.d, "live_args.json"), encoding="utf-8") as f:
            self.assertIn("--no-cookies", json.load(f))

    def test_sign_in_problems_are_said_plainly(self):
        jar = os.path.join(self.d, "jar.txt")
        open(jar, "w").close()
        for said, cookies, want in (("Join this channel to get access to members-only content", "", "Choose Chrome or Opera"),
                                    ("Sign in to confirm your age", jar, "may not watch"),
                                    ("Sign in to confirm you are not a bot", "", "Choose Chrome or Opera")):
            os.environ["FAKE_MODE"] = "say:" + said
            with self.assertRaisesRegex(core.ClipsError, want, msg=said):
                self.yt.fetch("https://youtu.be/abcdefghijk", self.d, cookies=cookies)
        # an ordinary error is passed on as it is, not turned into a sign-in one
        os.environ["FAKE_MODE"] = "say:Video unavailable"
        with self.assertRaises(core.ClipsError) as got:
            self.yt.fetch("https://youtu.be/abcdefghijk", self.d, cookies=jar)
        self.assertNotIn("sign", str(got.exception).lower())

    def test_a_live_stream_is_recorded_until_stopped_and_usable_on_the_way(self):
        try:
            ff = self.real_ff("ffmpeg")
        except core.ClipsError:
            self.skipTest("ffmpeg not installed")
        fx.find_ffmpeg = self.real_ff
        for args in (["-f", "lavfi", "-i", "testsrc2=s=320x180:r=15:d=6", "-c:v", "libx264", "v.mp4"],
                     ["-f", "lavfi", "-i", "sine=d=6", "-c:a", "aac", "a.m4a"]):
            subprocess.run([ff, "-nostdin", "-v", "error", "-y"] + args[:-1] + ["-movflags", "frag_keyframe+empty_moov", os.path.join(self.d, args[-1])],
                           check=True, creationflags=fx.CREATE_NO_WINDOW)
        out = os.path.join(self.d, "downloads")
        work = self.yt.live_folder(out, "https://youtu.be/abcdefghijk")
        with self.assertRaisesRegex(core.ClipsError, "Nothing usable"):
            self.yt.join_parts(work, "so far")
        stop, got = threading.Event(), {}
        t = threading.Thread(target=lambda: got.update(r=self.yt.record("https://youtu.be/abcdefghijk", work, stop)))
        t.start()
        end = time.time() + 20
        while len(os.listdir(work)) < 2 and time.time() < end:
            time.sleep(0.1)
        time.sleep(0.3)
        early = self.yt.join_parts(work, "so far")
        self.assertTrue(t.is_alive())      # still recording
        stop.set()
        t.join(30)
        video, warnings = got["r"]
        self.assertTrue(early.endswith("a stream [abcdefghijk] (so far 1).mp4"), early)
        self.assertTrue(video.endswith("a stream [abcdefghijk] (recorded 1).mp4"), video)
        for f in (early, video):
            info = fx.probe(f)
            self.assertTrue(info["has_audio"] and 4 < info["duration"] < 8, info)
        a = self.args()
        self.assertIn("--live-from-start", a)
        self.assertIn("--no-cookies-from-browser", a)
        self.assertFalse(self.yt._running)      # nothing left running

    def test_a_stream_that_ended_by_itself_is_moved_not_copied(self):
        work = self.yt.live_folder(os.path.join(self.d, "downloads"), "https://youtu.be/abcdefghijk")
        with open(os.path.join(work, "a stream [abcdefghijk].mp4"), "wb") as f:
            f.write(b"whole")
        out = self.yt.join_parts(work, "recorded")
        self.assertTrue(out.endswith("a stream [abcdefghijk] (recorded 1).mp4"), out)
        self.assertFalse(os.path.exists(work))

    def test_deno_is_passed_to_ytdlp_when_it_is_there(self):
        os.environ["CLIPS_DENO"] = os.path.join(self.d, "none.exe")
        self.yt.fetch("https://youtu.be/abcdefghijk", self.d)
        if not self.yt.find_deno():
            self.assertNotIn("--js-runtimes", self.args())
        deno = os.path.join(self.d, "deno.exe")
        open(deno, "w").close()
        os.environ["CLIPS_DENO"] = deno
        self.yt.fetch("https://youtu.be/abcdefghijk", self.d)
        a = self.args()
        self.assertEqual(a[a.index("--js-runtimes") + 1], "deno:" + deno)
        self.assertEqual(self.yt._env()["DENO_DIR"], os.path.join(self.d, "cache"))

    def test_a_playlist_is_listed_not_downloaded(self):
        with self.assertRaises(core.ClipsError):
            self.yt.fetch("https://www.youtube.com/playlist?list=PLx", self.d)
        self.assertFalse(os.path.exists(os.path.join(self.d, "args.json")))
        found = self.yt.listing("https://www.youtube.com/playlist?list=PLx")
        self.assertEqual([(v["title"], v["seconds"]) for v in found], [("first", 60), ("second", 0)])

    def test_failure_says_why_and_cancel_stops(self):
        os.environ["FAKE_MODE"] = "fail"
        with self.assertRaisesRegex(core.ClipsError, "private video"):
            self.yt.fetch("https://youtu.be/abcdefghijk", self.d)
        os.environ["FAKE_MODE"] = "hang"
        stop = threading.Event()
        threading.Timer(1.0, stop.set).start()
        t = time.time()
        with self.assertRaisesRegex(core.ClipsError, "Cancelled"):
            self.yt.fetch("https://youtu.be/abcdefghijk", self.d, cancel=stop)
        self.assertLess(time.time() - t, 20)

    def test_update_only_with_a_matching_checksum(self):
        exe = os.path.join(self.d, "yt-dlp.exe")
        with open(exe, "wb") as f:
            f.write(b"old")
        os.environ["CLIPS_YTDLP"] = exe

        def server(sums_for, served):
            return lambda url, timeout: io.BytesIO(
                ("%s  yt-dlp.exe\n" % hashlib.sha256(sums_for).hexdigest()).encode() if url.endswith("SUMS") else served)

        def now():
            with open(exe, "rb") as f:
                return f.read()
        with self.assertRaises(core.ClipsError):
            self.yt.update(server(b"new", b"tampered"))
        self.assertEqual(now(), b"old")
        self.assertTrue(self.yt.update(server(b"new", b"new")))
        self.assertEqual(now(), b"new")
        self.assertFalse(self.yt.update(server(b"new", b"new")))
        # the plain-Python release is updated under its own name
        plain = os.path.join(self.d, "yt-dlp")
        with open(plain, "wb") as f:
            f.write(b"old")
        os.environ["CLIPS_YTDLP"] = plain
        wants = []
        names = lambda url, timeout: (wants.append(url.rsplit("/", 1)[1]), io.BytesIO(
            ("%s  yt-dlp\n" % hashlib.sha256(b"new").hexdigest()).encode() if url.endswith("SUMS") else b"new"))[1]
        self.assertTrue(self.yt.update(names))
        self.assertEqual(wants, ["SHA2-256SUMS", "yt-dlp"])


FAKE = r'''import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
a = sys.argv[1:]
if "-J" in a:
    print(json.dumps({"entries": [{"id": "abcdefghijk", "title": "first", "duration": 60}, {"id": "bbbbbbbbbbb", "title": "second"}]}))
    sys.exit(0)
if "clips-live|%(live_status)s" in a:
    json.dump(a, open(os.path.join(here, "live_args.json"), "w"))
    print("clips-live|" + os.environ.get("FAKE_LIVE", "not_live"))
    sys.exit(0)
json.dump(a, open(os.path.join(here, "args.json"), "w"))
mode = os.environ.get("FAKE_MODE")
if mode and mode.startswith("say:"):
    print("ERROR: " + mode[4:])
    sys.exit(1)
if "--live-from-start" in a:          # a stand-in recording: two growing parts, then it goes on until stopped
    import shutil
    work = a[a.index("-P") + 1]
    for part, name in (("v.mp4", "a stream [abcdefghijk].f137.mp4.part"), ("a.m4a", "a stream [abcdefghijk].f140.m4a.part")):
        if os.path.isfile(os.path.join(here, part)):
            shutil.copyfile(os.path.join(here, part), os.path.join(work, name))
    print("clips-progress| 1MiB", flush=True)
    time.sleep(float(os.environ.get("FAKE_SECONDS", "60")))
    sys.exit(0)
if mode == "fail":
    print("ERROR: private video")
    sys.exit(1)
if mode == "hang":
    time.sleep(60)
folder = a[a.index("-P") + 1]
video = os.path.join(folder, "a video [abcdefghijk].mp4")
open(video, "w").close()
open(video[:-4] + ".en.srt", "w").close()
print("WARNING: something minor")
print("clips-progress| 50%")
print("clips-file|" + video)
'''


def tool(name):
    try:
        return fx.find_ffmpeg(name)
    except core.ClipsError:
        return None


@unittest.skipUnless(tool("ffmpeg") and tool("ffprobe"), "ffmpeg not installed")
class RealFfmpeg(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp(prefix="clipstest_")
        cls.v = os.path.join(cls.d, "my video é.mp4")
        subprocess.run([tool("ffmpeg"), "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=15:d=100",
                        "-f", "lavfi", "-i", "aevalsrc=0.3*sin(2*PI*300*t)*lt(mod(t\\,12)\\,9):s=16000:d=100",
                        "-c:v", "libx264", "-c:a", "aac", cls.v], check=True)
        cls.nosound = os.path.join(cls.d, "mute.mp4")
        subprocess.run([tool("ffmpeg"), "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=15:d=40", "-an", cls.nosound], check=True)
        open(os.path.join(cls.d, "bad.mp4"), "wb").write(b"not a video at all")
        cls.srt = os.path.join(cls.d, "s.srt")
        open(cls.srt, "w").write("1\n00:00:02,000 --> 00:00:05,000\nHello clip\n")
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)
    def digest(self, p):
        return hashlib.sha256(open(p, "rb").read()).hexdigest()
    def test_full_run_original_untouched_and_vertical(self):
        before = self.digest(self.v); out = os.path.join(self.d, "o1")
        self.assertEqual(clips_cli.main([self.v, "--count", "2", "--out", out, "--subs", self.srt, "--max-len", "30"]), 0)
        self.assertEqual(before, self.digest(self.v))
        self.assertTrue(os.path.exists(os.path.join(out, "report.md")))
        clips = sorted(f for f in os.listdir(out) if f.endswith(".mp4"))
        self.assertTrue(clips)
        r = subprocess.run([tool("ffprobe"), "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height", "-of", "csv=p=0", os.path.join(out, clips[0])], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "1080,1920")
        self.assertEqual([f for f in os.listdir(out) if f.startswith("clips_cut_")], [])
    def test_tall_phone_video_and_scene_cut(self):
        tall = os.path.join(self.d, "tall.mp4")
        subprocess.run([tool("ffmpeg"), "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=180x400:r=15:d=20",
                        "-f", "lavfi", "-i", "color=c=white:s=180x400:r=15:d=20", "-f", "lavfi", "-i", "sine=d=40",
                        "-filter_complex", "[0:v][1:v]concat[v]", "-map", "[v]", "-map", "2:a", "-c:v", "libx264", tall], check=True)
        m = fx.measure(tall)
        self.assertEqual([round(x) for x in m["scenes"]], [20])
        self.assertTrue(m["loudness"] and m["duration"] > 39)
        for mode in ("blur", "crop"):
            out = os.path.join(self.d, "tall_" + mode)
            made, _ = fx.cut_clips(tall, out, [{"start": 0.0, "end": 5.0}], reframe=mode)
            r = subprocess.run([tool("ffprobe"), "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height",
                                "-of", "csv=p=0", made[0]], capture_output=True, text=True)
            self.assertEqual(r.stdout.strip(), "1080,1920", mode)
    def test_scenes_found_in_pieces_and_without_the_first_path(self):
        cut = os.path.join(self.d, "cuts.webm")
        subprocess.run([tool("ffmpeg"), "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=1280x720:r=15:d=20",
                        "-f", "lavfi", "-i", "color=c=white:s=1280x720:r=15:d=15", "-filter_complex", "[0:v][1:v]concat[v]",
                        "-map", "[v]", "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", cut], check=True)
        piece, paths = fx.PIECE, fx.SCENE_PATHS
        try:
            fx.PIECE, said = 8.0, []
            for first in (paths, ((["-hwaccel", "no_such_thing"], ""),) + paths[1:]):
                fx.SCENE_PATHS = first
                got = fx.find_scenes(cut, 35.0, 0.3, None, lambda *a: said.append(a))
                self.assertEqual([round(x) for x in got], [20])
            self.assertIn("Finding scene cuts (91%)", [a[2] for a in said])
        finally:
            fx.PIECE, fx.SCENE_PATHS = piece, paths
    def test_stack_puts_left_half_on_top(self):
        two = os.path.join(self.d, "two.mp4")
        subprocess.run([tool("ffmpeg"), "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=160x180:r=15:d=4",
                        "-f", "lavfi", "-i", "color=c=blue:s=160x180:r=15:d=4", "-filter_complex", "hstack", two], check=True)
        out = os.path.join(self.d, "stacked")
        made, _ = fx.cut_clips(two, out, [{"start": 0.0, "end": 3.0}], reframe="stack")
        def colour(y):
            r = subprocess.run([tool("ffmpeg"), "-v", "error", "-i", made[0], "-frames:v", "1", "-vf",
                                "crop=2:2:540:%d,format=rgb24" % y, "-f", "rawvideo", "-"], capture_output=True, check=True)
            return "red" if r.stdout[0] > r.stdout[2] else "blue"
        self.assertEqual((colour(100), colour(900), colour(1020), colour(1800)), ("red", "red", "blue", "blue"))
    def test_existing_clip_not_overwritten(self):
        out = os.path.join(self.d, "o2"); os.makedirs(out)
        open(os.path.join(out, "clip-1.mp4"), "w").write("mine")
        clips_cli.main([self.v, "--count", "1", "--out", out, "--max-len", "30"])
        self.assertEqual(open(os.path.join(out, "clip-1.mp4")).read(), "mine")
    def test_corrupt_refused_and_left_alone(self):
        b = os.path.join(self.d, "bad.mp4"); h = self.digest(b)
        self.assertEqual(clips_cli.main([b, "--suggest", "3"]), 2); self.assertEqual(h, self.digest(b))
    def test_no_audio_says_so(self):
        self.assertEqual(clips_cli.main([self.nosound, "--suggest", "3"]), 2)
    def test_cancel_leaves_no_half_clip(self):
        import threading
        ev = threading.Event(); ev.set(); out = os.path.join(self.d, "o3")
        with self.assertRaises(core.ClipsError):
            fx.cut_clips(self.v, out, [{"start": 0.0, "end": 30.0}], cancel=ev)
        self.assertEqual([f for f in os.listdir(out)], [])
    def test_runs_with_sockets_blocked(self):
        real = socket.socket
        def boom(*a, **k): raise AssertionError("network used")
        socket.socket = boom
        try:
            self.assertEqual(clips_cli.main([self.v, "--suggest", "3", "--max-len", "30"]), 0)
        finally:
            socket.socket = real



class BatchTest(unittest.TestCase):
    """Choosing videos of a list by number or date."""
    def setUp(self):
        import datetime
        self.d = datetime.date
        # newest first, one a week; the top one is live now
        self.videos = [{"live": True, "day": None}] + [{"day": self.d(2026, 12, 1) - datetime.timedelta(7 * i)} for i in range(40)]
        self.asked = []

    def pick(self, *asked, **kw):
        def day_of(v):
            self.asked.append(v)
            return v["day"]
        return core.choose_videos(self.videos, *asked, day_of=day_of, **kw)

    def test_numbers_skip_the_live_one(self):
        self.assertEqual(self.pick("1", "10", "", ""), list(range(1, 11)))
        self.assertEqual(self.pick("39", "", "", ""), [39, 40])
        self.assertEqual(self.asked, [])

    def test_dates_look_up_only_some(self):
        got = self.pick("", "", "2026-10-27", "2026-11-17")
        self.assertEqual([str(self.videos[i]["day"]) for i in got], ["2026-11-17", "2026-11-10", "2026-11-03", "2026-10-27"])
        self.assertLess(len(self.asked), 20)

    def test_playlist_in_any_order_looks_at_all(self):
        self.videos.reverse()
        got = self.pick("", "", "2026-11-24", "", newest_first=False)
        self.assertEqual(sorted(str(self.videos[i]["day"]) for i in got), ["2026-11-24", "2026-12-01"])

    def test_bad_requests_are_refused(self):
        for asked in (("", "", "", ""), ("1", "2", "2026-01-01", ""), ("0", "2", "", ""), ("5", "2", "", ""),
                      ("x", "", "", ""), ("", "", "30/11/2026", ""), ("", "", "2030-01-01", ""), ("41", "", "", "")):
            with self.assertRaises(core.ClipsError, msg=asked):
                self.pick(*asked)

    def test_a_channel_link_keeps_its_part(self):
        import clips_youtube as yt
        base = "https://www.youtube.com/@who/"
        self.assertEqual(yt.parse("youtube.com/@who/streams")[1], base + "streams")
        self.assertEqual(yt.parse("youtube.com/@who", "streams")[1], base + "streams")
        self.assertEqual(yt.parse("youtube.com/@who")[1], base + "videos")
        self.assertEqual(yt.parse("youtube.com/@who/about")[1], base + "videos")
        self.assertEqual(yt.parse("youtube.com/@who/videos", "streams")[1], base + "streams")     # the choice beside the link wins


@unittest.skipUnless(tool("ffmpeg") and tool("ffprobe"), "ffmpeg not installed")
class FromLinkTest(unittest.TestCase):
    """Clips without fetching the whole video, from two local fragmented MP4s laid out the way YouTube serves them."""
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp(prefix="link-test-")
        ff = fx.find_ffmpeg()
        cls.picture, cls.voice = os.path.join(cls.d, "v.mp4"), os.path.join(cls.d, "a.m4a")
        shape = ["-movflags", "+dash+global_sidx+frag_keyframe", "-frag_duration", "4000000"]
        for args in (["-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=120", "-c:v", "libx264", "-g", "100", "-bf", "2",
                      "-preset", "ultrafast", "-b:v", "1500k"] + shape + [cls.picture],
                     ["-f", "lavfi", "-i", "sine=d=120", "-af", "volume='if(lt(mod(t,9),1),0,1)':eval=frame", "-c:a", "aac"]
                     + shape + [cls.voice]):
            subprocess.run([ff, "-nostdin", "-v", "error", "-y"] + args, check=True, creationflags=fx.CREATE_NO_WINDOW)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def reader(self, fmt):
        def read(first, last):
            with open(fmt["url"], "rb") as f:
                f.seek(first)
                data = f.read(last - first + 1)
            self.fetched[fmt["url"]] = self.fetched.get(fmt["url"], 0) + len(data)
            return data
        return read

    def test_only_the_wanted_pieces_of_the_picture_are_fetched_and_cut_at_the_right_second(self):
        self.fetched = {}
        info = {"title": "t", "requested_formats": [{"url": self.picture, "vcodec": "avc1"}, {"url": self.voice, "vcodec": "none"}]}
        out = os.path.join(self.d, "out")
        made, size = fx.link_clips(info, self.reader, out, 2, min_len=8, max_len=12, reframe="crop")
        self.assertEqual([os.path.basename(m) for m in made], ["clip-1.mp4", "clip-2.mp4"])
        self.assertEqual(sorted(os.listdir(out)), ["clip-1.mp4", "clip-2.mp4", "report.md"])
        self.assertLess(self.fetched[self.picture], 0.6 * os.path.getsize(self.picture))
        m = fx.measure(self.voice, picture=False)
        picks = core.pick_best(core.distinct(core.suggest(m, min_len=8, max_len=12, count=100000), 20), 4)[:2]
        for i, pick in enumerate(picks, 1):
            clip = os.path.join(out, "clip-%d.mp4" % i)
            got = self.frame(clip, 2, "scale=108:192")
            off = min(sum(abs(x - y) for x, y in zip(got, self.frame(self.picture, pick["start"] + 2 + k / 25.0,
                      "crop=ih*9/16:ih,scale=108:192"))) / len(got) for k in (-1, 0, 1))      # within one frame
            self.assertLess(off, 3.0, "clip %d shows another moment" % i)
            self.assertAlmostEqual(fx.probe(clip)["duration"], pick["end"] - pick["start"], delta=0.3)

    def test_spare_footage_and_retrim(self):
        info = {"title": "t", "requested_formats": [{"url": self.picture, "vcodec": "avc1"}, {"url": self.voice, "vcodec": "none"}]}
        self.fetched = {}
        out = os.path.join(self.d, "spare's")
        made, _ = fx.link_clips(info, self.reader, out, 1, min_len=8, max_len=12, reframe="crop", spare=15.0)
        trim = fx.read_trims(out)["clip-1.mp4"]
        self.assertLessEqual(trim["zero"], max(0.0, trim["start"] - 15) + 0.01)
        self.assertGreaterEqual(trim["last"], trim["start"] + 8)
        self.assertTrue(os.path.isfile(os.path.join(out, trim["src"])))
        start, end = fx.retrim(made[0], trim, trim["start"] - 4, trim["end"] + 3)
        self.assertAlmostEqual(fx.probe(made[0])["duration"], end - start, delta=0.3)
        got = self.frame(made[0], 2, "scale=108:192")
        off = min(sum(abs(x - y) for x, y in zip(got, self.frame(self.picture, start + 2 + k / 25.0,
                  "crop=ih*9/16:ih,scale=108:192"))) / len(got) for k in (-2, -1, 0, 1, 2))
        self.assertLess(off, 3.0, "the longer clip shows another moment")
        self.assertEqual(fx.retrim(made[0], trim, -100, 10000)[0], trim["zero"])     # held inside what was kept
        with self.assertRaises(core.ClipsError):
            fx.retrim(made[0], trim, trim["start"], trim["start"] + 0.2)
        with mock.patch.object(core, "flashes", lambda scenes: True), self.assertRaisesRegex(core.ClipsError, "flashing"):
            fx.retrim(made[0], trim, trim["start"], trim["end"])

    def frame(self, path, second, shape):
        raw = os.path.join(self.d, "frame.gray")
        subprocess.run([fx.find_ffmpeg(), "-nostdin", "-v", "error", "-y", "-ss", "%.3f" % second, "-i", path, "-frames:v", "1",
                        "-vf", shape + ",format=gray", "-f", "rawvideo", raw], check=True, creationflags=fx.CREATE_NO_WINDOW)
        with open(raw, "rb") as f:
            return f.read()

    def test_captions_cut_from_a_folder_with_an_apostrophe(self):
        out = os.path.join(self.d, "NASA's [a, b]; 100% done")
        cues = core.parse_subtitles("1\n00:00:00,000 --> 00:00:30,000\nHello\n")
        made, _ = fx.cut_clips(os.path.relpath(self.picture) if os.path.splitdrive(self.picture)[0] == os.path.splitdrive(os.getcwd())[0]
                               else self.picture, out, [{"start": 2.0, "end": 8.0}], cues=cues)
        self.assertEqual([os.path.basename(m) for m in made], ["clip-1.mp4"])
        self.assertEqual(os.listdir(out), ["clip-1.mp4"])

    def test_preview_of_a_suggestion_is_tall(self):
        for mode in fx.PREVIEW:
            cmd = fx.watch_command(self.picture, 1, 3, reframe=mode)
            rc, _, err = fx._run([fx.find_ffmpeg(), "-nostdin", "-v", "error", "-i", self.picture, "-t", "1", "-vf",
                                  cmd[cmd.index("-vf") + 1], "-f", "null", "-"])
            self.assertEqual(rc, 0, err)
        self.assertNotIn("-vf", fx.watch_command(self.picture, 1, 3))

    def test_a_file_without_an_index_is_refused(self):
        with self.assertRaises(core.ClipsError):
            fx.index(lambda a, b: (b"\0\0\0\x10ftypisom\0\0\0\0")[a:b + 1])

    def test_only_youtubes_addresses_are_read(self):
        import clips_youtube as yt
        for url in ("http://r1.googlevideo.com/x", "https://evil.example/x", "https://googlevideo.com.evil.example/x", "file:///x", ""):
            with self.assertRaises(core.ClipsError, msg=url):
                yt._reader({"url": url})


class SignInTest(unittest.TestCase):
    """The app's own sign-in window. The browser part runs a real headless Chrome with an empty profile and made-up
    cookies, so no window shows and no account is touched."""
    GOOD = [{"domain": ".youtube.com", "name": "LOGIN_INFO", "value": "a", "secure": True, "httpOnly": True, "expires": 2e9},
            {"domain": ".youtube.com", "name": "SAPISID", "value": "b", "path": "/", "secure": True, "expires": 2e9}]

    def test_only_a_youtube_sign_in_counts(self):
        import clips_signin as si
        self.assertTrue(si.signed_in(self.GOOD))
        self.assertFalse(si.signed_in(self.GOOD[:1]))
        self.assertFalse(si.signed_in(self.GOOD[1:]))
        for domain in (".google.com", ".evilyoutube.com", ".youtube.com.evil.example"):
            self.assertFalse(si.signed_in([dict(c, domain=domain) for c in self.GOOD]), domain)

    def test_sign_in_waits_for_the_channel_to_be_picked(self):
        import clips_signin as si
        good, pages = self.GOOD, [{"type": "page"}]

        class Tools:
            def __init__(s, closes=False):
                s.looks, s.closes = 0, closes

            def call(s, method, **kw):
                if method == "Target.getTargets":
                    return {"targetInfos": pages}
                s.looks += 1
                if s.closes and s.looks > 2:
                    raise OSError("closed")
                return {"cookies": [dict(good[0], value="look%d" % s.looks), good[1]]}

        def run(tools, pick_at):
            done, told = threading.Event(), []

            @contextlib.contextmanager
            def fake(*a):
                yield tools

            def sleep(t):
                if tools.looks >= pick_at:
                    done.set()
            with mock.patch.object(si, "window", fake), mock.patch.object(si.time, "sleep", sleep):
                return si.sign_in("chrome", done=done, signed=lambda: told.append(tools.looks)), told
        text, told = run(Tools(), 5)
        self.assertEqual(told, [1])
        self.assertIn("look7", text)          # what was there after the pick, not at the first sign-in
        text, _ = run(Tools(closes=True), 99)
        self.assertIn("look2", text)          # closing the window picks what was last there

    def test_only_youtube_and_google_cookies_are_kept(self):
        import clips_signin as si
        others = [{"domain": d, "name": "x", "value": "no"} for d in ("example.com", ".notgoogle.com", "google.com.evil.example")]
        broken = [{"domain": ".youtube.com", "name": "x", "value": "a\nb"}]
        text = si.netscape(self.GOOD + others + broken + [{"domain": "accounts.google.com", "name": "S", "value": "v", "expires": -1}])
        rows = [r.split("\t") for r in text.splitlines()[1:]]
        self.assertEqual([r[5] for r in rows], ["LOGIN_INFO", "SAPISID", "S"])
        self.assertEqual(rows[0][0], "#HttpOnly_.youtube.com")
        self.assertEqual(rows[2][1:5], ["FALSE", "/", "FALSE", "0"])

    def test_the_cookie_file_is_gone_after_use(self):
        import clips_signin as si
        with si.cookie_file("abc") as path:
            self.assertTrue(os.path.isfile(path))
        self.assertFalse(os.path.exists(os.path.dirname(path)))
        with si.cookie_file("") as path:
            self.assertEqual(path, "")

    def test_a_real_browser_hands_over_the_sign_in_and_leaves_nothing(self):
        import clips_signin as si
        if not si.find("chrome"):
            self.skipTest("Chrome not installed")
        seen = {}

        def pretend(tools):
            seen["profiles"] = glob.glob(os.path.join(tempfile.gettempdir(), si.PROFILE + "*"))
            tools.call("Storage.setCookies", cookies=[dict(c, path="/") for c in self.GOOD]
                       + [{"domain": ".example.com", "name": "other", "value": "no", "path": "/"}])
        text = si.sign_in("chrome", page="about:blank", extra=["--headless=new"], ready=pretend)
        self.assertIn("LOGIN_INFO\ta", text)
        self.assertNotIn("example.com", text)
        self.assertEqual(len(seen["profiles"]), 1)
        self.assertFalse(os.path.exists(seen["profiles"][0]))

    def test_a_video_downloaded_in_studio_is_saved_and_the_window_leaves_nothing(self):
        import clips_signin as si
        if not si.find("chrome"):
            self.skipTest("Chrome not installed")
        out = tempfile.mkdtemp(prefix="studio-test-")
        open(os.path.join(out, "v.mp4"), "w").close()      # an older file of the same name is left alone
        page = ("data:text/html,<a id=a download=v.mp4 href=data:application/octet-stream,abc>x</a>"
                "<script>setTimeout(function(){a.click()},1500)</script>")
        got = si.studio("chrome", out, page=page, extra=["--headless=new"], wait=30)
        self.assertEqual(os.path.basename(got), "v (2).mp4")
        with open(got, "rb") as f:
            self.assertEqual(f.read(), b"abc")
        self.assertEqual(sorted(os.listdir(out)), ["v (2).mp4", "v.mp4"])
        self.assertEqual(glob.glob(os.path.join(tempfile.gettempdir(), si.PROFILE + "*")), [])

    def test_cancel_closes_the_window(self):
        import threading
        import clips_signin as si
        if not si.find("chrome"):
            self.skipTest("Chrome not installed")
        stop = threading.Event()
        with self.assertRaisesRegex(core.ClipsError, "Cancelled"):
            si.sign_in("chrome", stop, page="about:blank", extra=["--headless=new"], ready=lambda tools: stop.set())
        self.assertEqual(glob.glob(os.path.join(tempfile.gettempdir(), si.PROFILE + "*")), [])


class UploadTest(unittest.TestCase):
    """Uploading, with a stand-in for Google: nothing leaves this computer."""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="clipsup_")
        self.sent = []

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def google(self, fail=None):
        class Reply(io.BytesIO):
            def __init__(s, body, headers):
                super().__init__(body)
                s.headers = headers

        def open_url(request, timeout=0):
            url = request.full_url
            self.sent.append(request)
            if fail and fail[0] in url:
                raise urllib.error.HTTPError(url, fail[1], "no", {}, io.BytesIO(fail[2]))
            if url == clips_upload.TOKEN:
                return Reply(b'{"access_token": "A", "refresh_token": "R"}', {})
            if url == clips_upload.UPLOAD:
                return Reply(b"", {"Location": "https://www.googleapis.com/upload/here"})
            first, total = request.get_header("Content-range").split()[1].split("/")
            end = int(first.split("-")[1])
            if end + 1 < int(total):
                raise urllib.error.HTTPError(url, 308, "more", {"Range": "bytes=0-%d" % end}, io.BytesIO(b""))
            return Reply(b'{"id": "vid1"}', {})
        return open_url

    def test_sends_private_with_a_time_and_writes_it_down(self):
        clip = os.path.join(self.d, "clip-1.mp4")
        with open(clip, "wb") as f:
            f.write(os.urandom(3000))
        when = dt.datetime(2030, 1, 2, 3, 0, tzinfo=dt.timezone.utc)
        data = {"client_id": "i", "client_secret": "s", "refresh_token": "R"}
        with mock.patch.object(clips_upload, "CHUNK", 1024):
            n = clips_upload.send_all([(clip, "A <video> #1")], [when], False, open_url=self.google(), data=data)
        self.assertEqual(n, 1)
        meta = json.loads(self.sent[1].data)
        self.assertEqual(meta["status"], {"privacyStatus": "private", "selfDeclaredMadeForKids": False,
                                          "publishAt": "2030-01-02T03:00:00Z"})
        self.assertEqual(meta["snippet"]["title"], "A (video) #1")
        self.assertEqual(sum(len(r.data) for r in self.sent[2:]), 3000)
        self.assertEqual(clips_upload.read_uploaded(self.d)["clip-1.mp4"]["id"], "vid1")

    def test_signed_out_and_limits_are_said_plainly(self):
        data = {"client_id": "i", "client_secret": "s", "refresh_token": "R"}
        with self.assertRaises(clips_upload.SignedOut):
            clips_upload.access_token(data, self.google(("token", 400, b'{"error": "invalid_grant"}')))
        with self.assertRaisesRegex(core.ClipsError, "limit"):
            clips_upload.upload("A", __file__, "t", dt.datetime.now().astimezone(), False,
                                open_url=self.google(("videos", 403, b"quotaExceeded")))

    def test_built_in_connection(self):
        self.assertIsNone(clips_upload.builtin(self.d))
        with open(os.path.join(self.d, clips_upload.BUILTIN), "w", encoding="utf-8") as f:
            json.dump({"client_id": "i", "client_secret": "s", "refresh_token": "never"}, f)
        self.assertEqual(clips_upload.builtin(self.d), {"client_id": "i", "client_secret": "s"})

    def test_pages_open_in_the_default_of_chrome_and_opera(self):
        for mine, want in (("opera", "opera"), ("chrome", "chrome"), (None, "chrome")):
            ran = []
            with mock.patch.object(clips_upload, "default_browser", lambda: mine), \
                    mock.patch.object(clips_signin, "find", lambda n: n), \
                    mock.patch.object(clips_upload.subprocess, "Popen", ran.append):
                clips_upload.open_browser("https://example.invalid/")
            self.assertEqual(ran, [[want, "https://example.invalid/"]])

    def test_slots(self):
        now = dt.datetime(2030, 1, 1, 12, 0, tzinfo=dt.timezone.utc)
        hour = dt.timedelta(hours=1)
        self.assertEqual(clips_upload.slots(now + hour, 4, 3, now=now), [now + hour, now + 5 * hour, now + 9 * hour])
        self.assertEqual(clips_upload.slots(now - hour, 4, 1, now=now), [now + 3 * hour])          # never in the past
        self.assertEqual(clips_upload.slots(now + hour, 4, 2, taken=[now + 2 * hour], now=now),
                         [now + 6 * hour, now + 10 * hour])

    def test_sign_in_checks_state_and_keeps_no_password(self):
        def show(address):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(address).query))
            self.assertEqual((q["scope"], q["code_challenge_method"]), (clips_upload.SCOPE, "S256"))

            def answer():
                for state, code in (("wrong", "bad"), (q["state"], "good")):
                    urllib.request.urlopen(q["redirect_uri"] + "?state=%s&code=%s" % (state, code), timeout=10).read()
            threading.Thread(target=answer, daemon=True).start()
        got = clips_upload.connect({"client_id": "i", "client_secret": "s"}, show=show, open_url=self.google(), wait=20)
        self.assertEqual(got, {"client_id": "i", "client_secret": "s", "refresh_token": "R"})
        self.assertIn(b"code=good", self.sent[-1].data)
        if os.name == "nt":
            path = os.path.join(self.d, "kept.dat")
            clips_upload.keep(got, path)
            with open(path, "rb") as f:
                self.assertNotIn(b"refresh_token", f.read())
            self.assertEqual(clips_upload.kept(path), got)
            clips_upload.forget(path)
            self.assertIsNone(clips_upload.kept(path))


class UpdateTest(unittest.TestCase):
    """Check for updates, with a stand-in for the release page."""

    def page(self, files):
        class Reply(io.BytesIO):
            headers = {}

        def open_url(url, timeout=0):
            name = url.rsplit("/", 1)[1]
            if name not in files:
                raise OSError("404")
            return Reply(files[name])
        return open_url

    def test_note_and_checksum(self):
        exe = b"MZ setup" * 1000
        sha = hashlib.sha256(exe).hexdigest()
        page = self.page({"ClipsSetup.version.txt": ("2026.12.16.1300 %s\n" % sha).encode(), "ClipsSetup.exe": exe})
        self.assertEqual(clips_update.newest(page), ("2026.12.16.1300", sha))
        path = clips_update.download(sha, open_url=page)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), exe)
        clips_update.remove(path)
        self.assertFalse(os.path.exists(path))

    def install(self):
        root = tempfile.mkdtemp(prefix="clips_inst_")
        app = os.path.join(root, "app")
        os.makedirs(app)
        for name, text in (("a.py", "old a"), ("version.txt", "2026.01.01.0000")):
            with open(os.path.join(app, name), "w") as f:
                f.write(text)
        with open(os.path.join(root, "install.log"), "w") as f:
            f.write(os.path.join(app, "a.py") + "\n")
        return root, app

    def package(self, names):
        path = os.path.join(tempfile.mkdtemp(prefix="clips_pack_"), "ClipsUpdate.zip")
        with zipfile.ZipFile(path, "w") as z:
            for n, text in names.items():
                z.writestr(n, text)
        return path

    def read(self, *p):
        with open(os.path.join(*p)) as f:
            return f.read()

    def test_apply_replaces_only_the_apps_files(self):
        root, app = self.install()
        path = self.package({"app/a.py": "new a", "app/new.py": "n", "app/version.txt": "2026.02.01.0000", "ABOUT.txt": "about"})
        clips_update.apply(path, app)
        self.assertEqual((self.read(app, "a.py"), self.read(app, "new.py"), self.read(app, "version.txt")),
                         ("new a", "n", "2026.02.01.0000"))
        self.assertIn(os.path.join(app, "new.py"), self.read(root, "install.log"))
        self.assertEqual(sorted(os.listdir(root)), ["ABOUT.txt", "app", "install.log"])
        self.assertFalse(os.path.exists(path))
        shutil.rmtree(root)

    def test_apply_changes_nothing_when_it_cannot_finish(self):
        root, app = self.install()
        for names in ({"app/a.py": "new a", "ffmpeg/bin/ffmpeg.exe": "x"}, {"app/a.py": "new a", "app/../../out.txt": "x"}):
            with self.assertRaises(core.ClipsError):
                clips_update.apply(self.package(names), app)
            self.assertEqual(self.read(app, "a.py"), "old a")
        real = os.replace

        def stuck(src, dst):
            if dst.endswith("version.txt") and not os.path.basename(src).startswith("old"):      # putting the old one back works
                raise OSError("in use")
            real(src, dst)
        with mock.patch("os.replace", stuck), self.assertRaises(core.ClipsError):
            clips_update.apply(self.package({"app/a.py": "new a", "app/new.py": "n", "app/version.txt": "9"}), app)
        self.assertEqual(self.read(app, "a.py"), "old a")
        self.assertEqual(sorted(os.listdir(app)), ["a.py", "version.txt"])
        self.assertEqual(sorted(os.listdir(root)), ["app", "install.log"])
        shutil.rmtree(root)

    def test_refuses(self):
        for note in (b"", b"<html>not found</html>", b"2026.12.16.1300 abc", b"tomorrow " + b"a" * 64):
            with self.assertRaises(core.ClipsError):
                clips_update.newest(self.page({"ClipsSetup.version.txt": note}))
        with self.assertRaises(core.ClipsError):
            clips_update.newest(self.page({}))
        made = []
        real = tempfile.mkdtemp
        with mock.patch("tempfile.mkdtemp", lambda **k: made.append(real(**k)) or made[-1]):
            with self.assertRaisesRegex(core.ClipsError, "checksum"):
                clips_update.download("0" * 64, open_url=self.page({"ClipsSetup.exe": b"changed"}))
            stop = threading.Event()
            stop.set()
            with self.assertRaisesRegex(core.ClipsError, "Cancelled"):
                clips_update.download("0" * 64, cancel=stop, open_url=self.page({"ClipsSetup.exe": b"x"}))
        self.assertEqual([os.path.exists(d) for d in made], [False, False])
        self.assertEqual(clips_update.installed("no-such-folder"), "")


if __name__ == "__main__":
    unittest.main()
