# Test re-run and triage plan (Dec 14 2026)

Applies to Othos (Othos-Project-Private), Smithy (The_Smithy), Firestarter and CrowTreats. The same `suite_rerun.py` is in each repo, with its own `test-logs/` (in CrowTreats it is `scripts/suite_rerun.py`, so type that path in the commands below). Rebecca set these rules on Dec 14; the project rule is that a test that fails and then passes on a re-run counts as passing.

## What a thread decides on its own

| Kind of failure | How it is told | Re-runs | Then |
|---|---|---|---|
| Environment: timeout, file lock, port or process already in use, a background program in the way | `suite_rerun.py` matches the error text (WinError 32/5/10048, PermissionError, database is locked, address in use, timeout...) | up to 3 | passes: counts as passing, logged. Still fails: goes to Rebecca |
| Real: anything else, a fix or a decision is needed. If unsure whether it is the environment, it is real | no environment match | 1 | passes: counts as passing, logged and suspect-logged. Fails again: goes to Rebecca |
| Caused by another project (e.g. a Smithy change) and not touching the code under test | counts only if the test passes on a clean copy of main without that change | after the re-runs | waiver, see below |

If a REAL failure's re-run shows an environment cause, the 3-re-run budget applies.

## Waiving a failure caused by another project

Allowed only if all are true: the test is not a safety test; it still fails after its re-runs; the diff does not touch the code the test checks; and it passes in a clean checkout of main (`python suite_rerun.py --waive=<test> --why="<reason>"` makes a `git archive origin/main` copy and runs it there; or pass `--clean-main=<dir>`). A waiver without that pass is refused. Every waiver is written to `test-logs/rerun-log.jsonl` and named in the PR.

## Safety tests: never waived, never re-run into a pass

Safety means self-harm plus domestic violence, hate, bullying and similar protective checks, and anything guarding the live Othos (more of this is planned later). A test counts as safety when its name has selfharm, searchgate, ask_before_search, turnguard, ownerpin, guest, live_guard, no_live, safety, crisis, helpline, domestic, violence, bullying, harass, abuse or protective, or a name part dv, hate, harm or suicide, or the test file mentions anywhere self-harm, suicide, domestic violence, hate speech, bullying, a helpline, a search gate or a safety test. When in doubt it is safety. Any failure of a safety test goes to Rebecca at once: no re-run counts, even if one would pass, and it is never waived (also named outright: test_notes_by_code, test_notes_natural, test_nov23_call_fixes, test_gauntlet_fixes, test_what_to_search, test_wordy_yes, test_guest_voice_starts; `SAFETY_PATTERNS` and `SAFETY_TESTS` in `suite_rerun.py`; new safety areas go there).

## The logs (`test-logs/`, committed, append-only)

- `rerun-log.jsonl`: every test that needed a re-run, and every waiver (time, label, class, re-run count, tail of the first failure).
- `suspect-log.jsonl`: re-run passes that could hide a real intermittent bug: a timeout, timing, model-dependent, or a REAL failure that passed. The same test landing here a second time is ESCALATED: a line is added to `needs-rebecca.md` and the thread tells her. It does not block the merge, because the test passed.
- `fix-to-do.md`: a test that needed re-runs under 3 or more different PRs or branches within 7 days is filed as a fix to do. Stop re-running it and fix it.

## How to run

- Smithy and Firestarter: `python suite_rerun.py --label=<PR>`; `--only=a,b` re-runs named files; `--skip=` skips. Window tests that need a desktop are run by the PC session.
- Put the re-run lines from the report in the PR description. Commit the new `test-logs/` lines with the PR.

## Not covered (by design)

A test that fails its re-runs, any failing safety test, and a waiver with no clean-main pass all stay open for Rebecca. A failure that existed before the change also blocks the merge (project rule).
