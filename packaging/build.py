"""Builds ClipsSetup.exe: one Windows setup file with the clips tool, its own Python and yt-dlp inside.
ffmpeg and Deno are not put in: setup.cs downloads one pinned build of each during install and checks its SHA-256.
Needs only what Windows and this PC already have: Python 3.12 with tkinter, the C# compiler that ships with Windows,
and yt-dlp's plain-Python release. Building downloads nothing.

    python build.py --ytdlp <yt-dlp> --ytdlp-source <yt-dlp.tar.gz> --out ClipsSetup.exe
"""
import argparse
import compileall
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(HERE)
PY = sys.base_prefix

APP = ["clips_core.py", "clips_ffmpeg.py", "clips_cli.py", "clips_window.py", "clips_youtube.py", "clips_signin.py",
       "clips_youtube_window.py", "clips_update.py", "clips_upload.py", "Clips.pyw", "clips.ico",
       "addon/__init__.py", "addon/state.py", "addon/fetch.py", "addon/engine.py", "addon/choose.py", "addon/panel.py",
       "addon/criteria.txt"]
RUNTIME = ["python.exe", "pythonw.exe", "python3.dll", "python312.dll", "vcruntime140.dll", "vcruntime140_1.dll"]
DLLS = ["_ctypes.pyd", "_tkinter.pyd", "tcl86t.dll", "tk86t.dll", "libffi-8.dll", "zlib1.dll", "_bz2.pyd", "_lzma.pyd",
        "_decimal.pyd", "_elementtree.pyd", "pyexpat.pyd", "select.pyd", "unicodedata.pyd", "winsound.pyd", "_queue.pyd",
        "_uuid.pyd", "_hashlib.pyd", "libcrypto-3.dll", "_socket.pyd", "_ssl.pyd", "libssl-3.dll",
        "_overlapped.pyd", "_asyncio.pyd", "_multiprocessing.pyd", "_sqlite3.pyd", "sqlite3.dll", "_zoneinfo.pyd", "_wmi.pyd"]   # yt-dlp needs these
SKIP_LIB = {"site-packages", "test", "tests", "idlelib", "turtledemo", "ensurepip", "venv", "lib2to3", "pydoc_data",
            "__pycache__", "distutils"}
SOURCES = """Where the parts of Clips (no AI) come from, and their source code

Clips (no AI)   the program itself, from The Smithy. No AI; no network code except Get from YouTube.
Python 3.12     runtime\\, the Python Software Foundation licence (Python-LICENSE.txt).
                Source: https://www.python.org/downloads/source/
ffmpeg 9.0.2    ffmpeg\\, a GPL v3 build (FFmpeg-GPL-3.0.txt, FFmpeg-build-readme.txt). Not part of the setup file:
                setup downloaded it on this computer from its builder's release,
                https://github.com/GyanD/codexffmpeg/releases/tag/9.0.2
                ffmpeg source: https://github.com/FFmpeg/FFmpeg/commit/946fcce07b
                build and its libraries: https://www.gyan.dev/ffmpeg/builds/
Deno 2.9.9      deno\\, the MIT licence (Deno-MIT.txt). Not part of the setup file: setup downloaded it from
                https://github.com/denoland/deno/releases/tag/v2.9.9, where its source and the licences of the
                parts built into it are.
yt-dlp          yt-dlp\\, yt-dlp's plain-Python release, the Unlicense (yt-dlp-Unlicense.txt), with two small
                permissive parts inside (meriyah, ISC; astring, MIT: their notices are in its source).
                No GPL code. Source: the release tarball yt-dlp.tar.gz, https://github.com/yt-dlp/yt-dlp
"""
OFFER = """Written offer of source code

yt-dlp 2026.12.12 (plain-Python release, Unlicense), in the yt-dlp folder
  Its source is the release file yt-dlp.tar.gz, SHA-256 %YTSHA%. It is supplied with ClipsSetup.exe in the folder
  source-offer, or on the same download page. Newer versions, if you use Update yt-dlp: https://github.com/yt-dlp/yt-dlp/releases

For at least three years after you received this program, the person or business that gave it to you will give you a
copy of the source named above on request, for no more than the cost of sending it.

ffmpeg (GPL v3) is not supplied with this program. Setup downloaded it on this computer from its builder,
https://github.com/GyanD/codexffmpeg/releases/tag/9.0.2, who provides it and its source information:
https://www.gyan.dev/ffmpeg/builds/

Deno (MIT) is not supplied with this program either. Setup downloaded it from
https://github.com/denoland/deno/releases/tag/v2.9.9, which also has its source.
"""
ABOUT = """Clips (no AI)

Cuts a long video into short vertical clips. It finds the likely best stretches from loudness, speech, scene changes
and your own hints, and your original videos are never changed. No AI is used unless you switch on the optional AI
add-on, which you download yourself and which runs only on this computer. Its captions use NVIDIA's Parakeet TDT 0.6B v3
(CC-BY-4.0, https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3), run by parakeet.cpp (MIT); clips are chosen by
Qwen3.5-9B (Apache-2.0) or Inkling 2 Mini (Apache-2.0), run by llama.cpp (MIT).

Parts inside this install, each under its own licence (see the LICENSES folder next to this program):
  Python 3.12 (PSF licence), yt-dlp (Unlicense), and, downloaded by setup from their makers, ffmpeg 9.0.2 (GPL v3)
  and Deno 2.9.9 (MIT).
  Where to get their source code, and our written offer of it: LICENSES\\SOURCES.txt and SOURCE-OFFER.txt

Get from YouTube fetches only what you ask for, and only subtitles the creator uploaded. It is not signed in unless you
choose a browser under Sign in; then your YouTube sign-in is read from that browser on this computer and sent only to
YouTube. This program never asks for or stores a password.
Only fetch videos you own or have permission to use; YouTube's terms restrict downloading otherwise.
Apart from setup fetching ffmpeg and Deno once, it is the only part of this program that uses the internet.
"""
DENO_MIT = """MIT License

Copyright 2018-2026 the Deno authors

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of
the Software, and to permit persons to whom the Software is furnished to do so,
subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS
FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER
IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
"""
UNLICENSE = """This is free and unencumbered software released into the public domain.

Anyone is free to copy, modify, publish, use, compile, sell, or distribute this software, either in source code form or
as a compiled binary, for any purpose, commercial or non-commercial, and by any means.

In jurisdictions that recognize copyright laws, the author or authors of this software dedicate any and all copyright
interest in the software to the public domain. We make this dedication for the benefit of the public at large and to the
detriment of our heirs and successors. We intend this dedication to be an overt act of relinquishment in perpetuity of
all present and future rights to this software under copyright law.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS BE
LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT
OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

For more information, please refer to <https://unlicense.org>
"""


def put(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(text)


def stage(root, ytdlp, ytdlp_source_sha, version, google=None):
    for f in APP:
        put(os.path.join(TOOL, f), os.path.join(root, "app", f))
    for f in RUNTIME:
        put(os.path.join(PY, f), os.path.join(root, "runtime", f))
    for f in DLLS:
        put(os.path.join(PY, "DLLs", f), os.path.join(root, "runtime", "DLLs", f))
    shutil.copytree(os.path.join(PY, "Lib"), os.path.join(root, "runtime", "Lib"),
                    ignore=lambda d, names: [n for n in names if n in SKIP_LIB])
    shutil.copytree(os.path.join(PY, "tcl"), os.path.join(root, "runtime", "tcl"))
    # only these folders are searched, so nothing of another Python on the computer is ever used
    write(os.path.join(root, "runtime", "python312._pth"), "Lib\nDLLs\n..\\app\n.\n")
    put(os.path.join(PY, "LICENSE.txt"), os.path.join(root, "LICENSES", "Python-LICENSE.txt"))
    put(ytdlp, os.path.join(root, "yt-dlp", "yt-dlp"))
    write(os.path.join(root, "LICENSES", "yt-dlp-Unlicense.txt"), UNLICENSE)
    write(os.path.join(root, "LICENSES", "Deno-MIT.txt"), DENO_MIT)
    write(os.path.join(root, "LICENSES", "SOURCES.txt"), SOURCES)
    write(os.path.join(root, "LICENSES", "SOURCE-OFFER.txt"), OFFER.replace("%YTSHA%", ytdlp_source_sha))
    write(os.path.join(root, "ABOUT.txt"), ABOUT)
    write(os.path.join(root, "app", "version.txt"), version)
    write(os.path.join(root, "app", "base.txt"), base_of())
    if google:      # the upload connection built in, so the user only signs in (never kept in the source)
        write(os.path.join(root, "app", "google_client.json"),
              json.dumps({k: google[k] for k in ("client_id", "client_secret")}))
    put(os.path.join(TOOL, "README.md"), os.path.join(root, "README.md"))
    # compiled once, never checked against the source, so the installed copy never writes or recompiles
    for d in (os.path.join(root, "runtime", "Lib"), os.path.join(root, "app")):
        compileall.compile_dir(d, quiet=2, workers=0, stripdir=root,       # no paths of the building computer in the files
                               invalidation_mode=__import__("py_compile").PycInvalidationMode.UNCHECKED_HASH)


def zip_up(root, out):
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for base, _, files in os.walk(root):
            for f in sorted(files):
                full = os.path.join(base, f)
                z.write(full, os.path.relpath(full, root).replace(os.sep, "/"))


def base_of():
    """What an update cannot replace (Python, ffmpeg, Deno). It changes only when the full setup file is needed."""
    with open(os.path.join(HERE, "setup.cs"), encoding="utf-8") as f:
        pins = re.findall(r'const string (?:Ff|Deno)Sha = "([0-9a-f]{64})"', f.read())
    assert len(pins) == 2
    return hashlib.sha256(repr((sys.version_info[:3], RUNTIME, DLLS, pins)).encode()).hexdigest()[:16]


def write_update(root, out, version, base):
    """ClipsUpdate.zip (the app's own files) and ClipsUpdate.txt, which go on the release beside the setup file."""
    folder = os.path.dirname(os.path.abspath(out))
    packed = os.path.join(folder, "ClipsUpdate.zip")
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for top in ("app", "LICENSES", "README.md", "ABOUT.txt"):
            full = os.path.join(root, top)
            found = [full] if os.path.isfile(full) else [os.path.join(b, f) for b, _, fs in os.walk(full) for f in sorted(fs)]
            for f in found:
                z.write(f, os.path.relpath(f, root).replace(os.sep, "/"))
    with open(packed, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    with open(os.path.join(folder, "ClipsUpdate.txt"), "w", encoding="ascii", newline="") as f:
        f.write("%s %s %s\n" % (version, digest, base))
    print("update package %.1f MB" % (os.path.getsize(packed) / 1e6))


def compile_setup(payload, out):
    csc = glob.glob(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Microsoft.NET", "Framework64", "v4*", "csc.exe"))[0]
    refs = "System.Windows.Forms.dll,System.Drawing.dll,System.IO.Compression.dll,System.IO.Compression.FileSystem.dll"
    r = subprocess.run([csc, "/nologo", "/optimize", "/target:winexe", "/out:" + out, "/win32icon:" + os.path.join(TOOL, "clips.ico"),
                        "/win32manifest:" + os.path.join(HERE, "setup.manifest"), "/resource:%s,payload" % payload,
                        "/reference:" + refs, os.path.join(HERE, "setup.cs")], capture_output=True, text=True,
                       creationflags=0x08000000)
    if r.returncode:
        sys.exit("The setup program did not compile:\n" + r.stdout + r.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ytdlp", required=True, help="yt-dlp's plain-Python release (the file called yt-dlp)")
    ap.add_argument("--ytdlp-source", required=True, help="the matching yt-dlp.tar.gz; its SHA-256 goes in the written offer")
    ap.add_argument("--out", default="ClipsSetup.exe")
    ap.add_argument("--google", action="store_true", help="build in the upload connection this computer is set up with")
    a = ap.parse_args()
    work = tempfile.mkdtemp(prefix="clipsbuild_")
    try:
        root = os.path.join(work, "payload")
        with open(a.ytdlp_source, "rb") as f:
            source_sha = hashlib.sha256(f.read()).hexdigest()
        version = time.strftime("%Y.%m.%d.%H%M", time.gmtime())      # what Check for updates compares
        google = None
        if a.google:
            sys.path.insert(0, TOOL)
            import clips_upload
            google = clips_upload.kept()
            if not google:
                sys.exit("Connect the channel in Clips on this computer first; there is no connection to build in.")
        stage(root, os.path.abspath(a.ytdlp), source_sha, version, google=google)
        payload = os.path.join(work, "payload.zip")
        zip_up(root, payload)
        compile_setup(payload, os.path.abspath(a.out))
        write_update(root, a.out, version, base_of())
    finally:
        shutil.rmtree(work, ignore_errors=True)
    with open(a.out, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    note = os.path.splitext(os.path.abspath(a.out))[0] + ".version.txt"
    with open(note, "w", encoding="ascii", newline="") as f:          # goes on the release beside the setup file
        f.write("%s %s\n" % (version, digest))
    print("version %s, note in %s" % (version, note))
    print("%s  %.0f MB  sha256 %s" % (a.out, os.path.getsize(a.out) / 1e6, digest))


if __name__ == "__main__":
    main()
