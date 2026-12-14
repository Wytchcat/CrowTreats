# Rule: every clips feature also gets an Android version

Set by Rebecca on Dec 14 2026 (her words, kept short): anything built for the clips tool will have an Android version as
well. The AI parts are hosted on the client's PC, and the Android app is a view-only version with command options,
because the phone is not going to hold the AI.

## What this means when building
- **Standalone, no AI (built):** a separate, self-contained Android app (`android/`). It runs on the phone.
- **AI features (future):** the models run on the client's PC only. The Android app never runs an AI model. It becomes a
  viewer and remote: it shows what the PC is doing (jobs, progress, suggestions, finished clips) and sends commands
  (start, pause, cancel, approve a pick) to the PC.
- Every new clips feature (Windows) needs an Android answer in its plan: either the phone does it itself (no AI), or the
  phone shows and commands it (AI). Say which, in the plan, before building.
- The phone only sends short fixed commands plus a job number; the PC decides what is allowed (the same safe-by-design
  rules as Othos's phone plan: expiring one-use commands, notifications that never carry content, a lost phone can pause and
  cancel but not read files). See `docs/clip-tool-ai-roadmap.md` for the staged AI add-on.

## Not yet
The client has not yet approved the AI model (expected after the Android standalone is done). Nothing for the PC link is
built; nothing in the standalone Android design blocks it.
