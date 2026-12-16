"""Check for updates: asks this app's GitHub release page whether a newer ClipsSetup.exe is there.

Loaded only when the button is pressed. The build writes app/version.txt (when it was built) and, beside
ClipsSetup.exe, ClipsSetup.version.txt ("<version> <SHA-256 of the exe>"); both go on the release. The setup file
is run only if its SHA-256 is the one in that note. Nothing about this computer is sent.
"""
import hashlib
import os
import re
import subprocess
import tempfile
import urllib.request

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


def newest(open_url=urllib.request.urlopen):
    """(version, sha256) of the setup file on the release page."""
    try:
        with open_url(RELEASE + "ClipsSetup.version.txt", timeout=30) as r:
            note = r.read(200).decode("ascii").split()
    except (OSError, ValueError) as e:
        raise core.ClipsError("Could not check for updates. Check the internet and try again. (%s)" % e)
    if len(note) != 2 or not re.fullmatch(r"\d{4}\.\d\d\.\d\d\.\d{4}", note[0]) or not re.fullmatch("[0-9a-f]{64}", note[1]):
        raise core.ClipsError("Could not check for updates: the release page's version note is not readable.")
    return note[0], note[1]


def download(sha, report=None, cancel=None, open_url=urllib.request.urlopen):
    """Fetches ClipsSetup.exe into a new temp folder and returns its path, only if its checksum matches."""
    path = os.path.join(tempfile.mkdtemp(prefix="clips_update_"), "ClipsSetup.exe")
    have, digest = 0, hashlib.sha256()
    try:
        with open_url(RELEASE + "ClipsSetup.exe", timeout=60) as r, open(path, "wb") as f:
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


def run_setup(path, app=APP):
    """Opens the setup window on this install's folder."""
    subprocess.Popen([path, "/D=" + os.path.dirname(app)], cwd=os.path.dirname(path))
