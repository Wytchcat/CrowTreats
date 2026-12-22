"""The AI add-on, with stand-ins for the two AI programs and the download server. Run: python tests/test_ai.py"""
import hashlib
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import clips_core as core
import clips_ffmpeg as fx
from addon import choose, engine, fetch, state

HERE = os.path.join(os.path.dirname(__file__), "..")


def talk(seconds=120.0, every=5.0):
    """One sentence every `every` seconds, four seconds long, as words."""
    words, n, t = [], 0, 0.0
    while t + 4 <= seconds:
        for k, w in enumerate(("This", "is", "sentence", "%d." % n)):
            words.append((t + k, t + k + 0.9, w))
        n, t = n + 1, t + every
    return words


class FakeModel:
    def __init__(self, *clips):
        self.clips, self.asked = list(clips), []

    def __call__(self, cancel=None):
        return self

    def __enter__(self):
        return self.answer

    def __exit__(self, *a):
        pass

    def answer(self, system, user, schema):
        self.asked.append((system, user))
        return {"clips": self.clips}


def one(first, last, score=8, title="A title", why="because"):
    return {"first": first, "last": last, "score": score, "title": title, "why": why}


class Temp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="clipsai_")
        self.old = os.environ.get("CROWTREATS_AI_DIR")
        os.environ["CROWTREATS_AI_DIR"] = os.path.join(self.dir, "ai")

    def tearDown(self):
        if self.old is None:
            os.environ.pop("CROWTREATS_AI_DIR", None)
        else:
            os.environ["CROWTREATS_AI_DIR"] = self.old
        shutil.rmtree(self.dir, ignore_errors=True)


class Text(unittest.TestCase):
    def test_captions_keep_every_word_break_at_sentences_and_never_flicker(self):
        words = talk(60) + [(70 + i * 0.1, 70 + i * 0.1 + 0.05, "no.") for i in range(30)]
        cues = choose.captions(words)
        self.assertEqual(" ".join(c[2] for c in cues).split(), [w for _, _, w in words])
        self.assertLessEqual(core.caption_changes_per_second(cues), 3)
        self.assertTrue(all(a < b for a, b, _ in cues))
        self.assertTrue(all(cues[i][1] <= cues[i + 1][0] for i in range(len(cues) - 1)))
        self.assertEqual(cues[0][2], "This is sentence 0.")

    def test_sentences_join_subtitle_lines(self):
        cues = [(0, 2, "We went to the"), (2.1, 4, "shop."), (4.1, 6, "It was shut.")]
        self.assertEqual([s[2] for s in choose.sentences(cues)], ["We went to the shop.", "It was shut."])

    def test_parts_cover_everything_and_overlap(self):
        sent = [(i, i + 1, "x" * 90) for i in range(100)]
        got = choose.parts(sent, size=1000, overlap=3)
        self.assertEqual((got[0][0], got[-1][1]), (0, 100))
        self.assertTrue(all(b[0] == a[1] - 3 for a, b in zip(got, got[1:])))

    def test_span_fits_the_length_range(self):
        sent = choose.sentences(choose.captions(talk()))
        for first, last in ((0, 0), (3, 15), (23, 23)):
            a, b = choose.span(sent, first, last, 20, 30)
            self.assertTrue(20 <= sent[b][1] - sent[a][0] <= 30)
        self.assertIsNone(choose.span(sent, 5, 2, 20, 30))
        self.assertIsNone(choose.span(sent, 0, 999, 20, 30))


class Picking(Temp):
    def test_times_come_from_the_words_and_nonsense_is_dropped(self):
        model = FakeModel(one(2, 6, 5, "Second best"), one(12, 16, 9, "Best"), one(12, 15, 7, "Same again"),
                          one(900, 901), one(5, 2), {"first": "x"})
        m = {"duration": 120.0, "scenes": []}
        found, cues = choose.choose("v.mp4", m, [], min_len=20, max_len=30, speech=lambda *a, **k: talk(),
                                    text_model=model)
        self.assertEqual([c["title"] for c in found], ["Best", "Second best"])
        self.assertEqual([c["rank"] for c in found], [1, 2])
        best = found[0]
        self.assertTrue(59.5 <= best["start"] <= 60 and 84 <= best["end"] <= 85, best)
        self.assertIn("Best: because", best["why"])
        self.assertIn("A usable clip", model.asked[0][0])
        self.assertIn("\n3 [15] This is sentence 3.", model.asked[0][1])
        self.assertTrue(cues)

    def test_own_criteria_replace_the_built_in_ones(self):
        os.makedirs(state.data_dir())
        with open(os.path.join(state.data_dir(), "criteria.txt"), "w") as f:
            f.write("Only cats.")
        self.assertEqual(choose.criteria(), "Only cats.")

    def test_subtitles_are_used_and_corrected_captions_are_kept(self):
        def no_speech(*a, **k):
            raise AssertionError("speech model used")
        video = os.path.join(self.dir, "v.mp4")
        m = {"duration": 120.0}
        cues = choose.captions(talk())
        choose.choose(video, m, cues, speech=no_speech, text_model=FakeModel(one(0, 5)))
        self.assertFalse(os.path.exists(choose.srt_beside(video)))
        choose.choose(video, m, [], keep_captions=True, speech=lambda *a, **k: talk(), text_model=FakeModel(one(0, 5)))
        with open(choose.srt_beside(video), encoding="utf-8") as f:
            text = f.read()
        with open(choose.srt_beside(video), "w", encoding="utf-8") as f:
            f.write(text.replace("sentence 1.", "Sentence one."))
        _, got = choose.choose(video, m, [], keep_captions=True, speech=no_speech, text_model=FakeModel(one(0, 5)))
        self.assertIn("This is Sentence one.", [c[2] for c in got])

    def test_nothing_said_or_nothing_chosen_is_said_plainly(self):
        m = {"duration": 120.0}
        with self.assertRaisesRegex(core.ClipsError, "No speech"):
            choose.choose("v.mp4", m, [], speech=lambda *a, **k: [], text_model=FakeModel())
        with self.assertRaisesRegex(core.ClipsError, "no moment"):
            choose.choose("v.mp4", m, [], speech=lambda *a, **k: talk(), text_model=FakeModel())


class Engines(Temp):
    def test_pieces_cut_at_silences(self):
        self.assertEqual(engine.pieces(200, [(80, 82), (150, 152)]), [(0.0, 81), (81, 151), (151, 200)])
        self.assertEqual(engine.pieces(200, []), [(0.0, 90), (90, 180), (180, 200)])

    def test_words_are_read_past_log_lines(self):
        said = 'loading {x}\n{"text":"hi","words":[{"w":"hi","start":0.5,"end":0.9,"conf":1}]}\n'
        self.assertEqual(engine.parse_words(said), [(0.5, 0.9, "hi")])
        with self.assertRaises(core.ClipsError):
            engine.parse_words("boom")

    def test_the_question_goes_to_the_local_server_with_its_key(self):
        seen = {}

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen["key"] = self.headers["Authorization"]
                seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                out = json.dumps({"choices": [{"message": {"content": '{"clips": []}'}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            got = engine.ask("http://127.0.0.1:%d" % server.server_port, "k", "s", "u", choose.SCHEMA)
        finally:
            server.shutdown()
        self.assertEqual(got, {"clips": []})
        self.assertEqual(seen["key"], "Bearer k")
        self.assertFalse(seen["body"]["chat_template_kwargs"]["enable_thinking"])


class Downloads(Temp):
    def setUp(self):
        super().setUp()
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("folder/tool.exe", b"program")
        self.data = {"/e.zip": z.getvalue(), "/m.gguf": b"model" * 1000}
        data, self.ranges = self.data, []
        ranges = self.ranges

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body, start = data[self.path], self.headers.get("Range")
                if start:
                    ranges.append(start)
                    body = body[int(start[6:-1]):]
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        self.server = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.open = engine.LOCAL.open
        self.saved = dict(state.FILES)
        at = "http://127.0.0.1:%d" % self.server.server_port
        sha = lambda p: hashlib.sha256(data[p]).hexdigest()
        for name in ("speech engine", "text engine"):
            state.FILES[name] = ("engines/" + name, at + "/e.zip", sha("/e.zip"), len(data["/e.zip"]))
        for name in ("speech model", "qwen"):
            state.FILES[name] = ("models/" + name, at + "/m.gguf", sha("/m.gguf"), len(data["/m.gguf"]))

    def tearDown(self):
        state.FILES.clear()
        state.FILES.update(self.saved)
        self.server.shutdown()
        super().tearDown()

    def test_downloads_unpacks_and_carries_on_from_part_way(self):
        part = state.path_of("qwen") + ".part"
        os.makedirs(os.path.dirname(part))
        with open(part, "wb") as f:
            f.write(self.data["/m.gguf"][:100])
        self.assertEqual(len(state.missing()), 4)
        fetch.fetch_all(open_url=self.open)
        self.assertEqual(state.missing(), [])
        self.assertEqual(self.ranges, ["bytes=100-"])
        self.assertTrue(engine.program("tool", "text engine").endswith("tool.exe"))
        with open(state.path_of("qwen"), "rb") as f:
            self.assertEqual(f.read(), self.data["/m.gguf"])

    def test_a_file_that_fails_its_check_is_thrown_away(self):
        kept = state.FILES["speech engine"]
        state.FILES["speech engine"] = kept[:2] + ("0" * 64,) + kept[3:]
        with self.assertRaisesRegex(core.ClipsError, "check"):
            fetch.fetch_all(open_url=self.open)
        self.assertFalse(state.have("speech engine"))
        self.assertFalse(os.path.exists(state.path_of("speech engine") + ".part"))


class Switch(Temp):
    def test_off_by_default_and_remembered(self):
        self.assertFalse(state.settings()["on"])
        state.save(on=True, model="inkling")
        self.assertEqual((state.settings()["on"], state.settings()["model"]), (True, "inkling"))
        self.assertFalse(state.ready())

    def test_the_app_without_the_switch_never_loads_the_add_on(self):
        code = "import sys; sys.path.insert(0, %r); import clips_cli, clips_ffmpeg; " \
               "assert not any(m.startswith('addon') for m in sys.modules)" % os.path.abspath(HERE)
        subprocess.run([sys.executable, "-c", code], check=True)

    def test_titles_are_kept_and_replaced_with_the_clips(self):
        fx.write_titles(self.dir, [("clip-1.mp4", {"title": "One: the start"}), ("clip-2.mp4", {"title": "Two"})])
        fx.write_titles(self.dir, [("clip-2.mp4", {})])
        self.assertEqual(fx.read_titles(self.dir), {"clip-1.mp4": "One: the start"})


@unittest.skipUnless(shutil.which("ffmpeg") or os.environ.get("CLIPS_FFMPEG_DIR"), "needs ffmpeg")
class RealCut(Temp):
    def test_the_chooser_decides_the_clips_the_captions_and_the_titles(self):
        video = os.path.join(self.dir, "v.mp4")
        subprocess.run([fx.find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=10", "-f", "lavfi",
                        "-i", "sine=frequency=300", "-t", "60", "-pix_fmt", "yuv420p", video], check=True)
        used = []

        def chooser(path, m, cues, **kw):
            used.append(path)
            return choose.choose(path, m, cues, speech=lambda *a, **k: talk(60), text_model=FakeModel(one(2, 6, title="Cut me")),
                                 **kw)
        out = os.path.join(self.dir, "out")
        made, _ = fx.auto_clips(video, None, out, 1, min_len=20, max_len=30, choose=chooser)
        self.assertEqual([os.path.basename(p) for p in made], ["clip-1.mp4"])
        self.assertEqual(used, [video])
        self.assertEqual(fx.read_titles(out), {"clip-1.mp4": "Cut me"})
        self.assertAlmostEqual(fx.probe(made[0])["duration"], 24.4, delta=1.0)


if __name__ == "__main__":
    unittest.main()
