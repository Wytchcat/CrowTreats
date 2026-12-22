"""The test part of scripts/check.sh: every tests/test_*.py not listed in scripts/check-skip.txt, several at a time,
on the throwaway copy. Failures are re-run and triaged by suite_rerun.py (docs/test-rerun-plan.md); its logs go to
the real repo's test-logs/. Same file in every Othos-family repo.
Arguments: <throwaway copy> <repo> <label> <file to write the failed names to>"""
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

run, root, label, failed_file = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
sys.path.insert(0, str(run))
import suite_rerun  # noqa: E402

LIMIT = 120     # seconds; anything slower is left out in check-skip.txt
skip = {}
for line in (root / "scripts" / "check-skip.txt").read_text(encoding="utf-8").splitlines():
    if line.strip() and not line.startswith("#"):
        name, _, why = line.partition(" ")
        skip[name] = why.strip()
names = sorted(p.stem for p in (root / "tests").glob("test_*.py"))
tests = [n for n in names if n not in skip]

# settings files a fresh clone does not have (they are never committed): made in the copy only
for made, starter in (("worker.json", "worker.example.json"), ("personal.json", None), ("smithy.json", None)):
    if not (run / made).exists():
        if starter and (run / starter).exists():
            (run / made).write_bytes((run / starter).read_bytes())
        elif made == "smithy.json":
            (run / made).write_text("{}", encoding="utf-8")

env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}      # no test may reach a real service
env["PYTHONPATH"] = str(run)


def once(name):
    try:
        r = subprocess.run([sys.executable, str(run / "tests" / f"{name}.py")], cwd=run, capture_output=True, text=True,
                           errors="replace", timeout=LIMIT, env=env, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        return 1, "timeout"


with ThreadPoolExecutor(max(2, min(8, os.cpu_count() or 2))) as pool:
    first = dict(zip(tests, pool.map(once, tests)))
skipped_checks = sum(1 for _, out in first.values() for line in out.splitlines() if line.lstrip().lower().startswith("skip"))


def run_one(name):
    return first.pop(name) if name in first else once(name)     # re-runs happen one at a time


texts = {n: (root / "tests" / f"{n}.py").read_text(encoding="utf-8", errors="replace") for n in names}
failed, _ = suite_rerun.run_suite(tests, run_one, root / "test-logs", label, texts=texts)
failed_file.write_text("".join(f"{n}\n" for n in failed), encoding="utf-8")
if skipped_checks:
    print(f"{skipped_checks} checks inside those tests said 'skip' (they need files only the PC has).")
left = {n: skip[n] for n in names if n in skip}
if left:
    print(f"\nLEFT OUT, not checked here ({len(left)} test files; run them on the PC the usual way):")
    for why in sorted(set(left.values())):
        group = [n for n, w in left.items() if w == why]
        print(f"  {why}:")
        print("    " + ", ".join(n[5:] + (" [safety]" if suite_rerun.is_safety(n, texts[n]) else "") for n in group))
for n in sorted(set(skip) - set(names)):
    print(f"note: check-skip.txt names {n}, which no longer exists")
sys.exit(1 if failed else 0)
