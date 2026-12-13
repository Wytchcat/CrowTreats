"""Builds ClipsSetup.exe: one Windows setup file with the clips tool, its own Python, ffmpeg and yt-dlp inside.
Needs only what Windows and this PC already have: Python 3.12 with tkinter, the C# compiler that ships with Windows,
an unpacked ffmpeg build and yt-dlp.exe. Nothing is downloaded.

    python build.py --ffmpeg-dir <ffmpeg\\bin> --ytdlp <yt-dlp.exe> --out ClipsSetup.exe
"""
import argparse
import compileall
import glob
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(HERE)
PY = sys.base_prefix

APP = ["clips_core.py", "clips_ffmpeg.py", "clips_cli.py", "clips_window.py", "clips_youtube.py",
       "clips_youtube_window.py", "Clips.pyw", "clips.ico"]
RUNTIME = ["python.exe", "pythonw.exe", "python3.dll", "python312.dll", "vcruntime140.dll", "vcruntime140_1.dll"]
DLLS = ["_ctypes.pyd", "_tkinter.pyd", "tcl86t.dll", "tk86t.dll", "libffi-8.dll", "zlib1.dll", "_bz2.pyd", "_lzma.pyd",
        "_decimal.pyd", "_elementtree.pyd", "pyexpat.pyd", "select.pyd", "unicodedata.pyd", "winsound.pyd", "_queue.pyd",
        "_uuid.pyd", "_hashlib.pyd", "libcrypto-3.dll", "_socket.pyd", "_ssl.pyd", "libssl-3.dll"]
SKIP_LIB = {"site-packages", "test", "tests", "idlelib", "turtledemo", "ensurepip", "venv", "lib2to3", "pydoc_data",
            "__pycache__", "distutils"}
SOURCES = """Where the parts of Clips (no AI) come from, and their source code

Clips (no AI)   the program itself, from The Smithy. No AI; no network code except Get from YouTube.
Python 3.12     runtime\\, the Python Software Foundation licence (Python-LICENSE.txt).
                Source: https://www.python.org/downloads/source/
ffmpeg 9.0.2    ffmpeg\\, a GPL v3 build from www.gyan.dev (FFmpeg-GPL-3.0.txt, FFmpeg-build-readme.txt).
                ffmpeg source: https://github.com/FFmpeg/FFmpeg/commit/946fcce07b
                build and its libraries: https://www.gyan.dev/ffmpeg/builds/
yt-dlp          yt-dlp\\, the Unlicense (yt-dlp-Unlicense.txt). Its release file also contains GPL v3 code, so the
                combined file is under GPL v3 (FFmpeg-GPL-3.0.txt applies).
                Source: https://github.com/yt-dlp/yt-dlp
"""
OFFER = """Written offer of source code

ffmpeg 9.0.2 (GPL v3), in the ffmpeg folder
  Its source is the file ffmpeg-9.0.2.tar.xz, FFmpeg release n9.0.2, commit 946fcce07b,
  SHA-256 8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e.
  It is supplied with ClipsSetup.exe in the folder source-offer.

yt-dlp (its release file is under GPL v3), in the yt-dlp folder
  Its source for each version is at https://github.com/yt-dlp/yt-dlp/releases

For at least three years after you received this program, the person or business that gave it to you will give you a
copy of the source named above on request, for no more than the cost of sending it.

The ffmpeg build also contains other open-source libraries (x264, x265 and others). They and their versions are listed
in FFmpeg-build-readme.txt; the builder's page is https://www.gyan.dev/ffmpeg/builds/
"""
ABOUT = """Clips (no AI)

Cuts a long video into short vertical clips. It finds the likely best stretches from loudness, speech, scene changes
and your own hints; no AI model is used, and your original videos are never changed.

Parts inside this install, each under its own licence (see the LICENSES folder next to this program):
  Python 3.12 (PSF licence), ffmpeg 9.0.2 (GPL v3), yt-dlp (Unlicense; its release file also contains GPL v3 code).
  Where to get their source code, and our written offer of it: LICENSES\\SOURCES.txt and SOURCE-OFFER.txt

Get from YouTube fetches only what you ask for, with no cookies or logins, and only subtitles the creator uploaded.
Only fetch videos you own or have permission to use; YouTube's terms restrict downloading otherwise.
It is the only part of this program that uses the internet.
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


def stage(root, ffmpeg_dir, ytdlp):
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
    for f in ("ffmpeg.exe", "ffprobe.exe", "ffplay.exe"):
        put(os.path.join(ffmpeg_dir, f), os.path.join(root, "ffmpeg", "bin", f))
    top = os.path.dirname(ffmpeg_dir)
    put(os.path.join(top, "LICENSE"), os.path.join(root, "LICENSES", "FFmpeg-GPL-3.0.txt"))
    put(os.path.join(top, "README.txt"), os.path.join(root, "LICENSES", "FFmpeg-build-readme.txt"))
    put(os.path.join(PY, "LICENSE.txt"), os.path.join(root, "LICENSES", "Python-LICENSE.txt"))
    put(ytdlp, os.path.join(root, "yt-dlp", "yt-dlp.exe"))
    write(os.path.join(root, "LICENSES", "yt-dlp-Unlicense.txt"), UNLICENSE)
    write(os.path.join(root, "LICENSES", "SOURCES.txt"), SOURCES)
    write(os.path.join(root, "LICENSES", "SOURCE-OFFER.txt"), OFFER)
    write(os.path.join(root, "ABOUT.txt"), ABOUT)
    put(os.path.join(TOOL, "README.md"), os.path.join(root, "README.md"))
    # compiled once, never checked against the source, so the installed copy never writes or recompiles
    for d in (os.path.join(root, "runtime", "Lib"), os.path.join(root, "app")):
        compileall.compile_dir(d, quiet=2, workers=0, invalidation_mode=__import__("py_compile").PycInvalidationMode.UNCHECKED_HASH)


def zip_up(root, out):
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for base, _, files in os.walk(root):
            for f in sorted(files):
                full = os.path.join(base, f)
                z.write(full, os.path.relpath(full, root).replace(os.sep, "/"))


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
    ap.add_argument("--ffmpeg-dir", required=True, help="the folder holding ffmpeg.exe, ffprobe.exe and ffplay.exe")
    ap.add_argument("--ytdlp", required=True)
    ap.add_argument("--out", default="ClipsSetup.exe")
    a = ap.parse_args()
    work = tempfile.mkdtemp(prefix="clipsbuild_")
    try:
        root = os.path.join(work, "payload")
        stage(root, os.path.abspath(a.ffmpeg_dir), os.path.abspath(a.ytdlp))
        payload = os.path.join(work, "payload.zip")
        zip_up(root, payload)
        compile_setup(payload, os.path.abspath(a.out))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    with open(a.out, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    print("%s  %.0f MB  sha256 %s" % (a.out, os.path.getsize(a.out) / 1e6, digest))


if __name__ == "__main__":
    main()
