# Clips tool (no AI)

Cuts a long local video into short vertical (9:16) clips. No AI model. The clip cutting is fully offline; only the optional "Get from YouTube..." button uses the internet. It never posts anything and never touches the original video.

    Clips.pyw                                        # double-click: opens the window, no console
    python clips_window.py                          # the window: pick a video, Suggest clips, Watch, tick, Cut ticked
    python clips_cli.py VIDEO --suggest 20          # list suggestions with a "why" line, cut nothing
    python clips_cli.py VIDEO --count 5             # cut the best 5 into clips/<name>/ with report.md
    options: --preset {high energy,talk and speech,quiet and story,everything} --weights file.json
             --min-len 20 --max-len 60 --spread --subs a.srt --hints h.txt --chat chat.csv --reframe {blur,crop,stack} --overwrite

## Install on an Android phone

1. On the phone, open **[Download CrowTreats.apk](https://github.com/Wytchcat/CrowTreats/releases/latest/download/CrowTreats.apk)**.
2. Open the downloaded file. Android asks you to allow installing apps from your browser: allow it, then tap **Install**.
   If Play Protect warns that the app is unknown, choose **More details**, then **Install anyway** (it is not from the
   Play Store).
3. Open **Clips (no AI)**. It needs Android 8 or newer on a 64-bit (arm64) phone, which nearly all current phones are.

It has been tried on a virtual phone only, not yet on a real one. The app includes ffmpeg (LGPL); its source code is
attached to the same release, and `android/ffmpeg/build.sh` is how it is built.

## Install (Windows, the easy way)

1. **[Download ClipsSetup.exe](https://github.com/Wytchcat/CrowTreats/releases/latest/download/ClipsSetup.exe)**. No
   PowerShell and no Python needed. The PC needs the internet while installing.
2. Double-click `ClipsSetup.exe`. If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**
   (the file is not code-signed).
3. Follow the setup window. It downloads two free programs the tool needs, ffmpeg (video) and Deno (for some YouTube formats), about 160 MB, then installs
   for you only; no administrator is needed and nothing else on the PC changes. If the download fails, check the
   internet and press **Retry**.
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
and only the subtitles the creator uploaded. On the command line, give a video link in
place of the file. Only fetch videos you own or have permission to use; YouTube's terms restrict downloading
otherwise. `clips_youtube.py` is the only file that uses the network. yt-dlp is looked for in `CLIPS_YTDLP`, beside
the installed app, in `Documents\yt-dlp`, then on PATH.

### Live streams

Paste the stream's link and press **Get**.
- A stream that has **ended** is fetched like any video. This can fail for a while after it ends, while YouTube is
  still processing it.
- A stream that is **live now** is recorded from its start (as far back as YouTube still offers). The window shows
  *LIVE, still recording*. **Use what's recorded so far** makes a copy to cut clips from while the recording goes on;
  **Stop recording** ends it and keeps it.
- Each recording also keeps its working parts in a folder named `live-...` next to the video. Once the recorded video
  plays, you may delete that folder.

### Signing in (members-only, private or age-restricted videos)

Public and unlisted videos need no sign-in, so leave it at **Not signed in**. Otherwise:
1. In the Get from YouTube window, choose **Google Chrome** or **Opera** under **Sign in to YouTube**.
2. Paste the link and press **Get**. A separate, empty browser window opens: sign in to YouTube there. It closes by
   itself once you are signed in.
3. Fetch one video at a time.

What this does: the window that opens has its own empty profile, so your everyday browser and its sign-ins are never
opened or read. The app never sees your password. It takes the sign-in (*cookies*, the small record that keeps you
signed in) from that window, sends it only to YouTube, and deletes it and the profile when the fetch ends. So you sign
in again for each fetch; a playlist's one sign-in covers reading the list and getting the videos you tick.

Know the risk: YouTube can restrict or ban an account that downloads with other programs. Use it for your own videos,
gently. Google may refuse to sign you in inside this window. If you are the video's owner, YouTube Studio's own
Download avoids all of this.

ffmpeg (with ffprobe) must be on the PATH, or set the environment variable `CLIPS_FFMPEG_DIR` to the folder holding both.

Captions come only from an existing subtitle track or `--subs`; with none, no captions are made.
Tests: `python tests/test_clips.py` (35; the real-ffmpeg ones skip if ffmpeg is missing) and
`python tests/test_window.py` (Windows only; runs on a hidden desktop, so nothing shows on screen).
Not yet built: sound-repeat matching.

## Installer for another computer

`packaging/build.py` makes `ClipsSetup.exe`: one Windows setup file with the tool, its own Python and yt-dlp inside,
their licences and source links (`LICENSES\`), a Start menu entry, a desktop icon on the first install only, and an
uninstall entry that removes it cleanly. It installs for the current user, changes no PATH and needs no administrator.
Deno (2.9.9, MIT) is fetched the same way from its own release, with a pinned SHA-256, and yt-dlp is pointed at it.
ffmpeg is not inside: **setup downloads it** (ffmpeg 9.0.2, GPL v3, about 115 MB) from its builder's release on GitHub,
uses it only if its SHA-256 matches, and offers Retry if the download fails. So installing needs the internet once;
cutting stays offline. Building downloads nothing and uses the C# compiler that ships with Windows. The file is not
code-signed, so Windows SmartScreen may ask the first time ("More info", then "Run anyway").

    python packaging\build.py --ytdlp <yt-dlp> --ytdlp-source <yt-dlp.tar.gz> --out ClipsSetup.exe
    python packaging\test_installer.py ClipsSetup.exe     # on a hidden desktop, with a stand-in server for the download

`<yt-dlp>` is yt-dlp's plain-Python release, not the `.exe`. When you give `ClipsSetup.exe` to someone, give them its
`yt-dlp.tar.gz` with it (`LICENSES\SOURCE-OFFER.txt` in the install says so). ffmpeg is not ours to supply: it comes
from its builder. A newer ffmpeg means a new address, SHA-256 and folder name in `packaging/setup.cs`, and the version
in the texts in `build.py`.

Setup switches: `/S` silent, `/D=folder`, `/uninstall`. Errors are written to `%TEMP%\ClipsSetup.log`.
