# Clips tool (no AI)

Cuts a long local video into short vertical (9:16) clips. Standard-library Python plus ffmpeg. No AI model, no network code, never posts anything, never touches the original.

    Clips.pyw                                        # double-click: opens the window, no console
    python clips_window.py                          # the window: pick a video, Suggest clips, Watch, tick, Cut ticked
    python clips_cli.py VIDEO --suggest 20          # list suggestions with a "why" line, cut nothing
    python clips_cli.py VIDEO --count 5             # cut the best 5 into clips/<name>/ with report.md
    options: --preset {high energy,talk and speech,quiet and story,everything} --weights file.json
             --min-len 20 --max-len 60 --spread --subs a.srt --hints h.txt --chat chat.csv --reframe {blur,crop,stack} --overwrite

## Getting videos from YouTube

The tool has no network code; get your own copy of the video first.
- The video's owner, signed in: YouTube Studio's Download (720p or 360p), or Google Takeout (takeout.google.com,
  YouTube, videos) for many at once. Check the quality on one first.
- Subtitle files can be downloaded from YouTube Studio. YouTube's automatic captions are made by speech AI, so decide
  whether that fits a "no AI" job.

Shape: `blur` (the whole picture over a blurred copy), `crop` (the middle), or `stack` for two people side by side:
left half on top, right half below. It is your choice per run; nothing looks for faces.

ffmpeg (with ffprobe) must be on the PATH, or set the environment variable `CLIPS_FFMPEG_DIR` to the folder holding both.

Captions come only from an existing subtitle track or `--subs`; with none, no captions are made.
Tests: `python tests/test_clips.py` (35; the real-ffmpeg ones skip if ffmpeg is missing) and
`python tests/test_window.py` (Windows only; runs on a hidden desktop, so nothing shows on screen).
Not yet built: ffmpeg packaging for a client (the usual Windows builds are GPL), sound-repeat matching.
Source of the plan: Smithy proposal 2026-12-02 (standalone, no AI), decisions in Proposal 6/3 of Othos main.
