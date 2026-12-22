# CrowTreats handoff (Dec 19 2026, 01:20 PST; replaces the Dec 14 version)

This repository is public for now, so keep private details out of it. Read CLAUDE.md first. Start nothing until
Wytchy asks; propose changes first and wait for the go-ahead. No AI in this tool.

## AI add-on, first build (Dec 22 2026, CrowTreats PR 61; newer than the rest of this note)
An optional AI add-on is in `addon/`, off by default, so "No AI" below now means the base program only. Wytchy approved
the build and the model download. Tests passed on the laptop (clips, AI, hidden window, installer). A real run on a
10-minute piece on the processor (the laptop's graphics could not hold the model) took about 9 minutes and chose 1 clip.
Open: what the client calls a usable clip (`addon/criteria.txt`), a speed test on the client's PC (Radeon VII), caption
accuracy not checked, the window not yet seen on screen, the phone remote not built.

## State, checked Dec 19 2026 01:15-01:20 PST
- main is at 974aaf9 (PR 58 merged). No open PRs. All earlier work is merged, including the Android ffmpeg built from
  source (branch claude/android-own-ffmpeg is on main).
- Newest published release: windows-2026-12-14-signin (Windows and Android files). Installed on the laptop:
  Windows 2026.12.17.0818. Android version in the source: 0.3.0.
- Tests run Dec 19 on the laptop with CLIPS_FFMPEG_DIR unset: tests/test_clips.py, tests/test_window.py (hidden
  desktop) and packaging/test_installer.py all passed.

## Last change (PR 58, Dec 19)
The program now looks for ffmpeg and Deno in the folder the installer used (%LOCALAPPDATA%\Programs\ClipsNoAI) when
they are not on the PATH, so a source checkout or test run never needs its own download. The installer already keeps
ffmpeg and Deno and downloads them only if they are missing or the pinned SHA-256 changed, which happens only when a
newer version is pinned in packaging/setup.cs.

## Not checked now (carried over from the Dec 17 handoff)
- Android on a real phone: install, fetch from a link, review, trim, save, and connect to YouTube and upload.
- A real sign-in (own video) download, live recording, Opera sign-in, a batch upload of several clips on the PC.
- Held ideas, none approved: add text to clips; limit the finished product to videos the user owns; Google app
  verification before selling; a general GitHub account and a private repo once the client has GitHub; a second
  Android client if it goes on the Play Store; the AI add-on after the client approves it (docs/clip-tool-ai-roadmap.md);
  yt-dlp update on the phone; battery and storage warnings; code-signing choice; phone and PC upload schedules do not
  know about each other.

## Branches
Twelve old claude/* branches from Dec 13-18 held nothing that was not already on main (checked Dec 19). They were
deleted Dec 19 (local and origin, no force) on Wytchy's say-so; their last commit ids are kept as restore points in the
Othos-agent handoff note for CrowTreats (handoffs\crowtreats). About 45 other older claude/* branches remain, not
examined.

## For whoever builds next
- Windows release: `python packaging/build.py --google`, always with --google. Every GitHub release must carry both
  ClipsSetup.exe and CrowTreats.apk (with the ffmpeg source archives), or a README "latest" download link breaks.
- Android: build with the Gradle wrapper script kept beside the checkout, virtual phone windowless only. Check the APK
  for the PC user name before publishing.
- Window tests run only on a hidden desktop; nothing may flash on the screen.

## Standing rules
- main is the only long-lived branch. Push and open a PR without asking; merge only when every test passes. Never
  force-push. Commit explicit paths. Name PRs with the project and repo, e.g. CrowTreats PR 58 (Wytchcat/CrowTreats#58).
- Every clips feature gets a Windows and an Android version. Android is a view-and-command remote; no AI on the phone.
- Downloads need Wytchy's own yes. No cookies or passwords stored.

## Next step
Wytchy's real-phone test, when they resume. Fix what it shows (propose first).
