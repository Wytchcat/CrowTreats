"""The window, driven on a hidden Windows desktop of its own: nothing ever shows on the user's screen.

Run: python tests/test_window.py [screenshot_folder]
The parent makes a desktop (CreateDesktop), starts this file on it with no console, and watches the user's own desktop
for any window of that process. The child refuses to open anything unless it really is on that desktop.
Measuring and cutting are stand-ins here (no ffmpeg needed), but cancelling goes through the real process-killing code.
"""
import ctypes
import datetime
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
ENV = "CLIPS_TEST_DESKTOP"
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


user32.CreateDesktopW.restype = user32.OpenDesktopW.restype = user32.GetThreadDesktop.restype = wintypes.HANDLE
user32.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
user32.OpenDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
user32.EnumDesktopWindows.argtypes = [wintypes.HANDLE, ENUM, wintypes.LPARAM]
user32.CloseDesktop.argtypes = [wintypes.HANDLE]
user32.GetThreadDesktop.argtypes = [wintypes.DWORD]
user32.GetUserObjectInformationW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
kernel32.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
                                    wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def parent():
    name = "clips-test-%d" % os.getpid()
    desk = user32.CreateDesktopW(name, None, None, 0, 0x10000000, None)
    users = user32.OpenDesktopW("Default", 0, False, 0x0001)
    assert desk and users, "no hidden desktop, or the user's desktop can't be watched"
    os.environ[ENV] = name
    log = os.path.join(tempfile.mkdtemp(prefix="clips_wintest_"), "child.log")
    os.environ["CLIPS_TEST_LOG"] = log
    os.environ["CLIPS_LOG"] = os.path.join(os.path.dirname(log), "window.log")
    # anything ffplay opens during the test stays headless and silent
    os.environ["SDL_VIDEODRIVER"] = os.environ["SDL_AUDIODRIVER"] = "dummy"
    si, pi = STARTUPINFOW(), PROCESS_INFORMATION()
    si.cb, si.lpDesktop = ctypes.sizeof(si), "winsta0\\" + name
    # the real interpreter, not a venv launcher, so the process watched is the one with the windows
    cmd = ctypes.create_unicode_buffer('"%s" "%s" %s' % (os.path.join(os.path.dirname(sys._base_executable), "pythonw.exe"),
                                                        os.path.abspath(__file__),
                                                        " ".join('"%s"' % a for a in sys.argv[1:])))
    assert kernel32.CreateProcessW(None, cmd, None, None, False, 0x08000000 | 0x400, None, HERE,
                                   ctypes.byref(si), ctypes.byref(pi)), ctypes.get_last_error()
    seen, total, polls = set(), [0], 0

    def each(hwnd, _):
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        total[0] += 1
        if p.value == pi.dwProcessId:
            seen.add(hwnd)
        return True
    cb = ENUM(each)
    end = time.time() + 120
    while kernel32.WaitForSingleObject(pi.hProcess, 20) != 0 and time.time() < end:
        user32.EnumDesktopWindows(users, cb, 0)
        polls += 1
    code = wintypes.DWORD(4)
    if kernel32.WaitForSingleObject(pi.hProcess, 0) != 0:
        kernel32.TerminateProcess(pi.hProcess, 4)
    kernel32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    with open(log, encoding="utf-8") as f:
        print(f.read(), end="")
    print("watched the user's desktop %d times (%d window sightings in all); windows of the test seen there: %d"
          % (polls, total[0], len(seen)))
    return 1 if seen or code.value or not total[0] else 0


def child():
    buf, need = ctypes.create_unicode_buffer(256), wintypes.DWORD()
    user32.GetUserObjectInformationW(user32.GetThreadDesktop(kernel32.GetCurrentThreadId()), 2, buf, 512, ctypes.byref(need))
    if buf.value != os.environ.get(ENV):
        return 3        # not on the hidden desktop: open nothing
    sys.stdout = sys.stderr = open(os.environ["CLIPS_TEST_LOG"], "w", encoding="utf-8", buffering=1)
    sys.path.insert(0, os.path.join(HERE, ".."))
    sys.path.insert(0, HERE)
    import tkinter as tk
    import clips_core as core
    import clips_ffmpeg as fx
    import clips_window as cw
    from test_clips import synth

    failed, shots = [], sys.argv[1] if len(sys.argv) > 1 else None
    real_measure, real_cut, real_popen = fx.measure, fx.cut_clips, subprocess.Popen
    opened = []
    os.startfile = opened.append        # no Explorer window from a test

    def check(name, ok, got=""):
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else "   got: %r" % (got,)))
        if not ok:
            failed.append(name)

    def pump(until=lambda: False, seconds=0.3):
        end = time.time() + seconds
        while time.time() < end and not until():
            root.update()
            time.sleep(0.01)
        root.update()

    boxes = []      # every pop-up is recorded and answered No, unless a check says otherwise
    real_wait = cw.ThemedBox.wait

    def auto_wait(box):
        boxes.append(box.title())
        root.after(1, box.close)
        return real_wait(box)
    cw.ThemedBox.wait = auto_wait

    d = tempfile.mkdtemp(prefix="clips_win_")
    video = os.path.join(d, "my stream é.mp4")
    with open(video, "wb") as f:
        f.write(b"stand-in")
    m = synth(600, loud_at=[(120, 160)])
    m["subtitle_tracks"] = 0
    fx.measure = lambda path, cancel=None, progress=None: dict(m)
    cuts = []

    def fake_cut(src, out, picks, **kw):
        os.makedirs(out, exist_ok=True)
        cuts.append((out, picks, kw))
        return ["x"] * len(picks), []
    fx.cut_clips = fake_cut

    root = tk.Tk()
    errors = []
    w = cw.ClipsWindow(root)

    def youtube():          # as a person does it: click the tab, which builds it the first time
        w.book.select(w.ytab)
        pump()
    root.report_callback_exception = lambda *a: errors.append(a[1])
    pump()
    idle = lambda: w.worker is not None and not w.worker.is_alive() and w.q.empty() and not w.busy
    check("From YouTube is the first tab and the one that opens",
          w.book.tabs()[0] == str(w.ytab) and w.book.select() == str(w.ytab) and w.yw is not None and w.yw.winfo_ismapped(),
          (w.book.tabs(), w.book.select()))
    def tab_sizes():          # (width, height) of each tab's clickable area
        at = [(x, y, w.book.index("@%d,%d" % (x, y))) for y in range(0, 60, 3) for x in range(0, 700, 4)
              if w.book.identify(x, y)]
        return [(len({x for x, y, i in at if i == n}), len({y for x, y, i in at if i == n})) for n in (0, 1)]
    first = tab_sizes()
    w.book.select(w.maintab)
    pump(seconds=0.3)
    other = tab_sizes()
    check("both tabs are one size whichever is showing", max(x for x, _ in first + other) - min(x for x, _ in first + other) <= 1
          and len({y for _, y in first + other}) == 1 and first[0][0] > 25,
          (first, other))
    shown = lambda: [bool(x.winfo_ismapped()) for x in [w.shared, w.foot_extra] + w.extras]
    check("the window starts with More options closed", not any(shown()) and w.more_btn.cget("text") == "More options", shown())
    w.more_btn.invoke()
    pump(seconds=0.3)
    check("More options shows everything", all(shown()) and w.more_btn.cget("text") == "Fewer options", shown())
    w.more_btn.invoke()
    pump(seconds=0.3)
    check("Fewer options leaves only what is needed", not any(shown()) and "score" not in w.tree.cget("displaycolumns"), shown())
    w.more_btn.invoke()
    pump(seconds=0.3)
    check("and More options brings it all back", all(shown()), shown())
    area = cw.work_area(root)
    bottom = root.winfo_rooty() + root.winfo_height()
    check("opens inside the screen above the taskbar", area[1] <= root.winfo_rooty() and bottom <= area[3], (bottom, area))
    check("right-click menu on text boxes", all(root.bind_class(k, "<Button-3>") for k in ("TEntry", "TSpinbox")))
    check("Cut and Cancel start disabled", w.cut_btn.instate(["disabled"]) and w.cancel_btn.instate(["disabled"]))
    w.suggest()
    check("no video: a themed box, no job", boxes[-1:] == ["Clips"] and w.worker is None, boxes)
    w.set_path("video", video)
    check("output folder filled in beside the video", w.paths["out"].get() == os.path.join(d, "clips", "my stream é"))
    w.min_len.set("abc")
    w.suggest()
    check("a length that isn't a number is refused", len(boxes) == 2 and w.worker is None, boxes)
    w.min_len.set("20")
    w.suggest()
    pump(idle, 10)
    sug = w.data[4] if w.data else []
    check("suggestions listed", 5 <= len(sug) == len(w.tree.get_children()) <= 20, len(sug))
    check("five are ticked", len(w.ticked) == 5, w.ticked)
    by = {c["rank"]: c for c in sug}
    apart = all(a == b or by[a]["end"] <= by[b]["start"] or by[b]["end"] <= by[a]["start"] for a in w.ticked for b in w.ticked)
    check("up to five ticked, none overlapping", 0 < len(w.ticked) <= 5 and apart, w.ticked)
    first = min(w.ticked)
    clash = next(r for r in by[first]["overlaps"])
    before = set(w.ticked)
    w.toggle(str(clash))
    check("an overlapping one cannot be ticked", w.ticked == before and "overlaps" in w.status.get(), w.status.get())
    w.toggle(str(first))
    check("untick works", first not in w.ticked)
    w.toggle(str(first))
    check("tick again works", first in w.ticked)
    x, y, bw, bh = w.tree.bbox(str(first), "tick")
    w.tree.event_generate("<Button-1>", x=x + bw // 2, y=y + bh // 2)
    pump()
    check("clicking the tick box unticks", first not in w.ticked, w.ticked)
    w.toggle(str(first))

    w.preset.set("high energy")
    w.use_preset()
    check("preset fills the weights", w.weights["peaks"].get() == "3", w.weights["peaks"].get())
    for name, body, want in (("good.json", '{"peaks": 0, "nonsense": 4}', "0"), ("bad.json", "[1,2]", "0")):
        p = os.path.join(d, name)
        with open(p, "w") as f:
            f.write(body)
        w.apply_weights_file(p)
        check("weights file " + name, w.weights["peaks"].get() == want, w.weights["peaks"].get())
    check("a bad weights file says so", boxes[-1] == "Weights", boxes)

    w.cut()
    pump(idle, 10)
    check("cut gets exactly the ticked clips, best first",
          cuts and [c["rank"] for c in cuts[-1][1]] == sorted(w.ticked), cuts and [c["rank"] for c in cuts[-1][1]])
    out = w.paths["out"].get()
    check("report written, status says where", os.path.isfile(os.path.join(out, "report.md")) and out in w.status.get())
    check("the folder is opened after cutting", opened == [out] and w.folder_btn.instate(["!disabled"]), opened)
    with open(os.path.join(out, "clip-1.mp4"), "w") as f:
        f.write("mine")
    w.overwrite.set(True)
    n, b = len(cuts), len(boxes)
    w.cut()
    pump(seconds=0.5)
    check("replacing asks first, and No cuts nothing", len(cuts) == n and boxes[b:] == ["Replace clips?"], boxes[b:])
    w.overwrite.set(False)

    # Cancel: a real child process that would run a minute, through the real _run.
    fx.measure = lambda path, cancel=None, progress=None: fx._run(
        [sys._base_executable, "-c", "import time; time.sleep(60)"], cancel) and dict(m)
    w.measured.clear()
    w.suggest()
    pump(seconds=1.0)
    check("Cancel enabled while working, others not",
          w.cancel_btn.instate(["!disabled"]) and w.suggest_btn.instate(["disabled"]) and w.cut_btn.instate(["disabled"]))
    check("while working it says so, in the button and over the list", w.suggest_btn.cget("text") == "Working..." and
          w.working.winfo_ismapped() and "Cancel stops it" in w.working.cget("text"), w.working.cget("text"))
    b, t0 = len(boxes), time.time()
    w.cancel_btn.invoke()
    pump(idle, 8)
    took = time.time() - t0
    check("Cancel stops within 5 s (%.1f s)" % took, idle() and took < 5 and w.status.get() == "Cancelled.", w.status.get())
    check("afterwards the button is back and the notice gone",
          w.suggest_btn.cget("text") == "Suggest clips" and not w.working.winfo_ismapped())
    check("a cancel is not an error box", len(boxes) == b, boxes[b:])
    w.suggest()
    pump(seconds=0.5)
    w.on_close()
    check("closing while working asks; No keeps the window", boxes[-1] == "Stop and close?" and root.winfo_exists())
    w.do_cancel()
    pump(idle, 8)

    real_end_to_end(w, root, pump, idle, check, fx, (real_measure, real_cut, real_popen), opened, d, boxes)

    # Check for updates, with stand-ins: nothing goes to the network
    import clips_update as up
    real = (up.installed, up.newest, up.download, up.run_setup, cw.ask, cw.tell, w.leave, up.newest_files, up.base, up.apply, up.restart)
    said, ran, left, answer = [], [], [], [False]
    up.installed = lambda *a: "2026.01.01.0000"
    cw.ask = lambda parent, title, text, **k: (said.append(text), answer[0])[1]
    cw.tell = lambda parent, title, text: said.append(text)
    up.download = lambda sha, report=None, cancel=None, name="": (report(1, 2, "Downloading"), "C:\\x\\" + name)[1]
    up.base = lambda *a: "0" * 16
    up.newest_files = lambda: ("2026.02.01.0000", "b" * 64, "1" * 16)      # Python or ffmpeg changed: setup is needed
    applied = []
    up.apply = lambda path: applied.append(path)
    up.restart = lambda: applied.append("restart")
    up.run_setup = lambda path: ran.append(path)
    w.leave = lambda: left.append(1)

    def update():
        del said[:]
        w.check_updates()
        pump(lambda: not w.busy, 10)
        pump(seconds=0.3)
    up.newest = lambda: ("2026.01.01.0000", "a" * 64)
    update()
    check("Check for updates says when there is nothing newer", "up to date" in said[0] and not ran, said)
    up.newest = lambda: ("2026.02.01.0000", "a" * 64)
    update()
    check("a newer version is offered, and No changes nothing", "2026.02.01.0000" in said[0] and not ran and not left, (said, ran))
    answer[0] = True
    update()
    check("Yes downloads it, opens setup and closes the app", ran == ["C:\\x\\ClipsSetup.exe"] and left == [1], (ran, left))
    del ran[:], left[:]
    up.newest_files = lambda: ("2026.02.01.0000", "b" * 64, "0" * 16)
    update()
    check("when only the app changed, its files are put in place and it restarts, with no setup window",
          applied == ["C:\\x\\ClipsUpdate.zip", "restart"] and not ran and left == [1] and "starts again" in said[0], (applied, ran, said))
    up.installed, up.newest, up.download, up.run_setup, cw.ask, cw.tell, w.leave, up.newest_files, up.base, up.apply, up.restart = real

    # the From YouTube tab, with a stand-in for yt-dlp: nothing goes to the network
    import test_clips
    fake = os.path.join(d, "fake_ytdlp.py")
    with open(fake, "w", encoding="utf-8") as f:
        f.write(test_clips.FAKE)
    os.environ["CLIPS_YTDLP"] = fake
    fx_find = fx.find_ffmpeg
    fx.find_ffmpeg = lambda name: os.path.join(d, name)
    youtube()
    yw = w.yw
    pump(seconds=0.3)
    check("fetching only the clips is on to start with", yw.only.get() and yw.only_n.get() == "5")
    import clips_youtube_window as ww
    asked, real_only, real_start = [], ww.yt.clips_only, os.startfile
    def fake_only(url, folder, quality, n=5, **kw):
        asked.append((url, n, kw["reframe"]))
        out = os.path.join(folder, "a video [abcdefghijk]")
        os.makedirs(out, exist_ok=True)
        rows = ["| clip-%d | %d.0 | %d.0 | 3.00 | why %d |" % (i, i * 100, i * 100 + 30, i) for i in range(1, n + 1)]
        with open(os.path.join(out, "report.md"), "w", encoding="utf-8") as f:
            f.write("# Clips report: a video\n\n| Clip | Start | End | Score | Why |\n|---|---|---|---|---|\n" + "\n".join(rows) + "\n")
        for i in range(1, n + 1):
            open(os.path.join(out, "clip-%d.mp4" % i), "wb").close()
        return ["x"] * n, out, 12.0
    ww.yt.clips_only = fake_only
    yw.link.set("https://youtu.be/abcdefghijk")
    yw.folder.set(os.path.join(d, "only"))
    yw.go()
    pump(lambda: not yw.busy, 10)
    pump(seconds=0.3)
    check("then one link gives clips straight away, with the main window's shape",
          asked == [("https://www.youtube.com/watch?v=abcdefghijk", 5, w.reframe.get())] and "Made 5 clips" in yw.status.get(),
          (asked, yw.status.get()))
    check("the main window comes forward and says how it went",
          w.book.select() == str(w.maintab) and not w.busy and "Made 5 clips" in w.status.get(),
          (w.book.select(), w.busy, w.status.get()))
    check("the clips made come back as a list in the main window to watch",
          len(w.tree.get_children()) == 5 and len(w.saved) == 5 and w.review_only and w.cut_btn.instate(["disabled"])
          and all(os.path.isfile(f) for f in w.saved.values()), (len(w.tree.get_children()), len(w.saved), w.review_only))
    check("their place in the video and why are shown", w.tree.set("2", "why") == "a video: why 2" and w.tree.set("2", "start") == cw.clock(200.0),
          (w.tree.set("2", "why"), w.tree.set("2", "start")))
    # clips can be watched and approved while the other videos are still being worked on
    gate = threading.Event()
    def two(url, folder, quality, n=5, **kw):
        if url.endswith("second"):
            gate.wait(20)
        out = os.path.join(folder, url.rsplit("/", 1)[1])
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "report.md"), "w", encoding="utf-8") as f:
            f.write("# Clips report: %s\n\n| clip-1 | 10.0 | 40.0 | 3.00 | why |\n" % url.rsplit("/", 1)[1])
        open(os.path.join(out, "clip-1.mp4"), "wb").close()
        return ["x"], out, 1.0
    ww.yt.clips_only = two
    youtube()
    had = len(w.tree.get_children())
    yw.start(yw.only_job, ["https://x/first", "https://x/second"], os.path.join(d, "two"), "1080p", "", {})
    pump(lambda: len(w.tree.get_children()) > had, 10)
    pump(seconds=0.5)
    first = os.path.join(d, "two", "first")
    check("the first video's clip is listed while the second is still being worked on",
          yw.busy and len(w.tree.get_children()) == had + 1 and w.tree.heading("tick", "text") == "Approve"
          and "ready to watch" in yw.working.cget("text"), (yw.busy, len(w.tree.get_children()), had, yw.working.cget("text")))
    row = w.tree.get_children()[-1]
    w.toggle(row)
    check("it can be approved there and then, and that is written beside it",
          cw.read_approved(first) == {"clip-1.mp4"} and "approved" in w.status.get(), (cw.read_approved(first), w.status.get()))
    real_retrim, asked_trim = fx.retrim, []
    cw.fx.write_trim(first, "clip-1.mp4", {"src": "spare/spare-1.mp4", "zero": 0.0, "last": 55.0, "start": 10.0, "end": 40.0})
    fx.retrim = lambda dst, trim, start, end, cancel=None: (asked_trim.append((start, end)), (start, end))[1]
    real_wait, pressed = cw.TrimBox.wait, []
    def press(box):
        pressed.append((str(box.focus_get()) == str(box.cancel_btn), box.winfo_ismapped()))
        for _ in range(9):
            box.steps["start", -5].invoke()
        for _ in range(9):
            box.steps["end", 5].invoke()
        box.save_btn.invoke()
        return box.answer
    cw.TrimBox.wait = press
    w.tree.selection_set(row)
    pump(seconds=0.3)
    w.adjust_btn.invoke()
    pump(lambda: not w.busy and asked_trim, 10)
    pump(seconds=0.3)
    check("Adjust lengthens a clip as far as its spare footage and no further, while the batch goes on",
          asked_trim == [(0.0, 55.0)] and w.tree.set(row, "end") == cw.clock(55.0) and int(row) in w.ticked and yw.busy,
          (asked_trim, w.tree.set(row, "end"), yw.busy))
    check("and the new times are remembered", cw.read_clip_report(first)[1][0][:2] == (0.0, 55.0), cw.read_clip_report(first))
    cw.TrimBox.wait, fx.retrim = real_wait, real_retrim
    import clips_upload as cu
    real_up = (cu.kept, cu.send_all, cw.UploadBox.wait, cw.tell)
    went, boxes_seen, said, defaults = [], [], [], []
    cu.kept = lambda *a: {"client_id": "i", "client_secret": "s", "refresh_token": "R"}

    hold = threading.Event()                    # the upload stays running until the test lets it go

    def fake_send(clips, times, kids, cancel=None, progress=None, **kw):
        went.append((clips, times, kids))
        hold.wait(30)
        for (path, _), when in zip(clips, times):
            cu.note_uploaded(os.path.dirname(path), os.path.basename(path), "v", when)
        return len(clips)
    cu.send_all = fake_send

    def fill(box):
        box.update()
        boxes_seen.append((box.send_btn.instate(["disabled"]), str(box.focus_lastfor()) == str(box.cancel_btn)))
        defaults.append(str(box.focus_lastfor()))
        box.every.set("6")
        box.kids.set("No")
        box.send_btn.invoke()
        return box.answer
    cw.UploadBox.wait = fill
    w.show_main_tab()
    cw.tell = lambda parent, title, text: said.append(text)
    pump(seconds=0.3)
    check("with clips listed, Upload stands where Cut was",
          w.upload_btn.winfo_ismapped() and not w.cut_btn.winfo_ismapped() and w.upload_btn.instate(["!disabled"]),
          (w.upload_btn.winfo_ismapped(), w.cut_btn.winfo_ismapped(), w.upload_btn.state(), w.review_only, w.ticked))
    w.upload_btn.invoke()
    pump(lambda: went, 10)
    gate.set()                                  # the second video's clip is made while the first uploads
    pump(lambda: len(w.tree.get_children()) == had + 2, 10)
    pump(seconds=0.3)
    check("new clips are listed while an upload is running, which can be cancelled",
          len(w.tree.get_children()) == had + 2 and w.sending is not None and w.cancel_btn.instate(["!disabled"])
          and w.upload_btn.instate(["disabled"]), (len(w.tree.get_children()), w.sending))
    hold.set()
    pump(lambda: w.sending is None, 10)
    pump(seconds=0.3)
    check("Upload asks about children first, and Cancel is what Enter presses", boxes_seen == [(True, True)], (boxes_seen, defaults))
    check("only approved clips go, each with its time, and the list says when it posts",
          len(went) == 1 and len(went[0][0]) == 1 and went[0][2] is False and w.tree.set(row, "saved").startswith("posts "),
          (went, w.tree.set(row, "saved"), said))
    w.upload_btn.invoke()
    check("nothing is uploaded twice", len(went) == 1 and said and "already" in said[-1], (went, said))
    cu.kept, cu.send_all, cw.UploadBox.wait, cw.tell = real_up
    gate.set()
    pump(lambda: not yw.busy, 10)
    pump(seconds=0.3)
    check("the second is added under it and the approval stays",
          len(w.tree.get_children()) == had + 2 and int(row) in w.ticked and len(w.ticked) == 1, (len(w.tree.get_children()), w.ticked))
    w.review_only, w.data, w.listed, listed = False, None, list(w.listed), list(w.listed)
    w.add_clips(listed[-1])
    check("listed again after other work, the approval is still there",
          len(w.tree.get_children()) == had + 2 and len(w.ticked) == 1, (len(w.tree.get_children()), had, w.ticked))
    youtube()
    # a job that ignores Cancel is cut off, then the window stops waiting for it
    cw.FORCE_AFTER, cw.ABANDON_AFTER = 0.5, 0.5
    stuck = threading.Event()
    real_only2 = ww.yt.clips_only
    ww.yt.clips_only = lambda *a, **k: (stuck.wait(60), (["x"], d, 1.0))[1]       # never looks at cancel
    killed = []
    real_stop = cw.stop_programs
    cw.stop_programs = lambda: killed.append(1)
    yw.link.set("https://youtu.be/abcdefghijk")
    yw.go()
    pump(lambda: yw.busy, 5)
    yw.cancel_now()
    pump(lambda: not yw.busy, 6)
    check("Cancel cuts off a job that ignores it, and the tab is free again",
          killed and not yw.busy and "did not answer" in yw.status.get(), (killed, yw.busy, yw.status.get()))
    stuck.set()
    pump(seconds=0.5)
    cw.stop_programs = real_stop
    ww.yt.clips_only = real_only2
    cw.FORCE_AFTER, cw.ABANDON_AFTER = 8.0, 4.0
    youtube()
    check("the From YouTube tab comes back as it was left", w.book.select() == str(w.ytab) and w.yw is yw, w.book.select())
    ww.yt.clips_only = real_only
    yw.only.set(False)
    yw.link.set("https://evil.example/watch?v=abcdefghijk")
    yw.folder.set(os.path.join(d, "yt"))
    b = len(boxes)
    yw.go()
    check("a link that is not YouTube is refused with a pop-up", boxes[b:] == ["YouTube"] and not yw.busy, boxes[b:])
    yw.link.set("https://youtu.be/abcdefghijk")
    yw.go()
    pump(lambda: not yw.busy, 10)
    pump(seconds=0.3)
    check("a fetched video and its subtitles fill in the main window",
          w.paths["video"].get().endswith("a video [abcdefghijk].mp4") and w.paths["subs"].get().endswith(".en.srt"),
          (w.paths["video"].get(), w.paths["subs"].get()))
    check("its clips would be saved beside it", os.path.join("clips", "a video [abcdefghijk]") in w.paths["out"].get(), w.paths["out"].get())
    youtube()
    yw.link.set("https://www.youtube.com/playlist?list=PLx")
    yw.go()
    pump(lambda: not yw.busy, 10)
    pump(seconds=0.3)
    check("a playlist is listed with its videos unticked", len(yw.tree.get_children()) == 2 and not yw.ticked, yw.status.get())
    yw.on_click(type("E", (), {"x": 20, "y": yw.tree.bbox("0", "#1")[1] + 5})())
    check("ticking a video counts it", yw.ticked == {0}, yw.ticked)
    yw.toggle_all()
    check("the Get heading ticks them all", yw.ticked == {0, 1} and yw.tree.heading("tick", "text").startswith("\u2611"), yw.ticked)
    yw.toggle_all()
    check("and again unticks them all", yw.ticked == set() and yw.tree.heading("tick", "text").startswith("\u2610"), yw.ticked)
    yw.on_click(type("E", (), {"x": 20, "y": yw.tree.bbox("0", "#1")[1] + 5})())
    # a batch: tick by number, get them, then each one is cut on its own
    import clips_youtube_window as ww
    cut, real_auto, real_ask = [], ww.fx.auto_clips, ww.ask
    ww.fx.auto_clips = lambda video, subs, out, **kw: cut.append((video, out, kw["n"], kw["reframe"])) or (["a", "b"], [])
    ww.ask = lambda *a, **k: True
    pump(seconds=0.2)
    check("a list shows the number, date and cut choices", yw.batch.winfo_ismapped() and not yw.auto.get())
    yw.first.set("1")
    yw.last.set("2")
    yw.pick()
    pump(lambda: not yw.busy, 10)
    pump(seconds=0.3)
    check("videos 1 to 2 are ticked by number", yw.ticked == {0, 1}, (yw.ticked, yw.status.get()))
    yw.auto.set(True)
    yw.auto_n.set("3")
    yw.go()
    pump(lambda: not yw.busy, 15)
    pump(seconds=0.3)
    check("each fetched video is cut, with the main window's shape, into its own folder",
          len(cut) == 2 and all(c[2] == 3 and c[3] == w.reframe.get() and os.sep + "clips" + os.sep in c[1] for c in cut)
          and "Cut 4 clips" in yw.status.get(), (cut, yw.status.get()))
    ww.fx.auto_clips, ww.ask = real_auto, real_ask
    yw.reset()

    # signing in is off until a browser is chosen; a live stream is recorded until Stop
    for args, name in ((["-f", "lavfi", "-i", "testsrc2=s=320x180:r=15:d=6", "-c:v", "libx264"], "v.mp4"),
                       (["-f", "lavfi", "-i", "sine=d=6", "-c:a", "aac"], "a.m4a")):
        subprocess.run([fx_find("ffmpeg"), "-nostdin", "-v", "error", "-y"] + args + ["-movflags", "frag_keyframe+empty_moov", os.path.join(d, name)],
                       check=True, creationflags=0x08000000)
    fx.find_ffmpeg = fx_find
    os.environ["FAKE_LIVE"], os.environ["FAKE_SECONDS"] = "is_live", "40"
    youtube()
    yw = w.yw
    pump(seconds=0.3)
    yw.reset()
    yw.only.set(False)
    check("sign-in starts off, with no sign-in note", yw.sign.get() == "Not signed in" and not yw.browser() and not yw.sign_note.winfo_ismapped())
    import clips_signin
    asked, real_sign_in = [], clips_signin.sign_in
    def signs_in(browser, cancel=None, done=None, signed=None, **kw):
        asked.append(browser)
        signed()                                # signed in; now it waits for the channel to be picked
        return "# Netscape HTTP Cookie File\n" if done.wait(20) else ""
    clips_signin.sign_in = signs_in
    yw.sign.set("Opera")
    yw.signed()
    pump(seconds=0.3)
    check("choosing a browser shows what signed in means", yw.browser() == "opera" and yw.sign_note.winfo_ismapped() and "password" in yw.sign_note.cget("text"))
    yw.link.set("https://youtu.be/abcdefghijk")
    yw.folder.set(os.path.join(d, "live"))
    yw.go()
    pump(lambda: yw.use_btn.winfo_ismapped(), 10)
    pump(seconds=0.5)
    import clips_upload as cu0
    real_c = (cu0.kept, cu0.connect, cu0.keep, w.ask_client)
    got0 = {}
    cu0.kept = lambda *a: dict(got0) or None
    cu0.connect = lambda client, cancel=None, **kw: dict(client, refresh_token="R")
    cu0.keep = lambda data, *a: got0.update(data)
    import clips_upload as cu1
    real_built, cu1.builtin = cu1.builtin, lambda *a: None
    opened, seen = [], []
    real_open, cu1.open_browser = cu1.open_browser, opened.append
    real_setup = cw.SetupBox.wait

    def paste(box):
        box.update()
        seen.append(box.go_btn.instate(["disabled"]))
        box.ident.set("not an id")
        box.secret.set("s")
        seen.append(box.go_btn.instate(["disabled"]))
        for button in box.opens:
            button.invoke()
        box.ident.set(" i.apps.googleusercontent.com ")
        box.go_btn.invoke()
        return box.answer
    cw.SetupBox.wait = paste
    got1 = w.ask_client()
    check("the Google setup is all in the app: five pages open, two values are pasted, nothing else is taken",
          got1 == {"client_id": "i.apps.googleusercontent.com", "client_secret": "s"} and seen == [True, True]
          and len(opened) == 5 and all(a.startswith("https://console.cloud.google.com/") for a in opened), (got1, seen, opened))
    cu1.builtin = lambda *a: {"client_id": "built", "client_secret": "in"}
    cw.SetupBox.wait = lambda box: seen.append("asked")
    check("a copy with the connection built in asks for nothing", w.ask_client()["client_id"] == "built" and "asked" not in seen, seen)
    cw.SetupBox.wait, cu1.open_browser, cu1.builtin = real_setup, real_open, real_built
    w.ask_client = lambda: {"client_id": "i", "client_secret": "s"}
    yw.link_label()
    check("the upload connection shows as not connected", "Connect YouTube" in yw.link_btn.cget("text"), yw.link_btn.cget("text"))
    yw.link_btn.invoke()
    pump(lambda: "connected" in yw.link_btn.cget("text"), 10)
    check("it can be connected while choosing, and the button says so",
          got0.get("refresh_token") == "R" and "connected" in yw.link_btn.cget("text") and yw.linking is None, (got0, yw.link_btn.cget("text")))
    cu0.kept, cu0.connect, cu0.keep, w.ask_client = real_c
    check("after signing in, nothing moves on until the channel is picked",
          yw.use_btn.winfo_ismapped() and yw.busy and not yw.recording and "channel" in yw.status.get(), yw.status.get())
    yw.use_btn.invoke()
    check("and the button goes once pressed", yw.picked.is_set() and not yw.use_btn.winfo_manager())
    pump(lambda: yw.recording and "so far" in yw.status.get(), 15)
    pump(seconds=1.0)
    check("a live stream shows as recording, with Stop", yw.cancel_btn.cget("text") == "Stop recording" and "LIVE" in yw.status.get()
          and yw.sofar_btn.winfo_ismapped(), (yw.cancel_btn.cget("text"), yw.status.get()))
    if shots:
        shot(root, os.path.join(shots, "youtube-live.png"))
    yw.so_far()
    pump(lambda: "so far 1" in w.paths["video"].get(), 20)
    check("what is recorded so far can be used while it records", w.paths["video"].get().endswith("(so far 1).mp4") and yw.busy, w.paths["video"].get())
    yw.cancel.set()
    pump(lambda: not yw.busy, 20)
    pump(seconds=0.3)
    check("Stop ends it and fills in the recording", w.paths["video"].get().endswith("(recorded 1).mp4") and yw.cancel_btn.cget("text") == "Cancel",
          (w.paths["video"].get(), yw.status.get()))
    with open(os.path.join(d, "args.json"), encoding="utf-8") as f:
        import json
        said = json.load(f)
    jar = said[said.index("--cookies") + 1]
    check("signed in: the sign-in window once, its cookie file deleted after, the everyday browser never read",
          asked == ["opera"] and not os.path.exists(jar) and yw.cookies is None and "--no-cookies-from-browser" in said
          and not {"--cookies-from-browser", "--username", "--password"} & set(said), (asked, jar))
    clips_signin.sign_in = real_sign_in
    yw.reset()
    del os.environ["FAKE_LIVE"], os.environ["FAKE_SECONDS"]
    fx.find_ffmpeg = fx_find
    del os.environ["CLIPS_YTDLP"]

    # the one pop-up's safety: Escape and X are No, Enter presses the default (No for a question)
    cw.ThemedBox.wait = real_wait
    for label, act, want in (("Escape", lambda bx: bx.event_generate("<Escape>"), False),
                             ("X", lambda bx: bx.tk.call(bx.protocol("WM_DELETE_WINDOW")), False),
                             ("Enter", lambda bx: bx.event_generate("<Return>"), False),
                             ("Yes button", lambda bx: bx.buttons[0].invoke(), True)):
        bx = cw.ThemedBox(root, "t", "text", ("Yes", "No"), default=1)
        bx.update()
        bx.buttons[1].focus_force()
        bx.update()
        off = (bx.winfo_rootx() + bx.winfo_width() / 2 - root.winfo_rootx() - root.winfo_width() / 2,
               bx.winfo_rooty() + bx.winfo_height() / 2 - root.winfo_rooty() - root.winfo_height() / 2)
        check("pop-up: %s opens in the middle of the window" % label, abs(off[0]) < 30 and abs(off[1]) < 60, off)
        root.after(50, lambda bx=bx, act=act: act(bx))
        root.after(3000, lambda bx=bx: bx.winfo_exists() and bx.close("timed out"))
        check("pop-up: %s answers %s" % (label, "Yes" if want else "No"), real_wait(bx) is want, bx.answer)

    root.geometry("760x520")
    pump(seconds=0.5)
    inside = [x for x in (w.suggest_btn, w.upload_btn if w.upload_btn.winfo_manager() else w.cut_btn, w.cancel_btn, w.watch_btn, w.adjust_btn, w.folder_btn, w.progress)
              if x.winfo_ismapped() and x.winfo_rooty() + x.winfo_height() <= root.winfo_rooty() + root.winfo_height()
              and x.winfo_rootx() + x.winfo_width() <= root.winfo_rootx() + root.winfo_width()]
    check("at the smallest size the buttons and bar are still inside", len(inside) == 7, len(inside))
    check("no errors inside Tk", not errors, errors)
    if shots:
        fx.measure = lambda path, cancel=None, progress=None: dict(m)
        root.geometry("980x640")
        w.preset.set(core.DEFAULT_PRESET)
        w.use_preset()
        w.suggest()
        pump(idle, 10)
        pump(seconds=1)
        shot(root, os.path.join(shots, "window.png"))
        w.set_more(False)
        root.geometry("980x640")
        pump(seconds=1)
        shot(root, os.path.join(shots, "simple.png"))
        w.book.select(w.ytab)
        pump(seconds=1)
        shot(root, os.path.join(shots, "simple-youtube.png"))
        w.book.select(w.maintab)
        bx = cw.ThemedBox(root, "Replace clips?", "2 clip file(s) in that folder will be replaced. Replace them?",
                          ("Replace", "Keep them"), default=1)
        pump(seconds=1)
        shot(bx, os.path.join(shots, "popup.png"))
        bx.close()
        tb = cw.TrimBox(root, 1, {"zero": 103.0, "last": 157.0}, 118.0, 142.0, lambda a, b: None)
        pump(seconds=1)
        shot(tb, os.path.join(shots, "adjust.png"))
        tb.destroy()
        sb = cw.SetupBox(root)
        pump(seconds=1)
        shot(sb, os.path.join(shots, "setup.png"))
        sb.destroy()
        ub = cw.UploadBox(root, 12, True, datetime.datetime(2030, 1, 2, 14, 0), [])
        ub.kids.set("No")
        pump(seconds=1)
        shot(ub, os.path.join(shots, "upload.png"))
        ub.destroy()
    root.destroy()
    print("%d failed" % len(failed))
    return 1 if failed else 0


def real_end_to_end(w, root, pump, idle, check, fx, real, opened, d, boxes):
    """Suggest, watch, cut and watch again with real ffmpeg, under pythonw as the user runs it."""
    try:
        ffmpeg = fx.find_ffmpeg()
        fx.find_ffmpeg("ffprobe"), fx.find_ffmpeg("ffplay")
    except Exception:
        print("skipped: the real run needs ffmpeg, ffprobe and ffplay")
        return
    fx.measure, fx.cut_clips, popen = real
    started = []

    def spy(cmd, *a, **k):
        p = popen(cmd, *a, **k)
        if "ffplay" in os.path.basename(cmd[0]):
            started.append((cmd, p))
        return p
    video = os.path.join(d, "real é.mp4")
    mine = os.environ.get("CLIPS_TEST_VIDEO")   # optional: a real video; a copy of it is used
    if mine:
        shutil.copy(mine, video)
    else:
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=15:d=70", "-f", "lavfi",
                        "-i", "aevalsrc=0.3*sin(2*PI*300*t)*lt(mod(t\\,12)\\,9):s=16000:d=70", "-c:v", "libx264", "-c:a", "aac",
                        video], check=True, creationflags=0x08000000, stdin=subprocess.DEVNULL)
    subprocess.Popen = spy
    w.set_path("video", video)
    w.measured.clear()
    w.max_len.set("60" if mine else "30")
    check("a new video has no folder to open yet", w.folder_btn.instate(["disabled"]) and w.watch_btn.instate(["disabled"]))
    b = len(boxes)
    w.suggest()
    pump(idle, 60)
    check("real suggest lists clips, none saved yet", w.data and w.tree.get_children() and "Nothing is saved yet" in w.status.get(),
          (w.status.get(), boxes[b:]))
    w.watch_btn.invoke()
    check("Watch plays that stretch of the original", started and "-ss" in started[-1][0] and video in started[-1][0], started)
    check("the player starts without an error", started and started[-1][1].wait(90) == 0, started and started[-1][1].poll())
    before = len(opened)
    w.cut()
    pump(idle, 120)
    out = w.paths["out"].get()
    made = sorted(w.saved.values())
    check("real cut saves the ticked clips", made and all(os.path.getsize(p) > 1000 for p in made) and
          len(made) == len(w.ticked), (made, w.status.get()))
    check("the list says which file each became", all(w.tree.set(str(r), "saved") == os.path.basename(f) for r, f in w.saved.items()))
    check("its folder is opened", opened[before:] == [out], opened[before:])
    w.watch_btn.invoke()
    check("Watch now plays the saved clip", started and started[-1][0][-1] == w.saved[min(w.saved)], started[-1][0])
    check("that plays too", started[-1][1].wait(90) == 0)
    with open(os.environ["CLIPS_LOG"], encoding="utf-8") as f:
        text = f.read()
    check("the log tells what happened", "suggestions" in text and "Made " in text and "watching:" in text)
    w.broke(ValueError, ValueError("probe"), None)
    with open(os.environ["CLIPS_LOG"], encoding="utf-8") as f:
        check("a fault in the window is logged and shown", "fault:" in f.read() and boxes[-1] == "Clips", boxes[-1:])
    subprocess.Popen = popen


def shot(win, path):
    """A picture of one window on the hidden desktop (PrintWindow; needs Pillow, only for looking at it)."""
    from PIL import Image
    gdi32 = ctypes.WinDLL("gdi32")
    for f, res in ((user32.GetParent, wintypes.HWND), (user32.GetWindowDC, wintypes.HDC), (gdi32.CreateCompatibleDC, wintypes.HDC),
                   (gdi32.CreateCompatibleBitmap, wintypes.HBITMAP)):
        f.restype = res
    hwnd = user32.GetParent(wintypes.HWND(win.winfo_id()))
    r = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    wdc = user32.GetWindowDC(wintypes.HWND(hwnd))
    mdc = gdi32.CreateCompatibleDC(wintypes.HDC(wdc))
    bmp = gdi32.CreateCompatibleBitmap(wintypes.HDC(wdc), w, h)
    gdi32.SelectObject(wintypes.HDC(mdc), wintypes.HBITMAP(bmp))
    user32.PrintWindow(wintypes.HWND(hwnd), wintypes.HDC(mdc), 2)
    head = (ctypes.c_uint32 * 11)(40, w, (-h) & 0xFFFFFFFF, 1 | (32 << 16), 0, 0, 0, 0, 0, 0, 0)
    px = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(wintypes.HDC(mdc), wintypes.HBITMAP(bmp), 0, h, px, head, 0)
    Image.frombuffer("RGBX", (w, h), px, "raw", "BGRX", 0, 1).convert("RGB").save(path)
    gdi32.DeleteObject(wintypes.HBITMAP(bmp))
    gdi32.DeleteDC(wintypes.HDC(mdc))
    user32.ReleaseDC(wintypes.HWND(hwnd), wintypes.HDC(wdc))


if __name__ == "__main__":
    if os.name != "nt":
        print("skipped: the window test needs Windows")
        sys.exit(0)
    sys.exit(child() if os.environ.get(ENV) else parent())
