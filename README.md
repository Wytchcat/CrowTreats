# Clips tool (no AI)

Cuts a long local video into short vertical (9:16) clips. No AI model. The clip cutting is fully offline; only the optional **From YouTube** tab and **Check for updates** use the internet. It posts nothing unless you press **Upload**, and never touches the original video.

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

To update, download the newest APK and install it over the old one. To remove it, long-press its icon and choose
**Uninstall**.

## Using it on an Android phone

**Fastest: clips without downloading the video.** Leave **Only fetch the clips** ticked, paste a YouTube link (or share
it to the app), set how many clips, and tap **Fetch**. They are saved in **Movies/Clips**. Untick it to get the whole
video and pick the moments yourself.

### 1. Get a video

Use any one of these:
- **A video already on the phone:** tap **Choose a video on this phone**.
- **A YouTube link:** in the YouTube app tap **Share** and pick **Clips (no AI)**, or paste the link into the box.
  Choose the quality, then tap **Fetch**. The app says how long and how big it is before downloading.
- **Many at once:** paste your channel link (like `youtube.com/@yourname`) or a playlist link and tap **Fetch**. For a
  channel, choose **Videos**, **Live streams** or **Shorts**. Then give numbers (1 is the newest) or dates, or choose
  by hand. To have them clipped too, say how many clips to cut from each.
- **Your own videos, no link needed:** tap **My videos in YouTube Studio**. Sign in, choose **Content**, then a video's
  three dots and **Download**. The video opens in the app. This is YouTube's own download, so YouTube decides the
  quality (often 720p).
- **A private, members-only or age-restricted video:** tick **Sign in to YouTube for this fetch** before tapping
  **Fetch**, and sign in on the page that opens.
- **A video you fetched before:** tap **Fetched videos**.

A stream that is **live now** is recorded from its start when you tap **Fetch**. **Use what's recorded so far** lets
you cut clips while it goes on; **Stop recording** ends it and keeps it.

### 2. Make clips

1. Tap **Suggest clips**. A long video takes a while; you can leave the app and it keeps working.
2. Tap **Watch** to preview one. The best five are already ticked; change the ticks as you like.
3. Choose the shape: whole picture with blurred sides, cut to the middle, or two people one above the other.
4. Tap **Cut ticked**. The clips are saved in **Movies/Clips** on the phone, each with a **Share** button.

**Options** holds the kind of video, clip lengths, how many suggestions, the weights, and optional subtitle, hint and
chat files. Captions appear only when there is a subtitle track or file.

### About signing in

The sign-in page is inside the app. The app uses it for that one download, then deletes it. Google may refuse to sign
you in inside an app; if it does, choose a video already on the phone instead. YouTube may restrict an account that
downloads with other programs, so fetch only your own videos, one at a time.

### If YouTube fetching stops working

Tap **Update yt-dlp**. YouTube changes often, and that is the part that fetches from it.

## Install (Windows, the easy way)

1. **[Download ClipsSetup.exe](https://github.com/Wytchcat/CrowTreats/releases/latest/download/ClipsSetup.exe)**. No
   PowerShell and no Python needed. The PC needs the internet while installing.
2. Double-click `ClipsSetup.exe`. If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**
   (the file is not code-signed).
3. Follow the setup window. It downloads two free programs the tool needs, ffmpeg (video) and Deno (for some YouTube formats), about 160 MB, then installs
   for you only; no administrator is needed and nothing else on the PC changes. If the download fails, check the
   internet and press **Retry**.
4. Open **Clips (no AI)** from the desktop icon or the Start menu.
5. To update later, press **Check for updates** (top right). It usually downloads only what is new and starts Clips again.
   When Python, ffmpeg or Deno change, it opens setup instead, where you press **Reinstall**.
6. Clips opens on the **From YouTube** tab: paste a video link there. For a video already on the PC, use the **A video on this computer** tab.
7. Press **Suggest clips**, press **Watch** to preview, tick the clips you want, then press **Cut ticked**. The clips are
   saved in a `clips` folder beside the video, and the folder opens when they are done.
8. To remove it: Windows Settings, Apps, **Clips (no AI)**, Uninstall.

While a list of videos is being worked on, each one's clips appear under **A video on this computer** as soon as they
are made. **Watch** them and tick **Approve** on the ones to keep; the approval is saved in `approved.txt` beside the clips. **Adjust...** makes a clip longer or
shorter, or moves it: from a YouTube link, up to 15 spare seconds are kept on each side (in the `spare` folder beside the
clips, which can be deleted once you are done).

**Fewer options** (top right) leaves only what is needed; **More options** brings back the rest: preset, clip lengths, shape,
weights, subtitle and hint files, where to save, download quality and **Update yt-dlp**.

Only fetch videos you own or have permission to use. A 2-hour 4K video takes about 25 minutes to measure and about
20 minutes to cut 20 clips on an ordinary laptop.

## Getting videos from YouTube

Cutting never uses the internet. Get a copy of the video first, either with the **From YouTube** tab (below) or:
- The video's owner, signed in: YouTube Studio's Download (720p or 360p), or Google Takeout (takeout.google.com,
  YouTube, videos) for many at once. Check the quality on one first.
- Subtitle files can be downloaded from YouTube Studio. YouTube's automatic captions are made by speech AI, so decide
  whether that fits a "no AI" job.

Shape: `blur` (the whole picture over a blurred copy), `crop` (the middle), or `stack` for two people side by side:
left half on top, right half below. It is your choice per run; nothing looks for faces.

**YouTube.** The **From YouTube** tab fetches one video (or the ticked videos of a playlist or channel list) with yt-dlp,
and only the subtitles the creator uploaded. On the command line, give a video link in
place of the file. Only fetch videos you own or have permission to use; YouTube's terms restrict downloading
otherwise. The network is used only by `clips_youtube.py` (and its sign-in window), `clips_upload.py` and `clips_update.py`. yt-dlp is looked for in `CLIPS_YTDLP`, beside
the installed app, in `Documents\yt-dlp`, then on PATH.

### Clips without downloading the whole video

In **From YouTube**, **Only fetch the clips** is ticked to start with. Paste a link (or list a channel and tick
videos), set how many clips, and press **Get**. The tool fetches the video's sound to choose the moments, then only
those stretches of the picture, in up to 1080p. For a 2-hour stream that is about 100 MB plus the clips, instead of
about 850 MB.

It picks by sound, captions the creator uploaded, and your preset, lengths, weights and shape from the main window.
It does not see the picture while choosing, so scene changes are not counted; a stretch with flashing is passed over.
To look through suggestions yourself, or for a stream that is still live, untick it.

### Many videos at once

1. In **From YouTube**, paste your channel link (like `youtube.com/@yourname`) and pick **Live streams** beside it
   (or Videos, or Shorts), then press **Get**.
2. Type numbers, for example 1 to 10 (1 is the newest), or dates like 2026-11-01 to 2026-11-30, and press **Tick them**.
   You can also tick by hand. Finding dates looks up some videos one by one, so it takes a little while.
3. To have them clipped too, tick **After getting them, cut the best ... clips of each**. It uses the main window's
   preset, lengths, weights and shape. Flashing stretches are never picked this way.
4. Press **Get**. Each video's clips go in `clips\<video name>` inside the download folder.

A batch needs no sign-in for public videos. Private and unlisted videos are not on the channel pages, so get those one
at a time with **My videos in YouTube Studio...**.

### Live streams

Paste the stream's link and press **Get**.
- A stream that has **ended** is fetched like any video. This can fail for a while after it ends, while YouTube is
  still processing it.
- A stream that is **live now** is recorded from its start (as far back as YouTube still offers). The window shows
  *LIVE, still recording*. **Use what's recorded so far** makes a copy to cut clips from while the recording goes on;
  **Stop recording** ends it and keeps it.
- Each recording also keeps its working parts in a folder named `live-...` next to the video. Once the recorded video
  plays, you may delete that folder.

### Uploading approved clips as Shorts
On a list of finished clips, tick **Approve** and press **Upload...**. Choose the hours between posts, the start, and
whether the videos are made for children (YouTube requires an answer). Each clip goes up private, and YouTube makes it
public at its time, even if the PC is off. A clip already uploaded is never sent again. You can move the times in
YouTube Studio. YouTube allows this app 100 uploads a day, and a channel may have a lower limit of its own.

A copy built with the connection already in it only asks you to sign in. Otherwise, one-time setup, all inside Clips. Press **Connect YouTube for uploads...** on the From YouTube tab (or the first
**Upload**). The box has a button for each of Google's pages:
1. On [Manage resources](https://console.cloud.google.com/cloud-resource-manager), press **Create project**, type any name, press
   **Create**.
2. Check the project named in the upper left is your new one (if not, press it and pick it). Then, on YouTube Data
   API v3, press **Enable**.
3. Press **Get Started**. App name: Clips; choose your email under User support email; **Next**. Audience:
   **External**; **Next**. Type your email; **Next**. Tick **I agree**, **Continue**, **Create**.
4. Under Publishing status, press **Publish app** (left in testing, the sign-in ends after 7 days).
5. Press **Create client**. Application type: **Desktop app**; **Create**. Copy the client ID and client secret into the
   two boxes straight away (Google shows the secret only once).

Press **Sign in with Google**. Google warns that the app is not verified, because it is your own project: choose
**Advanced**, then continue. The app asks only for permission to upload, never sees your password, and keeps the sign-in
encrypted for your Windows account (`%APPDATA%\\ClipsNoAI\\youtube.dat`; delete it to disconnect).

### Signing in (members-only, private or age-restricted videos)

Public and unlisted videos need no sign-in, so leave it at **Not signed in**. Otherwise:
1. On the **From YouTube** tab, choose **Google Chrome** or **Opera** under **Download sign-in (private videos only)**.
2. Paste the link and press **Get**. A separate, empty browser window opens: sign in to YouTube there. If you have
   more than one channel, switch to the one you want in that window. Then press **Use this channel** in Clips.
3. Fetch one video at a time.

What this does: the window that opens has its own empty profile, so your everyday browser and its sign-ins are never
opened or read. The app never sees your password. It takes the sign-in (*cookies*, the small record that keeps you
signed in) from that window, sends it only to YouTube, and deletes it and the profile when the fetch ends. So you sign
in again for each fetch; a playlist's one sign-in covers reading the list and getting the videos you tick.

**Your own videos without a link:** press **My videos in YouTube Studio...**. A separate Chrome or Opera window opens;
sign in, choose **Content**, then a video's three dots and **Download**. The window closes by itself and the video is
filled in. This is YouTube's own download, so YouTube decides the quality (often 720p).

**If downloads are slow:** choose **720p**, which is about half the size of 1080p (for a 48-minute stream, about
185 MB instead of 350 MB). Most of the time is your internet connection and YouTube.

Know the risk: YouTube can restrict or ban an account that downloads with other programs. Use it for your own videos,
gently. Google may refuse to sign you in inside this window. If you are the video's owner, YouTube Studio's own
Download avoids all of this.

ffmpeg (with ffprobe) must be on the PATH, or set the environment variable `CLIPS_FFMPEG_DIR` to the folder holding both.

Captions come only from an existing subtitle track or `--subs`; with none, no captions are made.
Tests: `python tests/test_clips.py` (the real-ffmpeg ones skip if ffmpeg is missing) and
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
