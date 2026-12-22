"""Downloads the add-on's files, each checked against its SHA-256 before it is used. Only runs when asked."""
import hashlib
import os
import shutil
import urllib.error
import urllib.request
import zipfile

import clips_core as core
from addon import state


def fetch_all(cancel=None, progress=None, model=None, files=None, open_url=urllib.request.urlopen):
    """Every needed file that is not there yet. progress(done bytes, of bytes, what)."""
    files = files or state.FILES
    want = [n for n in state.needed(model) if not os.path.exists(state.path_of(n))]
    total = sum(files[n][3] for n in want)
    os.makedirs(state.data_dir(), exist_ok=True)
    if shutil.disk_usage(state.data_dir()).free < total * 1.05:
        raise core.ClipsError("Not enough room on the disk: about %.0f GB is needed." % (total / 1e9 + 1))
    before = 0
    for name in want:
        _, address, sha, size = files[name]
        report = (lambda got, b=before, n=name: progress(min(b + got, total), total,
                  "Downloading the %s: %.1f of %.1f GB" % (n, (b + got) / 1e9, total / 1e9))) if progress else None
        _one(address, sha, state.path_of(name), cancel, report, open_url)
        before += size


def _one(address, sha, target, cancel, report, open_url):
    """One file, continued from where an earlier try stopped. A zip is unpacked into the folder target."""
    part = target + ".part"
    os.makedirs(os.path.dirname(target), exist_ok=True)
    got = os.path.getsize(part) if os.path.exists(part) else 0
    req = urllib.request.Request(address, headers={"Range": "bytes=%d-" % got} if got else {})
    try:
        try:
            with open_url(req, timeout=60) as r:
                if got and getattr(r, "status", 200) != 206:      # it sent the whole file again
                    got = 0
                with open(part, "ab" if got else "wb") as f:
                    while True:
                        if cancel is not None and cancel.is_set():
                            raise core.ClipsError("Cancelled.")
                        block = r.read(1 << 20)
                        if not block:
                            break
                        f.write(block)
                        got += len(block)
                        if report:
                            report(got)
        except urllib.error.HTTPError as e:
            if e.code != 416:       # 416: nothing left to send, so check what is here
                raise
    except (urllib.error.URLError, OSError) as e:
        raise core.ClipsError("The download stopped (%s). Press Download again to carry on." % e)
    h = hashlib.sha256()
    with open(part, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    if h.hexdigest() != sha:
        os.remove(part)
        raise core.ClipsError("A downloaded file did not pass its check, so it was thrown away. Press Download again.")
    if not address.endswith(".zip"):
        os.replace(part, target)
        return
    new = target + ".new"
    shutil.rmtree(new, ignore_errors=True)
    with zipfile.ZipFile(part) as z:
        z.extractall(new)           # zipfile itself drops ".." and leading slashes; the zip is the pinned one
    shutil.rmtree(target, ignore_errors=True)
    os.replace(new, target)
    os.remove(part)
