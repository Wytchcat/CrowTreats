# Clips tool (no AI)

Cuts a long local video into short vertical (9:16) clips. No AI model. The clip cutting is fully offline; only the optional "Get from YouTube..." button uses the internet. It never posts anything and never touches the original video.

    Clips.pyw                                        # double-click: opens the window, no console
    python clips_window.py                          # the window: pick a video, Suggest clips, Watch, tick, Cut ticked
    python clips_cli.py VIDEO --suggest 20          # list suggestions with a "why" line, cut nothing
    python clips_cli.py VIDEO --count 5             # cut the best 5 into clips/<name>/ with report.md
    options: --preset {high energy,talk and speech,quiet and story,everything} --weights file.json
             --min-len 20 --max-len 60 --spread --subs a.srt --hints h.txt --chat chat.csv --reframe {blur,crop,stack} --overwrite

## Install (Windows, the easy way)

1. Get `ClipsSetup.exe` and the `source-offer` folder that comes with it (they are sent together).
2. Double-click `ClipsSetup.exe`. If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**
   (the file is not code-signed).
3. Follow the setup window. It installs for you only, needs no administrator and changes nothing else on the PC.
4. Open **Clips (no AI)** from the desktop icon or the Start menu.
5. Press **Get from YouTube...** and paste a video link, or choose a video file already on the PC.
6. Press **Suggest clips**, press **Watch** to preview, tick the clips you want, then press **Cut ticked**. The clips are
   saved in a `clips` folder beside the video, and the folder opens when they are done.
7. To remove it: Windows Settings, Apps, **Clips (no AI)**, Uninstall.

Only fetch videos you own or have permission to use. A 2-hour 4K video takes about 25 minutes to measure and about
20 minutes to cut 20 clips on an ordinary laptop.

## Getting videos from YouTube

Cutting never uses the internet. Get a copy of the video first, either with the "Get from YouTube..." button (below) or:
- The video's owner, signed in: YouTube Studio's Download (720p or 360p), or Google Takeout (takeout.google.com,
  YouTube, videos) for many at once. Check the quality on one first.
- Subtitle files can be downloaded from YouTube Studio. YouTube's automatic captions are made by speech AI, so decide
  whether that fits a "no AI" job.

Shape: `blur` (the whole picture over a blurred copy), `crop` (the middle), or `stack` for two people side by side:
left half on top, right half below. It is your choice per run; nothing looks for faces.

**YouTube.** "Get from YouTube..." fetches one video (or the ticked videos of a playlist or channel list) with yt-dlp,
with no cookies or logins, and only the subtitles the creator uploaded. On the command line, give a video link in
place of the file. Only fetch videos you own or have permission to use; YouTube's terms restrict downloading
otherwise. `clips_youtube.py` is the only file that uses the network. yt-dlp is looked for in `CLIPS_YTDLP`, beside
the installed app, in `Documents\yt-dlp`, then on PATH.

ffmpeg (with ffprobe) must be on the PATH, or set the environment variable `CLIPS_FFMPEG_DIR` to the folder holding both.

Captions come only from an existing subtitle track or `--subs`; with none, no captions are made.
Tests: `python tests/test_clips.py` (35; the real-ffmpeg ones skip if ffmpeg is missing) and
`python tests/test_window.py` (Windows only; runs on a hidden desktop, so nothing shows on screen).
Not yet built: sound-repeat matching.
Source of the plan: Smithy proposal 2026-12-02 (standalone, no AI), decisions in Proposal 6/3 of Othos main.

## Installer for another computer

`packaging/build.py` makes `ClipsSetup.exe`: one Windows setup file with the tool, its own Python, ffmpeg and yt-dlp
inside (about 160 MB), their licences and source links (`LICENSES\`), a Start menu entry, a desktop icon on the first
install only, and an uninstall entry that removes it cleanly. It installs for the current user, changes no PATH and
needs no administrator. It uses only the C# compiler that ships with Windows, the Python on this PC, an unpacked
ffmpeg and `yt-dlp.exe`; nothing is downloaded. The file is not code-signed, so Windows SmartScreen may ask the
first time ("More info", then "Run anyway").

    python packaging\build.py --ffmpeg-dir <ffmpeg\bin> --ytdlp <yt-dlp.exe> --out ClipsSetup.exe
    python packaging\test_installer.py ClipsSetup.exe     # install, open, cut offline, uninstall, on a hidden desktop

When you give `ClipsSetup.exe` to someone, give them the matching ffmpeg source file with it
(`ffmpeg-<version>.tar.xz` from ffmpeg.org, signature checked); `LICENSES\\SOURCE-OFFER.txt` in the install says so.
A new ffmpeg build needs the new source file and the offer in `build.py` updated.

Setup switches: `/S` silent, `/D=folder`, `/uninstall`. Errors are written to `%TEMP%\ClipsSetup.log`.
