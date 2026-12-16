"""Check for updates: asks this app's GitHub release page whether a newer ClipsSetup.exe is there.

Loaded only when the button is pressed. Normally only the app's own files are fetched (ClipsUpdate.zip) and put in
place; Python, ffmpeg and Deno stay. The build marks what those are in app/base.txt, and if a release's mark is
different, the whole ClipsSetup.exe is used instead. ClipsUpdate.txt is "<version> <SHA-256 of the zip> <mark>";
ClipsSetup.version.txt is "<version> <SHA-256 of the exe>". A download is used only if its SHA-256 is the one in its
note. Nothing about this computer is sent.
"""
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile

import clips_core as core

RELEASE = "https://github.com/Wytchcat/CrowTreats/releases/latest/download/"
APP = os.path.dirname(os.path.abspath(__file__))


def installed(app=APP):
    """The version setup put here, or "" for a copy it did not install."""
    try:
        with open(os.path.join(app, "version.txt"), encoding="ascii") as f:
            return f.read().strip()
    except (OSError, ValueError):
        return ""


def base(app=APP):
    """The mark of the Python, ffmpeg and Deno this install has, or ""."""
    try:
        with open(os.path.join(app, "base.txt"), encoding="ascii") as f:
            return f.read().strip()
    except (OSError, ValueError):
        return ""


def _note(name, patterns, open_url):
    try:
        with open_url(RELEASE + name, timeout=30) as r:
            note = r.read(200).decode("ascii").split()
    except (OSError, ValueError) as e:
        raise core.ClipsError("Could not check for updates. Check the internet and try again. (%s)" % e)
    if len(note) != len(patterns) or not all(re.fullmatch(p, x) for p, x in zip(patterns, note)):
        raise core.ClipsError("Could not check for updates: the release page's version note is not readable.")
    return tuple(note)


VERSION, SHA = r"\d{4}\.\d\d\.\d\d\.\d{4}", "[0-9a-f]{64}"


def newest(open_url=urllib.request.urlopen):
    """(version, sha256) of the setup file on the release page."""
    return _note("ClipsSetup.version.txt", (VERSION, SHA), open_url)


def newest_files(open_url=urllib.request.urlopen):
    """(version, sha256, mark) of the app's own files on the release page."""
    return _note("ClipsUpdate.txt", (VERSION, SHA, "[0-9a-f]{16}"), open_url)


def download(sha, report=None, cancel=None, open_url=urllib.request.urlopen, name="ClipsSetup.exe"):
    """Fetches a file of the release into a new temp folder and returns its path, only if its checksum matches."""
    path = os.path.join(tempfile.mkdtemp(prefix="clips_update_"), name)
    have, digest = 0, hashlib.sha256()
    try:
        with open_url(RELEASE + name, timeout=60) as r, open(path, "wb") as f:
            size = int(r.headers.get("Content-Length") or 0)
            while True:
                if cancel is not None and cancel.is_set():
                    raise core.ClipsError("Cancelled.")
                block = r.read(1 << 16)
                if not block:
                    break
                f.write(block)
                digest.update(block)
                have += len(block)
                if report:
                    report(have, max(size, have), "Downloading the update, %d MB" % (have // 1000000))
        if digest.hexdigest() != sha:
            raise core.ClipsError("The download did not match its published checksum, so it was not run.")
    except core.ClipsError:
        remove(path)
        raise
    except (OSError, ValueError) as e:
        remove(path)
        raise core.ClipsError("The update could not be downloaded: %s" % e)
    return path


def remove(path):
    try:
        os.remove(path)
        os.rmdir(os.path.dirname(path))
    except OSError:
        pass


def apply(path, app=APP):
    """Puts the files of ClipsUpdate.zip into this install. All of them or none: on any fault the old ones go back."""
    root = os.path.dirname(app)
    work = tempfile.mkdtemp(prefix="update_", dir=root)
    put, new = [], []
    try:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            for n in names:
                parts = n.split("/")
                if ".." in parts or "" in parts or "\\" in n or ":" in n or parts[0] not in ("app", "LICENSES", "README.md", "ABOUT.txt"):
                    raise core.ClipsError("The update file is damaged, so nothing was changed.")
            z.extractall(work, names)
        # version.txt goes last: until then the install still counts as the old one
        for n in sorted(names, key=lambda n: n == "app/version.txt"):
            target, old = os.path.join(root, *n.split("/")), None
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if os.path.exists(target):
                old = os.path.join(work, "old%d" % len(put))
                os.replace(target, old)
            else:
                new.append(target)
            put.append((target, old))
            os.replace(os.path.join(work, *n.split("/")), target)
        log = os.path.join(root, "install.log")
        if new and os.path.isfile(log):           # so that uninstall removes them too
            with open(log, "a", encoding="utf-8", newline="\r\n") as f:
                f.write("".join(t + "\n" for t in new))
    except (OSError, zipfile.BadZipFile, core.ClipsError) as e:
        for target, old in reversed(put):
            try:
                if old:
                    os.replace(old, target)
                elif os.path.exists(target):
                    os.remove(target)
            except OSError:
                pass
        raise e if isinstance(e, core.ClipsError) else core.ClipsError("The update could not be put in place: %s" % e)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        remove(path)


def restart(app=APP):
    """Opens Clips again, from the new files."""
    python = os.path.join(os.path.dirname(app), "runtime", "pythonw.exe")
    subprocess.Popen([python, "-B", os.path.join(app, "Clips.pyw")], cwd=app)


def run_setup(path, app=APP):
    """Opens the setup window on this install's folder."""
    subprocess.Popen([path, "/D=" + os.path.dirname(app)], cwd=os.path.dirname(path))
