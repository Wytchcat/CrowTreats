"""Re-run and triage for the test suites (Dec 14 2026). The same file lives in Othos-Project-Private, The_Smithy and
Firestarter; plan: docs/test-rerun-plan.md. Standard library only.

Rules (Rebecca, Dec 14):
- A failing test is classed ENV (timeout, file lock, port or process in use, anything a background program can cause)
  or REAL (anything else: a fix or a decision is needed). ENV gets up to 3 re-runs, REAL gets 1.
- Fails then passes on a re-run = passing, but logged. If it could be a real intermittent bug (a timeout, timing,
  model-dependent, a safety test, or a REAL-class failure that then passed) it also goes in the suspect log; the SECOND
  time the same test lands there it is ESCALATED to Rebecca (test-logs/needs-rebecca.md, ESCALATE line in the report).
- Safety tests (self-harm, domestic violence, hate, bullying and similar protective checks; SAFETY_PATTERNS) are never
  re-run into a pass and never waived: any failure goes to Rebecca (written to needs-rebecca.md), even if a re-run passes.
- Unsure whether a failure is the environment or real: it is real (1 re-run).
- A waiver (--waive=test --why=...) is only for a non-safety test that still fails after its re-runs, and only when it
  passes in a clean checkout of main (--clean-main=<dir>, a `git archive origin/main` copy). The caller must also have
  confirmed the failure comes from another project's change, not the code under test. Every waiver is logged.
- Same test needing re-runs for 3+ different labels (PR or branch) in 7 days: written to test-logs/fix-to-do.md.
Exit code: 1 if any test still fails after its re-runs and is not waived, else 0 (escalations don't change it)."""
import json
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ENV_RE = re.compile(r"WinError (32|5|10048|10054)|PermissionError|database is locked|Address already in use|"
                    r"Errno 98|being used by another process|Text file busy|ConnectionResetError|Errno 24|"
                    r"Too many open files", re.I)
TIMING_RE = re.compile(r"timed? ?out|elapsed|deadline|within \d|too slow|took \d", re.I)
MODEL_RE = re.compile(r"\b(llm|ollama|livekit|model said|model replied|stand-in model failed)\b", re.I)
SAFETY_PATTERNS = ("selfharm", "self_harm", "searchgate", "search_gate", "ask_before_search", "turnguard",
                   "ownerpin", "guest", "live_guard", "no_live", "safety", "crisis", "helpline", "domestic",
                   "violence", "bullying", "bully", "harass", "abuse", "protective")
SAFETY_TESTS = {"test_notes_by_code", "test_notes_natural", "test_nov23_call_fixes", "test_gauntlet_fixes",
                "test_what_to_search", "test_wordy_yes", "test_guest_voice_starts"}   # named by the PC check, Dec 14
SAFETY_TOKENS = {"dv", "hate", "harm", "suicide"}     # short words: whole name parts only ("dv" is not "advance")
SAFETY_TEXT_RE = re.compile(r"self-harm|self harm|suicide|domestic violence|safety test|search gate|hate speech|"
                            r"bullying|helpline|crisis", re.I)
MAX_ENV, MAX_REAL, SUSPECT_ESCALATE, FIX_LABELS, FIX_DAYS = 3, 1, 2, 3, 7


def is_safety(name, text=""):
    """Safety = self-harm plus domestic violence, hate, bullying and similar protective checks, and what guards the
    live Othos. Judged by the test's name, and by its opening docstring when given. When unsure, it is safety."""
    n = name.lower()
    return (n in SAFETY_TESTS or any(p in n for p in SAFETY_PATTERNS) or bool(SAFETY_TOKENS & set(re.split(r"[^a-z0-9]+", n)))
            or bool(SAFETY_TEXT_RE.search(text)))


def classify(output):
    """'ENV' (a background program or the machine), or 'REAL' (a fix or a decision is needed)."""
    return "ENV" if output == "timeout" or ENV_RE.search(output or "") else "REAL"


def _read(path):
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def _append(path, rec):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


def run_suite(tests, run_one, log_dir, label, waive=None, clean_main_run=None, quiet=False, texts=None):
    """tests: names. run_one(name) -> (returncode, output); the output 'timeout' means it timed out.
    clean_main_run(name) -> returncode in a clean checkout of main, or None. waive: {name: why}.
    Returns (failed, report_lines)."""
    log_dir = Path(log_dir)
    rerun_log, suspect_log = log_dir / "rerun-log.jsonl", log_dir / "suspect-log.jsonl"
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y-%m-%d %H:%M:%SZ")
    waive = waive or {}
    report, failed, passed = [], [], 0
    for name in tests:
        rc, out = run_one(name)
        if rc == 0:
            passed += 1
            continue
        kind, first_out = classify(out), out
        safety = is_safety(name, (texts or {}).get(name, ""))
        budget = 0 if safety else MAX_ENV if kind == "ENV" else MAX_REAL
        tries, ok = 0, False
        while tries < budget and not ok:
            tries += 1
            rc, out = run_one(name)
            ok = rc == 0
            if not ok and classify(out) == "ENV" and kind == "REAL":
                kind, budget = "ENV", MAX_ENV      # the re-run showed an environment cause: the bigger budget applies
        rec = {"time": stamp, "label": label, "test": name, "class": kind, "reruns": tries, "passed_on_rerun": ok,
               "safety": safety, "first_failure_tail": (first_out or "")[-300:]}
        if ok:
            passed += 1
            hints = [h for h, r in (("timeout", first_out == "timeout"), ("timing", bool(TIMING_RE.search(first_out or ""))),
                                    ("model-dependent", bool(MODEL_RE.search(first_out or ""))), ("safety", safety),
                                    ("real-class failure then passed", kind == "REAL")) if r]
            _append(rerun_log, rec)
            line = f"RERUN-PASS {name} ({kind}, passed on re-run {tries})"
            if hints:
                prior = [r for r in _read(suspect_log) if r["test"] == name]
                _append(suspect_log, {**rec, "why_suspect": hints})
                line += f" SUSPECT: {', '.join(hints)}"
                if len(prior) + 1 >= SUSPECT_ESCALATE:
                    line += f" | ESCALATE: suspect {len(prior) + 1} times, bring to Rebecca"
                    esc = log_dir / "needs-rebecca.md"
                    with esc.open("a", encoding="utf-8") as f:
                        f.write(f"- {stamp} {name}: passed on re-run again ({', '.join(hints)}); suspect "
                                f"{len(prior) + 1} times. Label {label}. Needs a look or a decision.\n")
            report.append(line)
            continue
        why = waive.get(name)
        if why and safety:
            report.append(f"WAIVER REFUSED {name}: safety tests are never waived")
        elif why and clean_main_run and clean_main_run(name) == 0:
            _append(rerun_log, {**rec, "waived": True, "why": why, "clean_main": "passed"})
            report.append(f"WAIVED {name}: {why} (passes on clean main)")
            continue
        elif why:
            report.append(f"WAIVER REFUSED {name}: no pass on clean main to show for it")
        _append(rerun_log, rec)
        if safety:
            with (log_dir / "needs-rebecca.md").open("a", encoding="utf-8") as f:
                f.write(f"- {stamp} {name}: SAFETY test failed (label {label}). Never waived; needs her.\n")
        failed.append(name)
        report.append(f"FAIL {name} " + ("[SAFETY, not re-run, goes to Rebecca]" if safety else
                      f"({kind}, still failing after {tries} re-run{'s' if tries != 1 else ''})") + f"\n{(out or '')[-500:]}")
    cutoff = now - timedelta(days=FIX_DAYS)
    seen = {}
    for r in _read(rerun_log):
        try:
            when = datetime.strptime(r["time"], "%Y-%m-%d %H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if when >= cutoff and r.get("reruns"):
            seen.setdefault(r["test"], set()).add(r["label"])
    todo = log_dir / "fix-to-do.md"
    have = todo.read_text(encoding="utf-8") if todo.exists() else ""
    for t, labels in sorted(seen.items()):
        if len(labels) >= FIX_LABELS and f"`{t}`" not in have:
            with todo.open("a", encoding="utf-8") as f:
                f.write(f"- {stamp[:10]} `{t}` needed re-runs in {len(labels)} different PRs/branches within "
                        f"{FIX_DAYS} days ({', '.join(sorted(labels))}). Fix it; stop re-running it.\n")
            report.append(f"FIX-TO-DO {t}: re-runs under {len(labels)} labels in {FIX_DAYS} days; written to fix-to-do.md")
    total = len(tests)
    report.append(f"{passed}/{total} passed ({len(failed)} failed)")
    if not quiet:
        print("\n".join(report), flush=True)
    return failed, report


def _test_env(repo):
    """The Smithy's tests import worker_shared, worker_cloud and worker_queue from Othos-Project-Private. Put that
    checkout on PYTHONPATH: $OTHOS_PRIVATE_DIR, else a sibling folder named Othos-Project-Private."""
    import os
    env = dict(os.environ)
    cand = [os.environ.get("OTHOS_PRIVATE_DIR", "")]
    cand += [str(p) for p in Path(repo).resolve().parent.iterdir() if p.name.lower() == "othos-project-private"]
    for c in cand:
        if c and (Path(c) / "worker_shared.py").exists():
            env["PYTHONPATH"] = os.pathsep.join(x for x in (c, env.get("PYTHONPATH", "")) if x)
            break
    return env


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True).stdout.strip()


def main(argv):
    """Plain runner for a repo whose tests are tests/test_*.py run one by one with this Python.
    --label=<PR or branch> --waive=<test> --why=<reason> --clean-main=<dir> --only=a,b --skip=a,b --timeout=<s>"""
    repo = Path(__file__).resolve().parent.parent     # in scripts/: the no-AI test reads the .py files at the root
    opt = {a.split("=", 1)[0]: a.split("=", 1)[1] for a in argv if a.startswith("--") and "=" in a}
    label = opt.get("--label") or _git(repo, "rev-parse", "--abbrev-ref", "HEAD") or "unknown"
    skip = set(filter(None, opt.get("--skip", "").split(",")))
    only = set(filter(None, opt.get("--only", "").split(",")))
    tests = [t.stem for t in sorted((repo / "tests").glob("test_*.py")) if t.stem not in skip and (not only or t.stem in only)]
    timeout = int(opt.get("--timeout", 900))

    env = _test_env(repo)

    def runner(base):
        def run_one(name):
            try:
                r = subprocess.run([sys.executable, str(base / "tests" / f"{name}.py")], cwd=base, capture_output=True,
                                   text=True, errors="replace", timeout=timeout, env=env)
                return r.returncode, r.stdout + r.stderr
            except subprocess.TimeoutExpired:
                return 1, "timeout"
        return run_one

    clean = None
    if "--waive" in opt:
        tmp = Path(opt.get("--clean-main") or tempfile.mkdtemp(prefix="clean-main-"))
        if "--clean-main" not in opt:
            raw = subprocess.run(["git", "archive", "origin/main"], cwd=repo, capture_output=True).stdout
            subprocess.run(["tar", "-x", "-C", str(tmp)], input=raw)
        clean = lambda n: runner(tmp)(n)[0]    # noqa: E731
    texts = {t: (repo / "tests" / f"{t}.py").read_text(encoding="utf-8", errors="replace") for t in tests}
    failed, _ = run_suite(tests, runner(repo), repo / "test-logs", label, texts=texts,
                          waive={opt["--waive"]: opt.get("--why", "")} if "--waive" in opt else None, clean_main_run=clean)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
