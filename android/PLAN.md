# Clips (no AI) for Android: plan

Status: sessions 1 and 2 done (2026-12-14); see `PROGRESS.md`. Progress lines are in `PROGRESS.md`.

## What it is

A phone app, separate from the Windows tool, that does the same job: take a long video, suggest the best short stretches
(with a "why" line), let the user tick some, and cut them as vertical clips. No AI, no tracking, no accounts, no ads.
Its one use of the internet is fetching a video from YouTube, as on the PC.

How the client uses it: in the YouTube app, tap **Share**, pick **Clips (no AI)**. The app opens with the link loaded,
fetches the video, suggests clips, and saves the ticked ones to `Movies/Clips`, each with a Share button.
A pasted link and a video picked from the phone's gallery work too.

Later, separately: an AI version, where the phone is only a viewer or remote for the PC (the PC does the AI work).
Nothing here builds that, and nothing here blocks it: the phone app keeps its clip engine behind one small interface
(`suggest(video, options)`, `cut(video, picks, options)`), so a later version can send those calls to the PC instead.

## Decisions (and why)

| Question | Choice | Why |
|---|---|---|
| Language, targets | Kotlin, minSdk 26 (Android 8), target the newest, Views with Material 3 (not Compose) | Android 8 and up covers nearly every phone; plain Views keep the build small and the dark/orange theme simple |
| Clip engine | **Reuse the Python core** (`clips_core.py`, and the ffmpeg-driving part of `clips_ffmpeg.py`) through **Chaquopy** | One set of logic and one set of tests for PC and phone, no drift. Chaquopy is MIT, ships Python 3.13, and has an official Gradle plugin. A Kotlin port was rejected: it would duplicate the logic and every later fix |
| Fetching | yt-dlp, run **inside the same Chaquopy Python** (its plain-Python release, Unlicense) | Same version rule as the PC; no second Python on the phone |
| ffmpeg | the Android ffmpeg builds that the `youtubedl-android` project publishes (its `ffmpeg` module, GPL v3) | Nobody publishes a small, current, libx264-capable ffmpeg for Android otherwise; that project also publishes how it builds it, so the source can be offered completely |
| Fetcher and ffmpeg (decided by the spike, 2026-12-14) | yt-dlp runs in Chaquopy's Python 3.13; `youtubedl-android` is used only for its ffmpeg and the shared libraries that ffmpeg needs (its `ffmpeg` and `library` modules) | Tested on an Android 15 emulator: a lookup from inside the app gave 1080p, and every clip shape was cut, with and without captions. Without its `library` module ffmpeg does not start (libc++, expat missing). Cost: that module also carries an old Python the app does not use, to trim later |
| Share-from-YouTube | `ACTION_SEND`, `text/plain` intent filter; pull the first YouTube link out of the shared text | The YouTube app shares title text plus the link |
| Network code | one module only (`fetch/`), loaded when a fetch starts; the rest of the app declares no network use | Same rule as the PC. The manifest asks for `INTERNET`, and a test checks nothing outside `fetch/` touches the network |
| Saving | `MediaStore` into `Movies/Clips` (no storage permission on Android 10+; the old permission only on 8 and 9) | Scoped storage; clips show up in the gallery and can be shared |
| Long jobs | a foreground service from WorkManager: type `mediaProcessing` on Android 15+, `dataSync` before; a notification with progress and Cancel | Android 14 and up stop long background work and require a declared service type |
| Default quality | fetch 1080p, offer 720p and "best"; show an estimate (time and storage) before fetching or measuring | A 4K hour-long video is slow and several GB on a phone |
| Packaging | debug-signed APK to install directly (sideload), `arm64-v8a` for phones plus `x86_64` for the emulator | A Play Store build is a later choice for Rebecca |
| Licence of the app | GPL v3, source public in this repo, in-app licences screen with source links | It ships GPL ffmpeg. yt-dlp is Unlicense, Chaquopy MIT, Python PSF |

## Risks

- **yt-dlp breaks** whenever YouTube changes. The app needs an "Update yt-dlp" action, with the published checksum checked, like the PC.
  Needs a JavaScript runtime for some formats; on the PC 1080p works without one but prints a warning. To be tested on the phone.
- **Phone storage and heat.** An hour of 1080p is about 1 to 2 GB plus clips; long measuring runs warm the phone. Warn before big jobs, delete the download on request, pause on low battery or thermal state.
- **Speed.** ffmpeg without hardware decoding on a phone is much slower than the laptop. Measure it in the first spike on real videos and set the estimates from that.
- **Android 14 and 15 rules** for foreground services (above); the user can also kill the app mid-job, so a cut writes to a temporary name and renames when done.
- **Reading a picked video.** ffmpeg needs a path or a file descriptor, not a content link. Plan: pass `/proc/self/fd/N`; fallback copy to app storage.
- **Licensing.** ffmpeg GPL v3: licence text and source links in the app, and the repo is the source offer. The libraries inside ffmpeg need their own source offer: the `youtubedl-android` project's build notes list them, so check their completeness when we ship (the PC installer has the same open question; see the clips tool notes).
- **YouTube's terms** restrict downloading videos you do not own or have permission to use. The app says so where the link is entered, as on the PC.
- **Play Store** has its own policy on downloaders; sideload first.

## Sessions

1. Toolchain, this plan, an empty app that builds and launches, with the Share-from-YouTube intent working (tested with a fake share), the clip-engine interface stubbed. *(this session)*
2. Spike: Chaquopy runs `clips_core.py` with the PC tests passing on the phone/emulator; ffmpeg binary runs; measure speed on a 1080p video; decide the fetcher.
3. Fetch: yt-dlp inside the app, progress and Cancel, the 1080p default, estimates, the licences screen.
4. Suggest: pick a video, run measuring as a foreground job, the list with "why", tick boxes, overlap rules, Watch in-app.
5. Cut: cut ticked clips, shapes (blur, crop, stack), save to `Movies/Clips`, Share, cancel and clean-up.
6. Polish: themed dark UI throughout (pop-ups included), tablet and small-screen sizes, battery and storage warnings.
7. Tests on real phones, size and speed numbers, the APK, the install guide, then the choice about the Play Store.

## Checks that keep it honest

- The core's tests (`tests/test_clips.py`) run unchanged against the Python that ships in the app (as an instrumented test).
- A test that nothing outside `fetch/` can reach the network.
- The Share intent is tested with a fake share (`adb shell am start -a android.intent.action.SEND ...`), and the link extraction has unit tests (title text plus link, a link alone, no link, a playlist link).
- Nothing flashes or strobes; any emulator run is headless or on its own window, never looped on the user's screen.

## ffmpeg and source code (settled Dec 14: built from source, LGPL only)

The app ships its own ffmpeg and ffprobe (`android/ffmpeg/build.sh`), built from unchanged official source with only
LGPL parts: FreeType, HarfBuzz, FriBidi and libass for captions, the phone's hardware H.264 encoder (mediacodec, run in
its async mode) in place of x264, and a Gaussian blur in place of the PC's box blur. No GPL libraries are packed.
The `youtubedl-android` ffmpeg is no longer used. The five source archives go with every APK
(`Documents\clips-sample\source-offer\android-ffmpeg`, checksums in `ffmpeg/sources.sha256`).
Tested on the virtual phone (x86_64 build): 6 of 6, captions drawn in all three shapes. The arm64 build compiled but has
not run on a phone yet.

## Sign-in and live streams on the phone (built Dec 14)

A phone app cannot read another browser's sign-in, so the app shows YouTube's sign-in page itself (`SignInActivity`),
takes the cookies for one fetch and wipes them. Live streams are recorded from their start (`Recorder`).
Google may refuse to sign in inside an app; the app does not disguise itself to get round that.
