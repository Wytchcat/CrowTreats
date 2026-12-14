# CrowTreats handoff (Dec 14 2026, 10:57)

Paths are under your user folder (%USERPROFILE%). This repository is public for now, so keep private details out of it.
Local checkout: Documents\CrowTreats. Read its CLAUDE.md first.

## Done (on main)
- Windows clips tool, no AI: window, installer, YouTube fetch, opt-in browser sign-in, live streams. The installer
  fetches ffmpeg and Deno at setup.
- Installer: Documents\clips-sample\ClipsSetup.exe, SHA-256 adacfb2c0ac5132f2e09631a55910fdf3e960066ce6f261b8f0b291c0fd37538.
- Source offer for the Windows side: Documents\clips-sample\source-offer.
- Android app (Chaquopy): screens, video link sharing, fetch screen, themed dialogs, licences screen. Last device tests
  on main: 6 of 6 on the virtual phone. No real phone, and no real fetch on it, yet.
- Docs: Android rule (docs\android-companion-rule.md), AI add-on roadmap (docs\clip-tool-ai-roadmap.md).

## Half done: Android ffmpeg built from source, LGPL only
You approved this ("Yes, build it on my PC"). Branch `claude/android-own-ffmpeg`, pushed, commit 262ab75. NOT merged,
NOT yet built or tested on Android. PC tests passed with its clips_ffmpeg.py change (49 tool tests, fetch 5 of 5,
window test 0 failed).
- NDK r28: Documents\Android\android-ndk-r28. Sources: Documents\Android\ffmpeg-src (checksums in
  android\ffmpeg\sources.sha256).
- Two compiles were restarted at 10:58 outside the Claude session, hidden: x86_64 (virtual phone) and arm64-v8a (real phones).
  Logs: Documents\Android\ffmpeg-src\build-x86_64.log and build-arm64-v8a.log. A finished log ends with a "done" line
  and EXIT=0. They keep running if the session closes (not after a restart of the PC).

## Resume, in order
1. Read the last lines of both logs. If one has no EXIT line and nothing is compiling, run it again:
   `python "$env:USERPROFILE\Documents\Android\build-ffmpeg-detached.py" x86_64` (then `arm64-v8a`).
   On a failure, fix android\ffmpeg\build.sh and rerun.
2. Success: android\app\src\main\jniLibs\<type>\libffmpeg.so and libffprobe.so exist for both types (the app build
   refuses to start without them).
3. In Documents\CrowTreats\android, build and test:
   `powershell -NoProfile -ExecutionPolicy Bypass -File ..\..\Android\agradle.ps1 connectedDebugAndroidTest --no-daemon`
   (about 9 minutes). Start the virtual phone first, hidden only: `python Documents\Android\emu.py start`.
   Check the test output says captions "drawn" for each shape; h264_mediacodec or the fonts may need fixes.
4. Update android\PLAN.md and PROGRESS.md; copy the five .tar.xz sources to
   Documents\clips-sample\source-offer\android-ffmpeg (they go with the APK).
5. Commit, PR into main, merge if every test passes. This repository is the clips tool's only home.
   Every new GitHub release must carry both ClipsSetup.exe and CrowTreats.apk (with the ffmpeg source archives), or
   one of the README's "latest" download links breaks.
6. Later: yt-dlp update on the phone, battery and storage warnings, real fetch retest, real phone test, Android
   sign-in and live recording (needs your decision), the AI add-on after the client approves it.

## Open PRs
- None open in CrowTreats (checked 10:53).

## Standing rules
- main is the only long-lived branch and the default. Push and open a PR without asking; merge only when every test
  passes. Never force-push. Commit explicit paths.
- Android is a view-and-command remote for PC-hosted AI; no AI on the phone.
- Downloads need your own yes (name, source, size). No cookies or passwords stored; never use your accounts.
- Nothing may flash on screen: window tests on a hidden desktop, the virtual phone windowless only.

## Only you can do
- Real sign-in and live-stream test on the client's PC (Chrome or Opera, in the app's own sign-in window; never tried with a real account).
- Test on a real phone.
- Code-signing choice; the client's approval of the AI model.
