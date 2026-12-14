# Android app: progress

- 2026-12-13 23:50 Plan written (`PLAN.md`). Toolchain on the PC: JDK 21 (Temurin) is there; no Android SDK, no Gradle, no adb, no emulator, no phone known. Waiting for Rebecca's yes to download the official pieces (sizes in the thread report).
- 2026-12-14 00:25 Empty app builds (AGP 9.5.3, Gradle 9.9.4, SDK 35, build-tools 36); runs on a hidden, windowless Android 15 emulator; Share-from-YouTube opens it with the link (11 unit tests, 2 on-device tests pass; fake share by adb). No Python/ffmpeg yet.
- 2026-12-14 00:40 Spike done: the PC's `clips_core.py` + `clips_ffmpeg.py` run unchanged in the app; yt-dlp 2026.12.12 looks a video up (1080p; same no-JavaScript-runtime warning as the PC); on the x86_64 emulator (software video encoding) a 100 s 360p video measures in 3 s and a 21 s 1080x1920 clip cuts in 32 to 48 s. Debug APK 142 MB. Not yet checked: captions seen on screen, speed on a real phone, the PC test file run on the device.
