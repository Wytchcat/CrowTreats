"""The app's fetch module, run on the PC with a stand-in for yt-dlp: nothing goes to the network.
Run: python -B android/tests/test_fetch.py"""
import json
import os
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "src", "main", "python"))
sys.path.insert(0, os.path.join(HERE, "..", ".."))


class Fake:
    answer, calls = {}, []

    class DownloadError(Exception):
        pass

    class DownloadCancelled(Exception):
        pass

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download):
        Fake.calls.append(("look", download))
        if isinstance(Fake.answer, Exception):
            raise Fake.answer
        return dict(Fake.answer)

    def process_ie_result(self, info, download):
        Fake.calls.append(("get", download))
        video = os.path.join(os.path.dirname(self.opts["outtmpl"]), "v.mp4")
        open(video, "w").close()
        return dict(info, requested_downloads=[{"filepath": video}])


mod = types.ModuleType("yt_dlp")
mod.YoutubeDL = Fake
mod.utils = types.SimpleNamespace(DownloadError=Fake.DownloadError, DownloadCancelled=Fake.DownloadCancelled)
sys.modules["yt_dlp"] = mod
import clips_core as core
import clips_fetch

URL = "https://www.youtube.com/watch?v=abcdefghijk"
QUIET = types.SimpleNamespace(progress=lambda *a: None)


class Fetch(unittest.TestCase):
    def setUp(self):
        Fake.calls.clear()
        clips_fetch._looked.clear()
        os.environ["CLIPS_FFMPEG_DIR"] = "x"
        self.d = tempfile.mkdtemp()

    def test_look_says_length_and_size_and_downloads_nothing(self):
        Fake.answer = {"title": "T", "duration": 100, "live_status": "not_live",
                       "requested_formats": [{"filesize": 1000}, {"tbr": 8}]}
        self.assertEqual(json.loads(clips_fetch.look(URL, "720p")), {"title": "T", "seconds": 100, "bytes": 1000 + 8 * 125 * 100})
        self.assertEqual(Fake.calls, [("look", False)])

    def test_unknown_size_is_zero_not_a_guess(self):
        Fake.answer = {"title": "T", "requested_formats": [{"filesize": 1000}, {}]}
        self.assertEqual(json.loads(clips_fetch.look(URL, "best"))["bytes"], 0)

    def test_fetch_asks_youtube_once(self):
        Fake.answer = {"title": "T", "live_status": "was_live"}
        clips_fetch.look(URL, "1080p")
        got = json.loads(clips_fetch.fetch(URL, self.d, "1080p", QUIET))
        self.assertTrue(got["video"].endswith("v.mp4"))
        self.assertEqual(Fake.calls, [("look", False), ("get", True)])

    def test_live_and_upcoming_are_refused_before_any_download(self):
        for status, words in (("is_live", "still live"), ("is_upcoming", "not started")):
            Fake.answer = {"live_status": status}
            for go in (lambda: clips_fetch.look(URL, "1080p"), lambda: clips_fetch.fetch(URL, self.d, "1080p", QUIET)):
                with self.assertRaisesRegex(core.ClipsError, words):
                    go()
        self.assertNotIn(("get", True), Fake.calls)

    def test_robot_check_is_said_plainly(self):
        Fake.answer = Fake.DownloadError("ERROR: Sign in to confirm you are not a bot")
        with self.assertRaisesRegex(core.ClipsError, "never signs in"):
            clips_fetch.look(URL, "1080p")


if __name__ == "__main__":
    unittest.main()
