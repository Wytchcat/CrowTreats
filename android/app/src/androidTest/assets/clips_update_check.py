"""For UpdateTest only: a made-up yt-dlp release, served from memory."""
import hashlib
import importlib
import io
import json
import os
import shutil
import sys
import zipfile


def release(good):
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("yt_dlp/__init__.py", "from . import version\nclass utils: pass\n")
        f.writestr("yt_dlp/version.py", "__version__ = '2099.1.1'\n")
    data = b"#!/usr/bin/env python3\n" + z.getvalue()
    digest = hashlib.sha256(data if good else b"other").hexdigest()

    def open_url(url, timeout=0):
        return io.BytesIO(("%s  yt-dlp\n" % digest).encode() if url.endswith("SHA2-256SUMS") else data)
    return open_url


def fetcher():
    sys.modules.pop("clips_fetch", None)
    return importlib.import_module("clips_fetch")


def run():
    folder = os.path.dirname(fetcher()._updated_path())
    shutil.rmtree(folder, ignore_errors=True)
    out = []
    f = fetcher()
    try:
        f.update(release(False))
        out.append("bad accepted")
    except Exception:
        out.append("bad refused, %s" % f.version())
    got = json.loads(f.update(release(True)))
    out.append("good %s %s" % (got["changed"], got["version"]))
    out.append("again %s" % json.loads(f.update(release(True)))["changed"])
    out.append("reloaded %s" % fetcher().version())
    with open(f._updated_path(), "wb") as broken:
        broken.write(b"not a zip")
    out.append("damaged %s" % fetcher().version())
    shutil.rmtree(folder, ignore_errors=True)
    fetcher()
    return "; ".join(out)
