"""Tries ClipsSetup.exe end to end on a hidden Windows desktop, in a temp folder, never on the user's screen.
ffmpeg's download is served by a stand-in server on this computer (from a copy of the pinned zip), so no internet is
needed; a failed and a wrong download are tried too. Then: install through the setup window, open the installed app, cut a clip with every network call blocked, remove it
through the uninstall pop-up, and look for anything left behind. A watcher looks for windows of any process it
starts on the user's own desktop and must see none.

Run: python test_installer.py [path\\to\\ClipsSetup.exe]     (builds one first if none is given)
Needs Documents\\ffmpeg*\\ffmpeg-9.0.2-essentials_build.zip (or CLIPS_FFMPEG_ZIP), the file the setup downloads, and the pinned Deno zip under
Documents/clips-sample/tools/deno-* (or CLIPS_DENO_ZIP).
"""
import ctypes
import functools
import glob
import http.server
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import winreg
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tests"))
import test_window as tw  # noqa: E402  (its hidden-desktop declarations)

u, k = tw.user32, tw.kernel32
u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u.EnumChildWindows.argtypes = [wintypes.HWND, tw.ENUM, wintypes.LPARAM]
u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
KEY = "ClipsInstallerTest"
failed = []


def check(name, ok, got=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "   got: %r" % (got,)))
    if not ok:
        failed.append(name)


class Hidden:
    """One hidden desktop; every program started here is also watched for on the user's desktop."""

    def __init__(self):
        self.name = "clips-setup-test-%d" % os.getpid()
        self.desk = u.CreateDesktopW(self.name, None, None, 0, 0x10000000, None)
        self.users = u.OpenDesktopW("Default", 0, False, 0x0001)
        assert self.desk and self.users
        self.pids, self.seen, self.polls = set(), set(), 0

    def start(self, exe, args, cwd=None):
        si, pi = tw.STARTUPINFOW(), tw.PROCESS_INFORMATION()
        si.cb, si.lpDesktop = ctypes.sizeof(si), "winsta0\\" + self.name
        cmd = ctypes.create_unicode_buffer('"%s" %s' % (exe, args))
        assert k.CreateProcessW(None, cmd, None, None, False, 0x08000000 | 0x400, None, cwd, ctypes.byref(si), ctypes.byref(pi)), \
            ctypes.get_last_error()
        self.pids.add(pi.dwProcessId)
        return pi

    def windows(self, desktop, pid=None):
        found = []

        def each(h, _):
            p = wintypes.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(p))
            if pid is None and p.value in self.pids or p.value == pid:
                buf = ctypes.create_unicode_buffer(200)
                u.GetWindowTextW(wintypes.HWND(h), buf, 200)
                found.append((h, buf.value))
            return True
        u.EnumDesktopWindows(desktop, tw.ENUM(each), 0)
        return found

    def wait(self, what, pid=None, timeout=60):
        """Wait for a window of ours with this text in its title; the user's desktop is checked on every look."""
        end = time.time() + timeout
        while time.time() < end:
            self.polls += 1
            self.seen.update(self.windows(self.users))
            for h, title in self.windows(self.desk, pid):
                if what in title:
                    return h
            time.sleep(0.02)
        return None

    def buttons(self, hwnd):
        out = {}

        def each(h, _):
            buf = ctypes.create_unicode_buffer(100)
            u.GetWindowTextW(wintypes.HWND(h), buf, 100)
            out[buf.value] = h
            return True
        u.EnumChildWindows(wintypes.HWND(hwnd), tw.ENUM(each), 0)
        return out

    def click(self, hwnd, label):
        end = time.time() + 10
        while label not in self.buttons(hwnd) and time.time() < end:      # the window can show before its buttons exist
            self.seen.update(self.windows(self.users))
            time.sleep(0.05)
        u.PostMessageW(wintypes.HWND(self.buttons(hwnd)[label]), 0x00F5, 0, 0)      # BM_CLICK, posted so the watching goes on

    def finished(self, pi, timeout=60):
        end = time.time() + timeout
        while k.WaitForSingleObject(pi.hProcess, 0) != 0 and time.time() < end:
            self.seen.update(self.windows(self.users))
            time.sleep(0.02)
        code = wintypes.DWORD(99)
        k.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
        return code.value if k.WaitForSingleObject(pi.hProcess, 0) == 0 else None

    def picture(self, hwnd, path):
        from PIL import Image
        time.sleep(0.5)      # let it paint first
        gdi = ctypes.windll.gdi32
        u.GetWindowDC.restype, gdi.CreateCompatibleDC.restype, gdi.CreateCompatibleBitmap.restype = wintypes.HDC, wintypes.HDC, wintypes.HBITMAP
        r = wintypes.RECT()
        u.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
        w, h = r.right - r.left, r.bottom - r.top
        dc = u.GetWindowDC(wintypes.HWND(hwnd))
        mem = gdi.CreateCompatibleDC(wintypes.HDC(dc))
        bmp = gdi.CreateCompatibleBitmap(wintypes.HDC(dc), w, h)
        gdi.SelectObject(wintypes.HDC(mem), wintypes.HBITMAP(bmp))
        u.PrintWindow(wintypes.HWND(hwnd), wintypes.HDC(mem), 2)
        head = (ctypes.c_uint32 * 11)(40, w, (-h) & 0xFFFFFFFF, 1 | (32 << 16), 0, 0, 0, 0, 0, 0, 0)
        px = ctypes.create_string_buffer(w * h * 4)
        gdi.GetDIBits(wintypes.HDC(mem), wintypes.HBITMAP(bmp), 0, h, px, head, 0)
        Image.frombuffer("RGBX", (w, h), px, "raw", "BGRX", 0, 1).convert("RGB").save(path)


def reg_has(key):
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\\" + key))
        return True
    except OSError:
        return False


class Quiet(http.server.SimpleHTTPRequestHandler):
    hits = []

    def log_message(self, *a):
        Quiet.hits.append(self.path)


def files(top):
    return sorted(os.path.relpath(os.path.join(b, f), top) for b, _, fs in os.walk(top) for f in fs)


def main():
    exe = sys.argv[1] if len(sys.argv) > 1 else None
    work = tempfile.mkdtemp(prefix="clipssetup_")
    shots = os.path.join(work, "shots")
    os.makedirs(shots)
    if not exe:
        exe = os.path.join(work, "ClipsSetup.exe")
        ytdlp = os.path.expanduser(r"~\Documents\yt-dlp\zipimport\yt-dlp")
        ytsrc = glob.glob(os.path.expanduser(r"~\Documents\clips-sample\source-offer\yt-dlp-*\yt-dlp.tar.gz"))[0]
        subprocess.run([sys.executable, os.path.join(HERE, "build.py"), "--ytdlp", ytdlp,
                        "--ytdlp-source", ytsrc, "--out", exe],
                       check=True, creationflags=0x08000000)
    inst, desk, menu = (os.path.join(work, n) for n in ("Programs", "Desktop", "StartMenu"))
    os.makedirs(desk)
    os.makedirs(menu)
    ffzip = os.environ.get("CLIPS_FFMPEG_ZIP") or glob.glob(os.path.expanduser(r"~\Documents\ffmpeg*\ffmpeg-9.0.2-essentials_build.zip"))[0]
    serve = os.path.join(work, "serve")
    os.makedirs(serve)
    shutil.copyfile(ffzip, os.path.join(serve, "ffmpeg.zip"))
    denozip = os.environ.get("CLIPS_DENO_ZIP") or glob.glob(os.path.expanduser(
        r"~\Documents\clips-sample\tools\deno-*\deno-x86_64-pc-windows-msvc.zip"))[0]
    shutil.copyfile(denozip, os.path.join(serve, "deno.zip"))
    with open(os.path.join(serve, "wrong.zip"), "wb") as f:
        f.write(b"not ffmpeg")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=serve))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/" % srv.server_address[1]
    base = '/D="%s" /desk="%s" /menu="%s" /key=%s' % (inst, desk, menu, KEY)
    base += " /denourl=" + url + "deno.zip"
    sw = base + " /ffurl=" + url + "ffmpeg.zip"
    before_desktop = sorted(os.listdir(os.path.expanduser("~/Desktop")))
    hd = Hidden()
    env_keep = dict(os.environ)
    try:
        # 0. no download, or the wrong file: it says so, offers Retry, and leaves nothing behind
        for label, bad in (("offline", "http://127.0.0.1:1/x.zip"), ("a wrong file", url + "wrong.zip"), ("a missing file", url + "none.zip")):
            r = subprocess.run('"%s" /S %s /ffurl=%s' % (exe, base, bad), creationflags=0x08000000, timeout=120)
            check("%s: silent setup fails and installs nothing" % label,
                  r.returncode != 0 and not os.path.exists(inst) and not os.listdir(menu) and not os.listdir(desk) and not reg_has(KEY), r.returncode)
        r = subprocess.run('"%s" /S %s /denourl=%swrong.zip' % (exe, sw, url), creationflags=0x08000000, timeout=300)
        check("a wrong Deno file: setup fails and installs nothing", r.returncode != 0 and not os.path.exists(inst) and not reg_has(KEY), r.returncode)
        pi = hd.start(exe, base + " /ffurl=http://127.0.0.1:1/x.zip")
        w = hd.wait("setup", pi.dwProcessId)
        if w:
            hd.click(w, "Install")
            box = None
            end = time.time() + 60
            while box is None and time.time() < end:
                hd.seen.update(hd.windows(hd.users))
                box = next((h for h, t in hd.windows(hd.desk, pi.dwProcessId) if h != w and "OK" in hd.buttons(h)), None)
                time.sleep(0.05)
            check("offline in the window: a message opens", box is not None)
            if box:
                hd.picture(box, os.path.join(shots, "offline-message.png"))
                hd.click(box, "OK")
            end = time.time() + 10
            while "Retry" not in hd.buttons(w) and time.time() < end:
                time.sleep(0.05)
            check("and the button becomes Retry", "Retry" in hd.buttons(w), list(hd.buttons(w)))
            hd.picture(w, os.path.join(shots, "retry.png"))
            hd.click(w, "Cancel")
        check("Cancel then closes it, with nothing installed", hd.finished(pi) == 0 and not os.path.exists(inst))

        # 1. the setup window: opens, shows its text, installs when Install is pressed
        pi = hd.start(exe, sw)
        w = hd.wait("setup", pi.dwProcessId)
        check("the setup window opens on the hidden desktop", w is not None)
        if w:
            hd.picture(w, os.path.join(shots, "setup.png"))
            check("it offers Install and Cancel", {"Install", "Cancel"} <= set(hd.buttons(w)), list(hd.buttons(w)))
            hd.click(w, "Install")
            end = time.time() + 180
            while "Open Clips" not in hd.buttons(w) and time.time() < end:
                hd.seen.update(hd.windows(hd.users))
                time.sleep(0.05)
            btns = hd.buttons(w)
            check("after installing it offers Open Clips", "Open Clips" in btns, list(btns))
            hd.picture(w, os.path.join(shots, "done.png"))
            hd.click(w, "Close")
        check("the setup program ends normally", hd.finished(pi) == 0)
        want = ["app/clips_core.py", "app/Clips.pyw", "ffmpeg/bin/ffmpeg.exe", "ffmpeg/bin/ffprobe.exe", "yt-dlp/yt-dlp",
                "runtime/pythonw.exe", "runtime/python312._pth", "LICENSES/FFmpeg-GPL-3.0.txt", "LICENSES/SOURCES.txt", "LICENSES/SOURCE-OFFER.txt",
                "LICENSES/Python-LICENSE.txt", "LICENSES/yt-dlp-Unlicense.txt", "LICENSES/Deno-MIT.txt", "deno/deno.exe", "ABOUT.txt", "app/version.txt", "app/base.txt", "app/clips_update.py", "uninstall.exe", "install.log"]
        have = [f.replace("\\", "/") for f in files(inst)]
        check("every part and licence is installed", [x for x in want if x not in have] == [], [x for x in want if x not in have])
        check("a Start menu entry and a desktop icon (first install)",
              os.path.isfile(os.path.join(menu, "Clips (no AI).lnk")) and os.path.isfile(os.path.join(desk, "Clips (no AI).lnk")))
        check("an uninstall entry is registered", reg_has(KEY))

        # 2. a second install is a reinstall: no desktop icon comes back
        os.remove(os.path.join(desk, "Clips (no AI).lnk"))
        check("reinstalling works silently", subprocess.run([exe, "/S"] + sw.split(), creationflags=0x08000000, timeout=300).returncode == 0)
        check("and puts no desktop icon back", not os.path.exists(os.path.join(desk, "Clips (no AI).lnk")))
        offline = '"%s" /S /D="%s" /desk="%s" /menu="%s" /key=%s /ffurl=http://127.0.0.1:1/x.zip /denourl=http://127.0.0.1:1/y.zip' % (
            exe, inst, desk, menu, KEY)
        ffmpeg, deno = os.path.join(inst, "ffmpeg", "bin", "ffmpeg.exe"), os.path.join(inst, "deno", "deno.exe")
        kept = [os.path.getmtime(ffmpeg), os.path.getmtime(deno)]
        r = subprocess.run(offline, creationflags=0x08000000, timeout=120)
        check("reinstalling keeps ffmpeg and Deno and downloads nothing",
              r.returncode == 0 and [os.path.getmtime(ffmpeg), os.path.getmtime(deno)] == kept and reg_has(KEY), r.returncode)
        with open(os.path.join(inst, "install.log"), encoding="utf-8-sig") as f:
            logged = f.read().lower()
        check("the kept files are still on the list uninstall removes", ffmpeg.lower() in logged and deno.lower() in logged)
        with open(ffmpeg, "ab") as f:
            f.write(b"changed")
        r = subprocess.run(offline, creationflags=0x08000000, timeout=120)
        check("a changed ffmpeg is fetched again, and offline that fails and keeps the install",
              r.returncode != 0 and os.path.isfile(ffmpeg) and os.path.isfile(os.path.join(inst, "app", "Clips.pyw")) and reg_has(KEY), r.returncode)
        r = subprocess.run([exe, "/S"] + sw.split(), creationflags=0x08000000, timeout=300)
        check("online it is put right", r.returncode == 0 and os.path.getmtime(ffmpeg) is not None, r.returncode)

        # 3. the installed app opens (with a PATH that has no ffmpeg and no other Python in it)
        os.environ["PATH"] = os.path.join(os.environ["WINDIR"], "System32")
        os.environ.pop("CLIPS_FFMPEG_DIR", None)
        os.environ["CLIPS_LOG"] = os.path.join(work, "window.log")
        pi = hd.start(os.path.join(inst, "runtime", "pythonw.exe"), '-B "%s"' % os.path.join(inst, "app", "Clips.pyw"),
                      os.path.join(inst, "app"))
        w = hd.wait("Clips (no AI)", pi.dwProcessId)
        check("the installed app opens its window", w is not None)
        if w:
            hd.picture(w, os.path.join(shots, "app.png"))
            time.sleep(0.5)
            u.PostMessageW(wintypes.HWND(w), 0x0010, 0, 0)
        check("and closes", hd.finished(pi, 15) is not None)

        # the About note is the installed ABOUT.txt, shown in the app's own pop-up
        note = os.path.join(work, "about.txt")
        probe = ("import tkinter as tk, clips_window as cw\n"
                 "root = tk.Tk()\nw = cw.ClipsWindow(root)\n"
                 "cw.tell = lambda parent, title, text: open(%r, 'w', encoding='utf-8').write(title + '|' + text)\n"
                 "w.about()\nroot.destroy()\n" % note)
        pi = hd.start(os.path.join(inst, "runtime", "pythonw.exe"), '-B -c "%s"' % probe.replace('"', '\\"'), os.path.join(inst, "app"))
        hd.finished(pi, 30)
        text = open(note, encoding="utf-8").read() if os.path.isfile(note) else ""
        check("About shows the licences note", text.startswith("About Clips|") and "GPL v3" in text and "SOURCE-OFFER.txt" in text, text[:120])

        r = subprocess.run([os.path.join(inst, "runtime", "python.exe"), "-B", os.path.join(inst, "yt-dlp", "yt-dlp"), "--version"],
                           capture_output=True, text=True, cwd=work, creationflags=0x08000000, timeout=120)
        check("the installed yt-dlp runs on the installed Python", r.returncode == 0 and r.stdout.strip()[:2] == "20", (r.stdout, r.stderr[-200:]))
        # and the app finds it, beside itself, with no PATH or environment help
        probe = ("import sys; sys.path.insert(0, %r); import clips_youtube as y; print(y.find_ytdlp())" % os.path.join(inst, "app"))
        r = subprocess.run([os.path.join(inst, "runtime", "python.exe"), "-B", "-c", probe], capture_output=True, text=True,
                           cwd=work, creationflags=0x08000000, timeout=60)
        check("the app finds it beside itself", r.stdout.strip().lower() == os.path.join(inst, "yt-dlp", "yt-dlp").lower(), (r.stdout, r.stderr[-200:]))
        # the app finds Deno beside itself, and the installed yt-dlp accepts it (-v lists the runtimes; no address, so no network)
        probe = ("import sys, subprocess; sys.path.insert(0, %r); import clips_youtube as y; "
                 "r = subprocess.run(y._base() + ['-v'], capture_output=True, text=True, env=y._env(), creationflags=0x08000000); "
                 "print(r.stdout + r.stderr)" % os.path.join(inst, "app"))
        r = subprocess.run([os.path.join(inst, "runtime", "python.exe"), "-B", "-c", probe], capture_output=True, text=True,
                           cwd=work, creationflags=0x08000000, timeout=120)
        check("yt-dlp sees the installed Deno", "JS runtimes: deno-2.9.9" in r.stdout, r.stdout[-600:] + r.stderr[-200:])
        os.makedirs(os.path.join(inst, "deno", "cache"), exist_ok=True)      # what a fetch leaves; uninstall must take it
        open(os.path.join(inst, "deno", "cache", "x"), "w").close()

        # 4. a real cut with the installed runtime and ffmpeg, every way to open a network connection refused
        video = os.path.join(work, "in.mp4")
        subprocess.run([os.path.join(inst, "ffmpeg", "bin", "ffmpeg.exe"), "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc2=s=320x180:r=15:d=100", "-f", "lavfi", "-i", "sine=f=440:d=100", "-shortest", video],
                       check=True, creationflags=0x08000000)
        out = os.path.join(work, "clips")
        block = ("import socket, sys\n"
                 "def no(*a, **k): raise OSError('network blocked by the test')\n"
                 "socket.socket.connect = socket.create_connection = socket.getaddrinfo = no\n"
                 "import clips_cli\n"
                 "sys.exit(clips_cli.main([%r, '--count', '2', '--out', %r]))\n" % (video, out))
        r = subprocess.run([os.path.join(inst, "runtime", "python.exe"), "-B", "-c", block], capture_output=True, text=True,
                           cwd=work, creationflags=0x08000000, timeout=300)
        made = sorted(glob.glob(os.path.join(out, "clip-*.mp4")))
        check("a cut works with the network blocked", r.returncode == 0 and len(made) == 2, (r.returncode, r.stderr[-300:], made))
        os.environ.clear()
        os.environ.update(env_keep)

        # 5. remove it through the uninstall pop-up
        pi = hd.start(os.path.join(inst, "uninstall.exe"), "/uninstall /key=%s" % KEY)
        w = hd.wait("Remove", pi.dwProcessId)
        check("the uninstall question opens", w is not None)
        if w:
            hd.picture(w, os.path.join(shots, "remove.png"))
            hd.click(w, "Remove")
        done = hd.wait("Removed", pi.dwProcessId, 60)
        check("it says it is removed", done is not None)
        if done:
            hd.click(done, "OK")
        check("the uninstaller ends normally", hd.finished(pi) == 0)
        end = time.time() + 30
        while os.path.exists(inst) and time.time() < end:
            time.sleep(0.3)
        check("the install folder is gone", not os.path.exists(inst), os.path.exists(inst) and files(inst))
        check("the shortcuts are gone", not os.listdir(menu) and not os.listdir(desk), (os.listdir(menu), os.listdir(desk)))
        check("the uninstall entry is gone", not reg_has(KEY))
        check("the clips it made are still there", len(glob.glob(os.path.join(out, "clip-*.mp4"))) == 2)
        check("nothing was added to your real desktop", sorted(os.listdir(os.path.expanduser("~/Desktop"))) == before_desktop)
        os.environ.update(env_keep)
        check("no window of any program started here showed on your desktop (%d looks)" % hd.polls, not hd.seen, hd.seen)
    finally:
        os.environ.clear()
        os.environ.update(env_keep)
        if os.path.isdir(inst) and os.path.isfile(os.path.join(inst, "uninstall.exe")):      # a failed run leaves nothing behind
            subprocess.run([os.path.join(inst, "uninstall.exe"), "/S", "/uninstall", "/key=" + KEY], capture_output=True,
                           creationflags=0x08000000)
        for pid in hd.pids:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, creationflags=0x08000000)
        print("pictures: " + shots)
    print("%d failed" % len(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
