"""Clips tool, command line. No AI. Usage: python clips_cli.py VIDEO-FILE-or-YOUTUBE-LINK [options]"""
import argparse
import json
import os
import sys

import clips_core as core
import clips_ffmpeg as fx


def main(argv=None):
    ap = argparse.ArgumentParser(description="Cut a long video into short vertical clips. No AI.")
    ap.add_argument("video", help="a video file, or a YouTube link to one video")
    ap.add_argument("--download-dir", default=os.path.expanduser(os.path.join("~", "Documents", "Clips", "downloads")))
    ap.add_argument("--sign-in", choices=["chrome", "opera"], default="",
                    help="sign in to YouTube in a separate, empty window of that browser (off unless given)")
    ap.add_argument("--out", help="output folder (default: clips/<video name> beside the video)")
    ap.add_argument("--count", type=int, default=5, help="clips to cut (quick mode)")
    ap.add_argument("--suggest", type=int, metavar="N", help="only list N suggestions, cut nothing")
    ap.add_argument("--preset", default=core.DEFAULT_PRESET, choices=sorted(core.PRESETS))
    ap.add_argument("--weights", help="settings file (JSON) with signal weights; 0 switches a signal off")
    ap.add_argument("--min-len", type=float, default=20)
    ap.add_argument("--max-len", type=float, default=60)
    ap.add_argument("--spread", action="store_true")
    ap.add_argument("--subs", help=".srt/.vtt file (default: the video's own subtitle track, if any)")
    ap.add_argument("--hints", help="text file of times or words")
    ap.add_argument("--chat", help="chat log with times")
    ap.add_argument("--reframe", choices=["blur", "crop", "stack"], default="blur",
                    help="stack: two people side by side, one above the other")
    ap.add_argument("--overwrite", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.video.lower().startswith(("http://", "https://")):
            import clips_youtube        # only now is any network code loaded
            print(clips_youtube.NOTE)
            import clips_signin
            if a.sign_in:
                print("Sign in to YouTube in the window that opens. It closes by itself.")
            with clips_signin.cookie_file(clips_signin.sign_in(a.sign_in) if a.sign_in else "") as cookies:
                a.video, subs, warnings = clips_youtube.fetch(a.video, a.download_dir, progress=print, cookies=cookies)
            a.subs = a.subs or subs
            for w in warnings:
                print(w, file=sys.stderr)
        src = os.path.abspath(a.video)
        if not os.path.isfile(src):
            raise core.ClipsError("That file was not found.")
        name = os.path.splitext(os.path.basename(src))[0]
        m = fx.measure(src)
        cues, ht, hw, chat, notes = fx.load_inputs(src, m, a.subs, a.hints, a.chat)
        w = json.load(open(a.weights, encoding="utf-8")) if a.weights else None
        sug = core.suggest(m, preset=a.preset, weights=w, min_len=a.min_len, max_len=a.max_len,
                           count=100000, hint_times=ht, hint_words=hw, chat=chat,
                           cues=cues, spread=a.spread)
        if not sug:
            raise core.ClipsError("Nothing to clip: no stretch fits the length range.")
        if a.suggest:
            for c in core.distinct(sug, a.suggest):
                print("%2d  %7.1f-%7.1f  %.2f  %s" % (c["rank"], c["start"], c["end"], c["score"], c["why"]))
            return 0
        picks = core.pick_best(sug, a.count)
        out = a.out or os.path.join(os.path.dirname(src), "clips", name)
        made, skipped = fx.cut_clips(src, out, picks, cues=cues, reframe=a.reframe, overwrite=a.overwrite)
        if skipped:
            notes.append("Left alone (already there, use --overwrite): " + ", ".join(os.path.basename(s) for s in skipped))
        open(os.path.join(out, "report.md"), "w", encoding="utf-8").write(core.report_md(name, m, picks, notes))
        print("Made %d clips in %s" % (len(made), out))
        return 0
    except core.ClipsError as e:
        print(str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
