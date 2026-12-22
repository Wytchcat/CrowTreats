"""Clips tool, the window. No AI, no network: it only calls clips_core and clips_ffmpeg. Run: python clips_window.py"""
import ctypes
import json
import datetime
import gc
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
from tkinter import filedialog, ttk

import clips_core as core
import clips_ffmpeg as fx

# The Smithy's look: dark iron, warm ember accent.
BG, PANEL, FIELD = "#1e1b19", "#2a2522", "#342e2a"
FG, DIM, ACCENT, ACCENT_HI = "#f2ece6", "#a89d93", "#e8833a", "#f59a55"
FONT, BOLD = ("Segoe UI", 10), ("Segoe UI", 10, "bold")
TICK, UNTICK = "☑", "☐"
SIGNALS = list(core.PRESETS[core.DEFAULT_PRESET])


def log(text):
    """One line in clips-window.log in the user's folder (CLIPS_LOG moves it). Local only; never stops the window."""
    try:
        path = os.environ.get("CLIPS_LOG") or os.path.join(os.path.expanduser("~"), "clips-window.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
    except OSError:
        pass


def dark_title(win):
    """Windows' own title bar in the dark colour too (does nothing elsewhere)."""
    if os.name == "nt":
        win.update_idletasks()
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.windll.user32.GetParent(win.winfo_id()), 20,
                                                   ctypes.byref(on), ctypes.sizeof(on))


def text_menu(event):
    """Right-click in any text box: Cut, Copy, Paste, Select all, in the app's colours."""
    w = event.widget
    if str(w.cget("state")) == "readonly" if "state" in w.keys() else False:
        return
    w.focus_set()
    m = tk.Menu(w, tearoff=0, bg=PANEL, fg=FG, activebackground=ACCENT, activeforeground=BG, bd=0, relief="flat")
    for label, name in (("Cut", "<<Cut>>"), ("Copy", "<<Copy>>"), ("Paste", "<<Paste>>")):
        m.add_command(label=label, command=lambda n=name: w.event_generate(n))
    m.add_separator()
    m.add_command(label="Select all", command=lambda: (w.select_range(0, "end"), w.icursor("end")))
    m.tk_popup(event.x_root, event.y_root)
    m.grab_release()


FORCE_AFTER, ABANDON_AFTER = 8.0, 4.0       # seconds after Cancel: cut off its programs; stop waiting for it


def stop_programs():
    """Cut off every ffmpeg and yt-dlp this app started, whatever they are doing."""
    fx.kill_all()
    y = sys.modules.get("clips_youtube")
    if y is not None:
        y._stop_all()


def read_clip_report(folder):
    """(video title, [(start, end, score, why, clip file)]) from the report.md beside clips made from a link."""
    title, rows = os.path.basename(folder), []
    trims = fx.read_trims(folder)
    try:
        with open(os.path.join(folder, "report.md"), encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return title, rows
    for ln in lines:
        if ln.startswith("# Clips report: "):
            title = ln[len("# Clips report: "):]
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) >= 5 and cells[0].startswith("clip-"):
            path = os.path.join(folder, cells[0] + ".mp4")
            try:
                if os.path.isfile(path):
                    now = trims.get(cells[0] + ".mp4", {})
                    rows.append((float(now.get("start", cells[1])), float(now.get("end", cells[2])), float(cells[3]),
                                 "|".join(cells[4:]), path))
            except ValueError:
                pass
    return title, rows


class TrimBox(tk.Toplevel):
    """Make a clip longer, shorter or move it, within the spare footage. Escape and X change nothing."""

    def __init__(self, parent, number, trim, start, end, preview):
        parent = parent.winfo_toplevel()
        super().__init__(parent, bg=BG)
        self.withdraw()
        self.title("Adjust clip %d" % number)
        self.transient(parent)
        dark_title(self)
        self.answer, self.low, self.high = None, float(trim.get("zero", 0.0)), float(trim["last"])
        self.start, self.end = float(start), float(end)
        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)
        self.text = tk.StringVar(self)
        ttk.Label(body, textvariable=self.text, justify="left").grid(row=0, column=0, columnspan=5, sticky="w", pady=(0, 10))
        self.steps = {}
        for row, (label, which) in enumerate((("Start", "start"), ("End", "end")), 1):
            ttk.Label(body, text=label).grid(row=row, column=0, sticky="w", padx=(0, 10))
            for col, step in enumerate((-5, -1, 1, 5), 1):
                b = self.steps[which, step] = ttk.Button(body, text="%+d s" % step, width=6,
                                                         command=lambda w=which, s=step: self.move(w, s))
                b.grid(row=row, column=col, padx=2, pady=2)
        row = ttk.Frame(self, padding=(18, 0, 18, 14))
        row.pack(fill="x")
        self.cancel_btn = ttk.Button(row, text="Cancel", style="Accent.TButton", command=self.destroy)
        self.cancel_btn.pack(side="right", padx=(8, 0))
        self.save_btn = ttk.Button(row, text="Save", command=self.save)
        self.save_btn.pack(side="right", padx=(8, 0))
        self.preview_btn = ttk.Button(row, text="Preview", command=lambda: preview(self.start, self.end))
        self.preview_btn.pack(side="left")
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self.cancel_btn.invoke())
        self.show()
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        self.geometry("+%d+%d" % (max(0, parent.winfo_rootx() + (parent.winfo_width() - w) // 2),
                                  max(0, parent.winfo_rooty() + (parent.winfo_height() - h) // 2)))
        self.deiconify()
        self.cancel_btn.focus_set()

    def move(self, which, step):
        if which == "start":
            self.start = max(self.low, min(self.start + step, self.end - 1.0))
        else:
            self.end = min(self.high, max(self.end + step, self.start + 1.0))
        self.show()

    def show(self):
        self.text.set("Starts %s, ends %s: %d seconds long.\nThere is footage from %s to %s."
                      % (clock(self.start), clock(self.end), round(self.end - self.start), clock(self.low), clock(self.high)))

    def save(self):
        self.answer = (self.start, self.end)
        self.destroy()

    def wait(self):
        self.grab_set()
        self.wait_window()
        return self.answer


class UploadBox(tk.Toplevel):
    """How the approved clips go up. Nothing is chosen for "made for children": the user has to say. Escape and X
    send nothing; Enter is Cancel."""

    def __init__(self, parent, count, connected, start, taken):
        import clips_upload
        parent = parent.winfo_toplevel()
        super().__init__(parent, bg=BG)
        self.withdraw()
        self.title("Upload to YouTube")
        self.transient(parent)
        dark_title(self)
        self.up, self.count, self.taken, self.answer = clips_upload, count, taken, None
        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="%d approved clip%s to upload as Shorts. Each goes up private, and YouTube makes it public "
                  "at its time, even if this computer is off." % (count, "" if count == 1 else "s"), wraplength=440,
                  justify="left").grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 10))
        self.every = tk.StringVar(self, "4")
        self.day = tk.StringVar(self, start.strftime("%Y-%m-%d"))
        self.hour = tk.StringVar(self, start.strftime("%H:%M"))
        ttk.Label(body, text="Hours between posts").grid(row=1, column=0, sticky="w")
        ttk.Combobox(body, textvariable=self.every, values=["4", "6", "8", "12", "24"], state="readonly", width=4).grid(
            row=1, column=1, sticky="w", pady=2)
        ttk.Label(body, text="Starting").grid(row=2, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(body, textvariable=self.day, width=12).grid(row=2, column=1, sticky="w", pady=2)
        ttk.Entry(body, textvariable=self.hour, width=7).grid(row=2, column=2, sticky="w", padx=(6, 0))
        ttk.Label(body, text="Made for children?").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.kids = tk.StringVar(self, "")
        self.kids_box = ttk.Combobox(body, textvariable=self.kids, values=["No", "Yes"], state="readonly", width=4)
        self.kids_box.grid(row=3, column=1, sticky="w", pady=(8, 0))
        self.when = tk.StringVar(self)
        ttk.Label(body, textvariable=self.when, style="Status.TLabel", wraplength=440, justify="left").grid(
            row=4, column=0, columnspan=4, sticky="w", pady=(10, 0))
        row = ttk.Frame(self, padding=(18, 0, 18, 14))
        row.pack(fill="x")
        self.cancel_btn = ttk.Button(row, text="Cancel", style="Accent.TButton", command=self.destroy)
        self.cancel_btn.pack(side="right", padx=(8, 0))
        self.send_btn = ttk.Button(row, text="Upload" if connected else "Connect channel and upload", command=self.send)
        self.send_btn.pack(side="right", padx=(8, 0))
        self.other_btn = ttk.Button(row, text="Use another channel", command=lambda: self.send(True))
        if connected:
            self.other_btn.pack(side="left")
        for var in (self.every, self.day, self.hour, self.kids):
            var.trace_add("write", lambda *a: self.show())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self.cancel_btn.invoke())
        self.show()
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        self.geometry("+%d+%d" % (max(0, parent.winfo_rootx() + (parent.winfo_width() - w) // 2),
                                  max(0, parent.winfo_rooty() + (parent.winfo_height() - h) // 2)))
        self.deiconify()
        self.cancel_btn.focus_set()

    def times(self):
        """The publish times as set, or None."""
        try:
            start = datetime.datetime.strptime(self.day.get().strip() + " " + self.hour.get().strip(), "%Y-%m-%d %H:%M")
        except ValueError:
            return None
        return self.up.slots(start.astimezone(), int(self.every.get()), self.count, self.taken)

    def show(self):
        times = self.times()
        if not times:
            self.when.set("Write the start like 2026-12-20 and 14:00.")
        else:
            self.when.set("First one %s, last one %s." % tuple(t.strftime("%b %d %H:%M") for t in (times[0], times[-1])))
        self.send_btn.state(["!disabled"] if times and self.kids.get() else ["disabled"])

    def send(self, again=False):
        times = self.times()
        if times and self.kids.get():
            self.answer = (times, self.kids.get() == "Yes", again)
            self.destroy()

    def wait(self):
        self.grab_set()
        self.wait_window()
        return self.answer


class SetupBox(tk.Toplevel):
    """The one-time Google setup, all in here: a button for each page and two boxes to paste into. Escape and X
    change nothing; Enter is Cancel."""

    STEPS = (("1. Press Create project, type any name, then press Create.", "https://console.cloud.google.com/cloud-resource-manager"),
             ("2. Check the project named in the upper left is your new one (if not, press it and pick it). "
              "Then, on YouTube Data API v3, press Enable.",
              "https://console.cloud.google.com/apis/library/youtube.googleapis.com"),
             ("3. Press Get Started. App name: Clips. Pick your email under User support email, press Next. "
              "Choose External, press Next. Type your email, press Next. Tick I agree, press Continue, then Create.",
              "https://console.cloud.google.com/auth/overview"),
             ("4. Under Publishing status, press Publish app, then Confirm if it asks.",
              "https://console.cloud.google.com/auth/audience"),
             ("5. Press Create client. Application type: Desktop app. Press Create. Copy the Client ID and Client "
              "secret into the boxes below straight away: the secret is shown only once.",
              "https://console.cloud.google.com/auth/clients"))

    def __init__(self, parent):
        import clips_upload
        parent = parent.winfo_toplevel()
        super().__init__(parent, bg=BG)
        self.withdraw()
        self.title("Connect your channel")
        self.transient(parent)
        dark_title(self)
        self.up, self.answer = clips_upload, None
        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        ttk.Label(body, text="This is done once, in order. On each page, check your new project is the one named at the top. "
                  "Clips never sees your password.",
                  wraplength=440, justify="left").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        self.opens = []
        for row, (text, address) in enumerate(self.STEPS, 1):
            ttk.Label(body, text=text, wraplength=420, justify="left").grid(row=row, column=0, columnspan=2, sticky="w", pady=4)
            self.opens.append(ttk.Button(body, text="Open", command=lambda a=address: self.open(a)))
            self.opens[-1].grid(row=row, column=2, padx=(12, 0), pady=2)
        self.ident, self.secret = tk.StringVar(self), tk.StringVar(self)
        ttk.Label(body, text="Client ID").grid(row=6, column=0, sticky="w", padx=(0, 8), pady=(12, 2))
        self.ident_box = ttk.Entry(body, textvariable=self.ident)
        self.ident_box.grid(row=6, column=1, columnspan=2, sticky="ew", pady=(12, 2))
        ttk.Label(body, text="Client secret").grid(row=7, column=0, sticky="w", padx=(0, 8))
        self.secret_box = ttk.Entry(body, textvariable=self.secret, show="\u2022")
        self.secret_box.grid(row=7, column=1, columnspan=2, sticky="ew")
        row = ttk.Frame(self, padding=(18, 0, 18, 14))
        row.pack(fill="x")
        self.cancel_btn = ttk.Button(row, text="Cancel", style="Accent.TButton", command=self.destroy)
        self.cancel_btn.pack(side="right", padx=(8, 0))
        self.go_btn = ttk.Button(row, text="Sign in with Google", command=self.save)
        self.go_btn.pack(side="right", padx=(8, 0))
        for var in (self.ident, self.secret):
            var.trace_add("write", lambda *a: self.show())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self.cancel_btn.invoke())
        self.show()
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        self.geometry("+%d+%d" % (max(0, parent.winfo_rootx() + (parent.winfo_width() - w) // 2),
                                  max(0, parent.winfo_rooty() + (parent.winfo_height() - h) // 2)))
        self.deiconify()
        self.ident_box.focus_set()

    def open(self, address):
        try:
            self.up.open_browser(address)
        except (OSError, core.ClipsError) as e:
            tell(self, "Connect your channel", str(e))

    def client(self):
        """The two values as given, or None while they are not both filled in properly."""
        ident, secret = self.ident.get().strip(), self.secret.get().strip()
        if ident.endswith(".apps.googleusercontent.com") and secret and " " not in secret:
            return {"client_id": ident, "client_secret": secret}

    def show(self):
        self.go_btn.state(["!disabled"] if self.client() else ["disabled"])

    def save(self):
        if self.client():
            self.answer = self.client()
            self.destroy()

    def wait(self):
        self.grab_set()
        self.wait_window()
        return self.answer


def read_approved(folder):
    """Names of the clips in this folder that were approved in the list."""
    try:
        with open(os.path.join(folder, "approved.txt"), encoding="utf-8") as f:
            return set(f.read().split())
    except (OSError, ValueError):
        return set()


def apply_theme(root):
    root.configure(bg=BG)
    for kind in ("TEntry", "TSpinbox", "Entry"):
        root.bind_class(kind, "<Button-3>", text_menu)
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", BG)
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=BG, foreground=FG, fieldbackground=FIELD, font=FONT, bordercolor=PANEL,
                lightcolor=PANEL, darkcolor=PANEL, troughcolor=PANEL, insertcolor=FG, arrowcolor=FG,
                selectbackground=ACCENT, selectforeground=BG, focuscolor=ACCENT)
    s.configure("TButton", background=FIELD, padding=(10, 4))
    s.map("TButton", background=[("disabled", PANEL), ("active", "#453c36")], foreground=[("disabled", DIM)],
          bordercolor=[("focus", ACCENT)])
    s.configure("Accent.TButton", background=ACCENT, foreground=BG, font=BOLD)
    s.map("Accent.TButton", background=[("disabled", PANEL), ("active", ACCENT_HI)], foreground=[("disabled", DIM)])
    s.configure("TCheckbutton", indicatorbackground=FIELD, indicatorforeground=ACCENT)
    s.map("TCheckbutton", background=[("active", BG)], indicatorbackground=[("pressed", PANEL)])
    for w in ("TEntry", "TSpinbox", "TCombobox"):
        s.map(w, fieldbackground=[("readonly", FIELD), ("disabled", PANEL)], foreground=[("readonly", FG)],
              bordercolor=[("focus", ACCENT)])
    s.configure("Treeview", background=PANEL, fieldbackground=PANEL, rowheight=26)
    s.map("Treeview", background=[("selected", "#5a4332")], foreground=[("selected", FG)])
    s.configure("Treeview.Heading", background=FIELD, font=BOLD)
    s.map("Treeview.Heading", background=[("active", FIELD)])
    s.configure("Horizontal.TProgressbar", background=ACCENT)
    s.configure("Dim.TLabel", foreground=DIM)
    s.configure("TNotebook", background=BG, borderwidth=0)
    # both tabs one size, chosen or not: only the colour says which one is showing
    s.configure("TNotebook.Tab", background=PANEL, foreground=DIM, padding=(16, 6), borderwidth=0, width=26, anchor="center")
    s.map("TNotebook.Tab", background=[("selected", FIELD)], foreground=[("selected", ACCENT_HI)],
          padding=[("selected", (16, 6))], expand=[("selected", (0, 0, 0, 0))])
    s.configure("Status.TLabel", foreground=ACCENT_HI, font=BOLD)       # what it is doing, in the orange
    s.configure("Working.TLabel", background=FIELD, foreground=FG, font=BOLD)


class ThemedBox(tk.Toplevel):
    """The one pop-up. Escape and X mean No; Enter presses only the default button; modal to its window."""

    def __init__(self, parent, title, text, buttons=("OK",), default=0):
        parent = parent.winfo_toplevel()
        super().__init__(parent, bg=BG)
        self.answer = False
        self.withdraw()                  # placed before it is shown, so it never jumps
        self.title(title)
        self.transient(parent)
        dark_title(self)
        self.minsize(340, 140)
        ttk.Label(self, text=text, wraplength=420, justify="left", padding=18).pack(fill="both", expand=True)
        row = ttk.Frame(self, padding=(18, 0, 18, 14))
        row.pack(fill="x")
        self.buttons = []
        for i in reversed(range(len(buttons))):
            b = ttk.Button(row, text=buttons[i], style="Accent.TButton" if i == default else "TButton",
                           command=lambda yes=(i == 0 and len(buttons) > 1): self.close(yes))
            b.pack(side="right", padx=(8, 0))
            self.buttons.insert(0, b)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda e: self.close())
        self.bind("<Return>", lambda e: self.buttons[default].invoke())
        self.centre(parent)
        self.deiconify()
        self.buttons[default].focus_set()

    def centre(self, parent):
        self.update_idletasks()
        w, h = max(340, self.winfo_reqwidth()), max(140, self.winfo_reqheight())
        x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - h) // 2
        x = max(0, min(x, self.winfo_screenwidth() - w))
        y = max(0, min(y, self.winfo_screenheight() - h - 60))
        self.geometry("+%d+%d" % (x, y))

    def close(self, yes=False):
        self.answer = yes
        self.destroy()

    def wait(self):
        self.grab_set()
        self.wait_window()
        return self.answer


def ask(parent, title, text, yes="Yes", no="No"):
    """True only when the Yes button is chosen. No is the default."""
    return ThemedBox(parent, title, text, (yes, no), default=1).wait()


def tell(parent, title, text):
    ThemedBox(parent, title, text).wait()


class ClipsWindow:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.cancel = threading.Event()
        self.worker = None
        self.review_only = False        # the list is of clips already made, not suggestions to cut
        self.yw = None          # the From YouTube tab, built the first time it is opened
        self.measured = {}      # (path, size, mtime) -> measurements, so presets and weights re-score at once
        self.data = None        # (src, measurements, cues, notes, suggestions) of the list on screen
        self.ticked = set()     # ranks
        self.saved = {}         # rank -> the clip file made from it
        self.listed, self.waiting = [], []      # clip folders in the list, and ones to add after a job
        self.saved_in = None
        self.player = None
        self.what, self.since = "", 0.0
        root.report_callback_exception = self.broke
        root.title("Clips (no AI)")
        left, top, right, bottom = work_area(root)
        root.minsize(760, 560)
        # inside the screen above the taskbar, title bar included, so the bottom lines are never hidden
        root.geometry("%dx%d+%d+%d" % (min(980, right - left), min(780, bottom - top - 40),
                                       left + max(0, (right - left - 996) // 2), top))
        apply_theme(root)
        dark_title(root)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.sending, self.send_cancel = None, threading.Event()    # an upload runs beside everything else
        self._build()
        self._busy(False)
        root.after(100, self._poll)

    # ---- layout ----
    def _build_settings(self):
        """How clips are chosen and shaped. Above the tabs, because both a video file and a YouTube link use them."""
        shared = self.shared = ttk.Frame(self.root, padding=(18, 0, 18, 2))     # shown by More options
        opts = ttk.Frame(shared)
        opts.pack(fill="x")
        self.preset = tk.StringVar(self.root, core.DEFAULT_PRESET)
        self.reframe = tk.StringVar(self.root, "blur")
        self.min_len, self.max_len, self.count = (tk.StringVar(self.root, v) for v in ("20", "60", "20"))
        self.spread, self.overwrite = tk.BooleanVar(self.root), tk.BooleanVar(self.root)
        ttk.Label(opts, text="Preset").pack(side="left")
        box = ttk.Combobox(opts, textvariable=self.preset, values=list(core.PRESETS), state="readonly", width=15)
        box.pack(side="left", padx=(6, 14))
        box.bind("<<ComboboxSelected>>", lambda e: self.use_preset())
        for label, var in (("Shortest (s)", self.min_len), ("Longest (s)", self.max_len)):
            ttk.Label(opts, text=label).pack(side="left")
            ttk.Spinbox(opts, textvariable=var, from_=1, to=600, width=5).pack(side="left", padx=(6, 14))
        ttk.Label(opts, text="Shape").pack(side="left", padx=(0, 6))
        ttk.Combobox(opts, textvariable=self.reframe, values=["blur", "crop", "stack"], state="readonly", width=6).pack(
            side="left", padx=(0, 14))
        ttk.Checkbutton(opts, text="Spread over the video", variable=self.spread).pack(side="left")

        wf = ttk.Frame(shared, padding=(0, 6, 0, 0))
        wf.pack(fill="x")
        ttk.Label(wf, text="Weights (0 = off)", style="Dim.TLabel").grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 8))
        self.weights = {}
        for i, name in enumerate(SIGNALS):
            self.weights[name] = tk.StringVar(self.root)
            ttk.Label(wf, text=name.capitalize()).grid(row=0, column=i + 1, sticky="w")
            ttk.Spinbox(wf, textvariable=self.weights[name], from_=0, to=10, increment=0.5, width=6).grid(
                row=1, column=i + 1, sticky="w", padx=(0, 8))
        ttk.Button(wf, text="Load weights...", command=self.load_weights).grid(row=1, column=len(SIGNALS) + 1)
        self.use_preset()

    def _build(self):
        self.more = False
        top = ttk.Frame(self.root, padding=(8, 8, 8, 0))
        top.pack(fill="x")
        self.more_btn = ttk.Button(top, text="More options", command=lambda: self.set_more(not self.more))
        self.more_btn.pack(side="right")
        ttk.Button(top, text="Check for updates", command=self.check_updates).pack(side="right", padx=8)
        self.ai_btn = ttk.Button(top, command=self.ai_panel)
        self.ai_btn.pack(side="right")
        self.ai_label()
        self._build_settings()
        self.book = ttk.Notebook(self.root)
        self.book.pack(fill="both", expand=True, padx=6, pady=6)
        self.ytab = ttk.Frame(self.book, padding=12)          # first, and the one that opens
        self.book.add(self.ytab, text="From YouTube")
        main = self.maintab = ttk.Frame(self.book, padding=12)
        self.book.add(main, text="A video on this computer")
        self.book.bind("<<NotebookTabChanged>>", lambda e: self.book.select() == str(self.ytab) and self.build_panel())
        main.columnconfigure(0, weight=1)
        main.rowconfigure(3, weight=1)

        files = ttk.Frame(main)
        files.grid(row=0, column=0, sticky="ew")
        files.columnconfigure(1, weight=1)
        self.paths, self.extras = {}, []     # extras: grid widgets that More options shows
        rows = [("video", "Video", [("Video", "*.mp4 *.mkv *.mov *.avi *.webm *.ts *.flv *.m4v"), ("All files", "*.*")]),
                ("subs", "Subtitles (optional)", [("Subtitles", "*.srt *.vtt"), ("All files", "*.*")]),
                ("hints", "Hint file (optional)", [("Text", "*.txt"), ("All files", "*.*")]),
                ("chat", "Chat log (optional)", [("Chat log", "*.txt *.csv *.log"), ("All files", "*.*")]),
                ("out", "Save clips in", None)]
        for r, (key, label, types) in enumerate(rows):
            var = self.paths[key] = tk.StringVar(self.root)
            name = ttk.Label(files, text=label)
            name.grid(row=r, column=0, sticky="w", padx=(0, 8), pady=2)
            entry = ttk.Entry(files, textvariable=var)
            entry.grid(row=r, column=1, sticky="ew", pady=2)
            pick = ttk.Button(files, text="Choose...", command=lambda k=key, t=types: self.choose(k, t))
            pick.grid(row=r, column=2, padx=(8, 0), pady=2)
            if key != "video":
                self.extras += [name, entry, pick]
        about = ttk.Button(files, text="About", command=self.about)
        about.grid(row=len(rows) - 1, column=3, sticky="ew", padx=(8, 0), pady=2)
        self.extras.append(about)

        table = ttk.Frame(main)
        table.grid(row=3, column=0, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("tick", "n", "start", "end", "score", "saved", "why"), show="headings", height=8)
        for col, head, width in (("tick", "Cut", 44), ("n", "#", 40), ("start", "Start", 70), ("end", "End", 70),
                                 ("score", "Score", 60), ("saved", "Saved as", 90), ("why", "Why", 430)):
            self.tree.heading(col, text=head)
            self.tree.column(col, width=width, minwidth=width if col != "why" else 200, stretch=col == "why",
                             anchor="w" if col == "why" else "center")
        self.tree.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        bar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=bar.set)
        self.working = ttk.Label(table, style="Working.TLabel", justify="center", anchor="center", padding=16)
        self.tree.bind("<Button-1>", self.on_click)
        self.tree.bind("<space>", lambda e: self.toggle(self.tree.focus()))
        self.tree.bind("<Double-1>", self.on_double)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._busy(self.busy))

        foot = ttk.Frame(main, padding=(0, 8, 0, 0))
        foot.grid(row=4, column=0, sticky="ew")
        self.suggest_btn = ttk.Button(foot, text="Suggest clips", style="Accent.TButton", command=self.suggest)
        self.suggest_btn.pack(side="left")
        self.cut_btn = ttk.Button(foot, text="Cut ticked", style="Accent.TButton", command=self.cut)
        self.cut_btn.pack(side="left", padx=8)
        self.cancel_btn = ttk.Button(foot, text="Cancel", command=self.do_cancel)
        self.cancel_btn.pack(side="left")
        self.watch_btn = ttk.Button(foot, text="Watch", command=self.watch)
        self.watch_btn.pack(side="left", padx=(8, 0))
        self.adjust_btn = ttk.Button(foot, text="Adjust...", command=self.adjust)
        self.adjust_btn.pack(side="left", padx=(8, 0))
        self.folder_btn = ttk.Button(foot, text="Open folder", command=self.open_folder)
        self.upload_btn = ttk.Button(foot, text="Upload...", style="Accent.TButton", command=self.upload)    # with a list of clips
        self.folder_btn.pack(side="left", padx=(8, 0))
        extra = self.foot_extra = ttk.Frame(foot)          # shown by More options
        ttk.Label(extra, text="Suggestions").pack(side="left", padx=(8, 4))
        ttk.Spinbox(extra, textvariable=self.count, from_=1, to=600, width=5).pack(side="left")
        ttk.Checkbutton(extra, text="Replace old clips", variable=self.overwrite).pack(side="left", padx=(8, 0))

        self.progress = ttk.Progressbar(main, mode="determinate", maximum=1)
        self.progress.grid(row=5, column=0, sticky="ew", pady=(8, 4))
        self.status = tk.StringVar(self.root, "Choose a video, then press Suggest clips.")
        line = ttk.Label(main, textvariable=self.status, style="Status.TLabel", justify="left")
        line.grid(row=6, column=0, sticky="ew")
        line.bind("<Configure>", lambda e: line.configure(wraplength=e.width))
        self.set_more(False)         # the simple view; More options shows the rest
        self.build_panel()

    def set_more(self, more):
        """The simple view has only what is needed to get clips; More options shows the rest."""
        self.more = more
        self.more_btn.configure(text="Fewer options" if more else "More options")
        for widget in self.extras:
            widget.grid() if more else widget.grid_remove()
        self.tree.configure(displaycolumns="#all" if more else ("tick", "n", "start", "end", "why"))
        if more:
            self.shared.pack(fill="x", before=self.book)
            self.foot_extra.pack(side="left")
        else:
            self.shared.pack_forget()
            self.foot_extra.pack_forget()
        if self.yw is not None:
            self.yw.set_more(more)
        if more:                         # taller if the extra rows need it, but never past the taskbar
            self.root.update_idletasks()
            need, (_, top, _, bottom) = self.root.winfo_reqheight(), work_area(self.root)
            if need > self.root.winfo_height() > 1:
                self.root.geometry("%dx%d" % (self.root.winfo_width(), min(need, bottom - top - 40)))

    # ---- the optional AI add-on (the addon folder); nothing of it runs unless it is switched on ----
    def ai_on(self):
        try:
            from addon import state
        except ImportError:
            return False
        return state.settings()["on"]

    def ai_label(self):
        on = self.ai_on()
        self.ai_btn.configure(text="AI add-on: %s" % ("on" if on else "off"))
        self.root.title("Clips" if on else "Clips (no AI)")

    def ai_panel(self):
        from addon import panel
        panel.AIBox(self.root, self.ai_label)

    def ai_choose(self):
        """What chooses the clips when AI is on, or None. ClipsError when it is on but not downloaded."""
        if not self.ai_on():
            return None
        from addon import choose, state
        if state.missing():
            raise core.ClipsError("AI is switched on but not downloaded yet. Open AI add-on and press Download, or "
                                  "switch it off.")
        return choose.choose

    # ---- inputs ----
    def choose(self, key, types):
        if types is None:
            p = filedialog.askdirectory(parent=self.root, mustexist=False)
        else:
            p = filedialog.askopenfilename(parent=self.root, filetypes=types)
        if p:
            self.set_path(key, os.path.normpath(p))

    def set_path(self, key, p):
        self.paths[key].set(p)
        if key == "video":      # a new video: the old list and folder no longer belong to it
            self.paths["out"].set(os.path.join(os.path.dirname(p), "clips", os.path.splitext(os.path.basename(p))[0]))
            self.saved_in = None
            self.review_only = False
            self.show([])
            self.data = None
            self._busy(False)

    def use_preset(self):
        for name, v in core.PRESETS[self.preset.get()].items():
            self.weights[name].set("%g" % v)

    def load_weights(self):
        p = filedialog.askopenfilename(parent=self.root, filetypes=[("Weights", "*.json"), ("All files", "*.*")])
        if p:
            self.apply_weights_file(p)

    def apply_weights_file(self, p):
        try:
            with open(p, encoding="utf-8") as f:
                w = {k: float(v) for k, v in json.load(f).items() if k in self.weights}
        except (OSError, ValueError, TypeError, AttributeError):
            tell(self.root, "Weights", "That file is not a weights file, so nothing was changed.")
            return
        for k, v in w.items():
            self.weights[k].set("%g" % v)

    def build_panel(self):
        if self.yw is None:
            import clips_youtube_window        # only now is any network code loaded
            self.yw = clips_youtube_window.YouTubePanel(self.ytab, self.fetched, self.batch_settings, self)
            self.yw.pack(fill="both", expand=True)
            self.yw.set_more(self.more)

    def show_main_tab(self):
        self.book.select(self.maintab)

    # ---- clips already made: listed as each video is finished, to watch and approve while the rest go on ----
    def add_clips(self, folder):
        if self.busy:                   # a job on this screen: they are added when it ends
            self.waiting.append(folder)
            return
        if not (self.review_only and self.data):
            self.review_only = True
            self.data = (None, None, [], [], [])
            self.show([])
            self.tree.heading("tick", text="Approve")
            self.tree.column("tick", width=76, minwidth=76)
            listed, self.listed = self.listed, []
            for old in listed:
                self._add(old)
        self._add(folder)
        self._busy(False)

    def _add(self, folder):
        title, rows = read_clip_report(folder)
        if folder in self.listed or not rows:
            return
        self.listed.append(folder)
        approved, sug = read_approved(folder), self.data[4]
        for start, end, score, why, path in rows:
            rank = len(sug) + 1
            sug.append({"rank": rank, "start": start, "end": end, "score": score, "overlaps": [], "folder": folder,
                        "why": "%s: %s" % (title, why), "sig": {"flashing": False}})
            self.saved[rank] = path
            if os.path.basename(path) in approved:
                self.ticked.add(rank)
            self.tree.insert("", "end", iid=str(rank), values=(
                TICK if rank in self.ticked else UNTICK, rank, clock(start), clock(end), "%.2f" % score,
                self.saved_as(folder, path), sug[-1]["why"]))
        self.saved_in = self.listed[0] if len(self.listed) == 1 else os.path.dirname(self.listed[0])

    def saved_as(self, folder, path):
        """The clip's file name, or when it goes up once it has been uploaded."""
        import clips_upload
        sent = clips_upload.read_uploaded(folder).get(os.path.basename(path))
        if not sent:
            return os.path.basename(path)
        return "posts " + datetime.datetime.fromisoformat(sent["publish_at"]).strftime("%b %d %H:%M")

    # ---- uploading the approved ones ----
    def waiting_to_go(self):
        """(approved clips not yet uploaded as [(file, title)], publish times already taken)"""
        import clips_upload
        clips, taken = [], []
        for folder in self.listed:
            sent = clips_upload.read_uploaded(folder)
            taken += [datetime.datetime.fromisoformat(v["publish_at"]) for v in sent.values()]
            title, titles = read_clip_report(folder)[0], fx.read_titles(folder)
            for c in self.data[4]:
                name = os.path.basename(self.saved[c["rank"]])
                if c["folder"] == folder and c["rank"] in self.ticked and name not in sent:
                    number = name.rsplit("-", 1)[-1].split(".")[0]
                    clips.append((self.saved[c["rank"]], titles.get(name, "%s #%s" % (title[:90], number))[:100]))
        return clips, taken

    def upload(self):
        import clips_upload                 # only now is any upload code loaded
        if not (self.review_only and self.data) or self.busy or self.sending is not None:
            return
        clips, taken = self.waiting_to_go()
        if not clips:
            return tell(self.root, "Upload", "Every approved clip has already been uploaded.")
        start = datetime.datetime.now().replace(minute=0, second=0, microsecond=0) + datetime.timedelta(hours=1)
        connected = clips_upload.kept()
        got = UploadBox(self.root, len(clips), bool(connected), start, taken).wait()
        if not got:
            return
        times, kids, again = got
        client = None
        if again or not connected:
            client = {k: connected[k] for k in ("client_id", "client_secret")} if connected else self.ask_client()
            if not client:
                return

        def send():
            try:
                if client:
                    self.q.put(("send_step", (0, 1, "Sign in on the Google page that just opened in your browser")))
                    clips_upload.keep(clips_upload.connect(client, self.send_cancel))
                self.q.put(("sent", clips_upload.send_all(clips, times, kids, self.send_cancel,
                                                          lambda *a: self.q.put(("send_step", a)))))
            except core.ClipsError as e:
                self.q.put(("sendfail", str(e)))
            except Exception as e:
                log("fault: " + traceback.format_exc())
                self.q.put(("sendfail", "The upload went wrong: %s: %s" % (type(e).__name__, e)))
        gc.collect()        # the closed boxes go now, on this thread: Tk dislikes being tidied from the worker
        self.send_cancel.clear()
        self.sending = {path for path, _ in clips}
        self.status.set("Uploading...")
        self._busy(False)
        threading.Thread(target=send, daemon=True).start()

    def ask_client(self):
        import clips_upload
        return clips_upload.builtin() or SetupBox(self.root).wait()

    def uploaded_marks(self):
        for c in (self.data[4] if self.review_only and self.data else []):
            self.tree.set(str(c["rank"]), "saved", self.saved_as(c["folder"], self.saved[c["rank"]]))

    def save_approved(self, folder):
        names = [os.path.basename(self.saved[c["rank"]]) for c in self.data[4]
                 if c["folder"] == folder and c["rank"] in self.ticked]
        try:
            with open(os.path.join(folder, "approved.txt"), "w", encoding="utf-8") as f:
                f.write("".join(n + "\n" for n in names))
        except OSError as e:
            self.status.set("The approval could not be saved: %s" % e)
            return False
        return True

    def review(self, folders):
        """The end of a fetch from the From YouTube tab: make sure all its clips are listed, and show them."""
        for folder in folders:
            self.add_clips(folder)
        if not (self.review_only and self.tree.get_children()):
            return
        if not self.tree.selection():
            first = self.tree.get_children()[0]
            self.tree.selection_set(first)
            self.tree.focus(first)
            self._busy(False)
        self.book.select(self.maintab)
        count = len(self.saved)
        self.status.set("Made %d clip%s, listed here. Select one and press Watch to see it, and tick Approve on the ones "
                        "to keep. They are saved in %s" % (count, "" if count == 1 else "s", self.saved_in))

    def batch_settings(self):
        """The cutting choices on this window, for cutting a batch. ValueError when a box is not a number."""
        got = {"preset": self.preset.get(), "weights": {k: float(v.get()) for k, v in self.weights.items()},
               "min_len": float(self.min_len.get()), "max_len": float(self.max_len.get()),
               "spread": self.spread.get(), "reframe": self.reframe.get()}
        ai = self.ai_choose()
        return dict(got, choose=ai) if ai else got

    def fetched(self, video, subs):
        self.paths["video"].set(os.path.normpath(video))
        self.paths["subs"].set(os.path.normpath(subs) if subs else "")
        self.paths["out"].set(os.path.join(os.path.dirname(os.path.normpath(video)), "clips",
                                           os.path.splitext(os.path.basename(video))[0]))

    def about(self):
        here = os.path.dirname(os.path.abspath(__file__))
        try:
            with open(os.path.join(here, "..", "ABOUT.txt"), encoding="utf-8") as f:
                text = f.read().strip()
        except OSError:
            text = "Clips (no AI): cut a long video into short vertical clips. No AI is used."
        tell(self.root, "About Clips", text)

    # ---- updates ----
    def check_updates(self):
        import clips_update              # only now is any network code loaded
        if self.busy or (self.yw is not None and self.yw.busy):
            tell(self.root, "Check for updates", "Clips is still working. Let it finish, or press Cancel, then check again.")
            return
        have = clips_update.installed()
        if not have:
            tell(self.root, "Check for updates", "This copy was not installed by ClipsSetup.exe, so it cannot update itself.")
            return
        self.book.select(self.maintab)
        self.status.set("Checking for updates...")

        def check_job(have):
            new, sha = clips_update.newest()
            try:
                small = clips_update.newest_files()
            except core.ClipsError:
                small = None
            if small and small[2] == clips_update.base():       # the app's own files are all that changed
                return have, small[0], small[1], False
            return have, new, sha, True
        self._start(check_job, have)

    def offer_update(self, have, new, sha, full):
        import clips_update
        if new <= have:
            self.status.set("Clips is up to date.")
            tell(self.root, "Check for updates", "Clips is up to date (version %s)." % have)
            return
        how = ("This one needs the setup program: Update downloads it, closes Clips and opens setup. Press Reinstall there."
               if full else "Update downloads only what is new, then Clips starts again by itself.")
        if not ask(self.root, "Update Clips", "A newer Clips is ready (version %s, yours is %s).\n\n%s" % (new, have, how),
                   yes="Update", no="Not now"):
            self.status.set("Not updated.")
            return

        def get_job(sha):
            return clips_update.download(sha, lambda *a: self.q.put(("step", a)), self.cancel,
                                         name="ClipsSetup.exe" if full else "ClipsUpdate.zip")
        self.status.set("Downloading the update...")
        self._start(get_job, sha)

    def install_update(self, path):
        import clips_update
        if self.sending is not None:
            self.status.set("Not updated.")
            return tell(self.root, "Clips", "Clips are still uploading. Update when that has finished.")
        try:
            if path.endswith(".zip"):
                clips_update.apply(path)
                clips_update.restart()
            else:
                clips_update.run_setup(path)     # setup replaces the files, so this window has to be gone
        except (OSError, core.ClipsError) as e:
            self.status.set("Not updated.")
            tell(self.root, "Clips", "The update did not work: %s" % e)
            return
        self.leave()

    def leave(self):
        self.stop_watching()
        self.root.destroy()

    # ---- jobs ----
    def _start(self, job, *args):
        self.cancel.clear()
        self.what, self.since = "Working", time.time()
        log("%s started: %s" % (job.__name__, args[0]))

        def run():
            try:
                self.q.put((job.__name__, job(*args)))
            except core.ClipsError as e:
                self.q.put(("error", str(e)))
            except Exception as e:      # anything else must reach the user, not vanish with the thread
                log("fault: " + traceback.format_exc())
                self.q.put(("error", "Something went wrong: %s: %s" % (type(e).__name__, e)))
        self.worker = threading.Thread(target=run, daemon=True)
        self._busy(True)
        self.worker.start()

    def suggest(self):
        src = self.paths["video"].get().strip()
        try:
            if not os.path.isfile(src):
                raise core.ClipsError("Choose a video first: that file was not found.")
            opts = {"preset": self.preset.get(), "weights": {k: float(v.get()) for k, v in self.weights.items()},
                    "min_len": float(self.min_len.get()), "max_len": float(self.max_len.get()),
                    "count": int(self.count.get()), "spread": self.spread.get()}
            ai = self.ai_choose()
        except core.ClipsError as e:
            return tell(self.root, "Clips", str(e))
        except ValueError:
            return tell(self.root, "Clips", "Lengths, the number of suggestions and the weights must be numbers.")
        extra = [self.paths[k].get().strip() or None for k in ("subs", "hints", "chat")]
        self.review_only = False
        self.show([])
        self.data = None
        self.status.set("Reading the video...")
        self._start(self.suggest_job, os.path.abspath(src), extra, opts, ai)

    def suggest_job(self, src, extra, opts, ai=None):
        st = os.stat(src)
        key = (src, st.st_size, st.st_mtime_ns)
        m = self.measured.get(key)
        if m is None:
            m = self.measured[key] = fx.measure(src, self.cancel, progress=lambda *a: self.q.put(("step", a)))
        cues, ht, hw, chat, notes = fx.load_inputs(src, m, *extra, cancel=self.cancel)
        count = opts.pop("count")
        if ai:
            sug, cues = ai(src, m, cues, min_len=opts["min_len"], max_len=opts["max_len"], count=count, cancel=self.cancel,
                           progress=lambda *a: self.q.put(("step", a)), keep_captions=True)
            # the "no captions" note is only true if the AI made none either
            notes = [n for n in notes if not n.startswith("No subtitle text")]
            return src, m, cues, notes, sug
        sug = core.distinct(core.suggest(m, hint_times=ht, hint_words=hw, chat=chat, cues=cues, count=count if opts["spread"] else 100000, **opts), count)
        if not sug:
            raise core.ClipsError("Nothing to clip: no stretch fits the length range.")
        return src, m, cues, notes, sug

    def cut(self):
        if not self.data or not self.ticked:
            return tell(self.root, "Clips", "Tick at least one suggestion first.")
        src, m, cues, notes, sug = self.data
        picks = [c for c in sug if c["rank"] in self.ticked]      # best first, so clip-1 is the best, as on the command line
        out = self.paths["out"].get().strip()
        if not out:
            return tell(self.root, "Clips", "Choose a folder for the clips.")
        over = self.overwrite.get()
        if self.ai_on() and not self.paths["subs"].get().strip():
            from addon import choose
            cues = choose.saved_cues(src) or cues       # words corrected by hand since they were written
        there = [i for i in range(1, len(picks) + 1) if os.path.exists(os.path.join(out, "clip-%d.mp4" % i))]
        if over and there and not ask(self.root, "Replace clips?",
                                      "%d clip file(s) in that folder will be replaced. Replace them?" % len(there),
                                      yes="Replace", no="Keep them"):
            return
        self.progress.configure(value=0)
        self.status.set("Cutting clip 1 of %d..." % len(picks))
        self._start(self.cut_job, src, m, out, picks, cues, notes, self.reframe.get(), over)

    def cut_job(self, src, m, out, picks, cues, notes, reframe, over):
        try:
            made, skipped = fx.cut_clips(src, out, picks, cues=cues, reframe=reframe, overwrite=over, cancel=self.cancel,
                                         progress=lambda i, n: self.q.put(("step", (i, n, "Cut %d of %d" % (i, n)))))
            if skipped:
                notes = notes + ["Left alone (already there): " + ", ".join(os.path.basename(s) for s in skipped)]
            fx.write_titles(out, [("clip-%d.mp4" % i, c) for i, c in enumerate(picks, 1)
                                  if os.path.join(out, "clip-%d.mp4" % i) in made])
            name = os.path.splitext(os.path.basename(src))[0]
            with open(os.path.join(out, "report.md"), "w", encoding="utf-8") as f:
                f.write(core.report_md(name, m, picks, notes))
        except OSError as e:
            raise core.ClipsError("The clips could not be saved there: %s" % e)
        files = {c["rank"]: os.path.join(out, "clip-%d.mp4" % i) for i, c in enumerate(picks, 1)}
        return len(made), len(skipped), out, {r: f for r, f in files.items() if os.path.isfile(f)}

    def do_cancel(self):
        if self.sending is not None:
            self.send_cancel.set()
            self.status.set("Cancelling the upload...")
            if not self.busy:
                return
        self.cancel.set()
        self.status.set("Cancelling...")
        # Cancel is asked of the job politely first; if it has not stopped, its programs are cut off, and after that
        # the window stops waiting for it
        self.root.after(int(FORCE_AFTER * 1000), self.force_stop)

    def force_stop(self):
        if not (self.busy and self.cancel.is_set()):
            return
        log("Cancel: the job did not stop, cutting off its programs")
        stop_programs()
        self.root.after(int(ABANDON_AFTER * 1000), self.abandon)

    def abandon(self):
        if self.busy and self.cancel.is_set():
            log("Cancel: the job still did not answer; the window stopped waiting for it")
            self._busy(False)
            self.status.set("Stopped. The job did not answer to Cancel, so it was cut off.")

    def on_close(self):
        if self.sending is not None:
            if not ask(self.root, "Stop and close?", "Clips are still uploading. Those already up stay scheduled. Stop the "
                       "rest and close?", yes="Stop and close", no="Keep working"):
                return
            self.send_cancel.set()
        if self.yw is not None and self.yw.busy and not self.yw.recording:
            if not ask(self.root, "Stop and close?", "Something is still being fetched from YouTube. Stop and close the window?",
                       yes="Stop and close", no="Keep working"):
                return
            self.yw.cancel.set()
            stop_programs()
        if self.worker and self.worker.is_alive():
            if not ask(self.root, "Stop and close?", "A job is still running. Stop it and close the window?",
                       yes="Stop and close", no="Keep working"):
                return
            self.cancel.set()
            self.worker.join(10)
        if self.yw is not None and self.yw.recording:
            if not ask(self.root, "Recording", "A live stream is being recorded. Close anyway? The recorded parts stay in the "
                       "downloads folder, not joined into one video.", yes="Close anyway", no="Keep recording"):
                return
        self.leave()

    def _busy(self, busy):
        self.busy = busy
        self.suggest_btn.state(["disabled"] if busy else ["!disabled"])
        self.cut_btn.state(["!disabled"] if not busy and self.data and not self.review_only else ["disabled"])
        self.cancel_btn.state(["!disabled"] if busy or self.sending is not None else ["disabled"])
        self.watch_btn.state(["!disabled"] if not busy and self.data and self.tree.selection() else ["disabled"])
        self.adjust_btn.state(["!disabled"] if not busy and self.data and self.tree.selection() else ["disabled"])
        self.folder_btn.state(["!disabled"] if self.saved_in else ["disabled"])
        if self.review_only and self.data:          # a list of finished clips: cutting gives way to uploading
            self.cut_btn.pack_forget()
            self.upload_btn.pack(side="left", padx=(8, 0), after=self.suggest_btn)
            self.upload_btn.state(["!disabled"] if not busy and self.ticked and self.sending is None else ["disabled"])
        else:
            self.upload_btn.pack_forget()
            self.cut_btn.pack(side="left", padx=8, after=self.suggest_btn)
        # greyed buttons alone looked like missing ones: say what is going on, in the middle of the window
        self.suggest_btn.configure(text="Working..." if busy else "Suggest clips")
        if busy:
            self.working.place(relx=0.5, rely=0.5, anchor="center")
        else:
            self.working.place_forget()

    def _poll(self):
        try:
            while True:
                kind, value = self.q.get_nowait()
                self.handle(kind, value)
        except queue.Empty:
            pass
        while self.waiting and not self.busy:
            self.add_clips(self.waiting.pop(0))
        if self.busy and time.time() - self.since >= 2 and not self.cancel.is_set():
            self.status.set("%s... %s so far" % (self.what, clock(time.time() - self.since)))
        if self.busy:
            self.working.configure(text=self.status.get() + "\n\nThe other buttons come back when this finishes. "
                                                           "Cancel stops it.")
        self.root.after(100, self._poll)

    def handle(self, kind, value):
        if kind == "send_step":
            self.status.set(value[2] + "...")
            self.uploaded_marks()
            return
        if kind in ("sent", "sendfail"):
            self.sending = None
            self._busy(self.busy)
            self.uploaded_marks()           # some may have gone up even if it stopped
            if kind == "sent":
                self.status.set("%d clip%s uploaded and scheduled. You can change the times in YouTube Studio."
                                % (value, "" if value == 1 else "s"))
            else:
                log("upload: " + value)
                self.status.set(value)
                if value != "Cancelled.":
                    tell(self.root, "Upload", value)
            return
        if kind == "step":
            done, of, what = value
            self.progress.configure(value=done / of)
            self.what = what
            self.status.set(what + "...")
            return
        self._busy(False)
        self.progress.configure(value=0 if kind == "error" else 1)
        if kind == "error":
            log("error: " + value)
            self.status.set(value)
            self.uploaded_marks()           # some may have gone up before it stopped
            if value != "Cancelled.":
                tell(self.root, "Clips", value)
        elif kind in ("check_job", "get_job"):
            if self.cancel.is_set():
                self.status.set("Cancelled.")
            elif kind == "check_job":
                self.offer_update(*value)
            else:
                self.install_update(value)
        elif kind == "trim_job":
            rank, dst, trim, start, end = value
            c = self.data[4][rank - 1]
            self.retimed(c, start, end)
            if self.review_only:
                fx.write_trim(c["folder"], os.path.basename(dst), dict(trim, start=start, end=end))
            self._busy(False)
            self.status.set("Clip %d cut again: %s to %s. Press Watch to see it." % (rank, clock(start), clock(end)))
        elif kind == "suggest_job":
            self.data = value
            _, _, _, notes, sug = value
            self.show(sug)
            # The best five that don't overlap are ticked to start with; flashing ones are left for the user to tick.
            self.ticked = {c["rank"] for c in core.pick_best([c for c in sug if not c["sig"]["flashing"]], 5)}
            self.refresh_ticks()
            self.tree.selection_set(self.tree.get_children()[0])
            self.tree.focus(self.tree.get_children()[0])
            self._busy(False)
            log("%d suggestions, %d ticked" % (len(sug), len(self.ticked)))
            self.status.set(" ".join(["%d suggestions, %d ticked. Nothing is saved yet: select a row and press Watch to see it, "
                                      "or press Cut ticked." % (len(sug), len(self.ticked))] + notes))
        else:
            made, skipped, out, self.saved = value
            self.saved_in = out
            for iid in self.tree.get_children():
                f = self.saved.get(int(iid))
                self.tree.set(iid, "saved", os.path.basename(f) if f else "")
            if self.saved:
                first = str(min(self.saved))
                self.tree.selection_set(first)
                self.tree.focus(first)
                self.tree.see(first)
            self._busy(False)
            text = "Made %d clip(s)%s in %s" % (made, ", left %d already there" % skipped if skipped else "", out)
            log(text)
            self.status.set(text)
            self.open_folder()

    # ---- looking at the results ----
    def on_double(self, e):
        if self.tree.identify_column(e.x) != "#1" and self.tree.identify_row(e.y):
            self.watch()

    def watch(self):
        """Play the selected row: the saved clip if there is one, otherwise that stretch of the original."""
        sel = self.tree.selection()
        if not sel or not self.data or self.busy:
            return
        c = self.data[4][int(sel[0]) - 1]
        if c["sig"]["flashing"] and not ask(self.root, "Contains flashing",
                                            "This stretch has very fast scene changes. Play it anyway?",
                                            yes="Play", no="Don't play"):
            return
        saved = self.saved.get(c["rank"])
        try:
            if saved and os.path.isfile(saved):
                cmd = fx.watch_command(saved, title="%s (Escape closes)" % os.path.basename(saved))
            else:
                cmd = fx.watch_command(self.data[0], c["start"], c["end"] - c["start"],
                                       title="Suggestion %d, not saved (Escape closes)" % c["rank"],
                                       reframe=self.reframe.get())
            self.stop_watching()
            self.player = subprocess.Popen(cmd, creationflags=fx.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, core.ClipsError) as e:
            return tell(self.root, "Clips", "It could not be played: %s" % e)
        log("watching: " + " ".join(cmd[1:]))

    # ---- changing a clip ----
    def trim_of(self, c):
        """What this row can be re-cut from, or None."""
        if self.review_only:
            return fx.read_trims(c["folder"]).get(os.path.basename(self.saved[c["rank"]]))
        src, m, cues = self.data[0], self.data[1], self.data[2]
        begin, end = c.setdefault("first_times", (c["start"], c["end"]))
        return {"src": os.path.abspath(src), "zero": max(0.0, begin - fx.SPARE),
                "last": min(m["duration"], end + fx.SPARE), "reframe": self.reframe.get(), "cues": [list(q) for q in cues]}

    def adjust(self):
        sel = self.tree.selection()
        if not sel or not self.data or self.busy:
            return
        c = self.data[4][int(sel[0]) - 1]
        trim = self.trim_of(c)
        if not trim:
            return tell(self.root, "Adjust", "No spare footage was kept for this clip. Clips made from a YouTube link from "
                        "now on, with Only fetch the clips ticked, can be adjusted.")
        got = TrimBox(self.root, c["rank"], trim, c["start"], c["end"],
                      lambda start, end: self.preview(c, trim, start, end)).wait()
        self.stop_watching()
        if not got or got == (c["start"], c["end"]):
            return
        saved = self.saved.get(c["rank"])
        if self.sending is not None and saved in self.sending:
            return tell(self.root, "Adjust", "This clip is being uploaded just now.")
        if saved and os.path.isfile(saved):
            def trim_job(rank, dst, trim, start, end):
                return (rank, dst, trim) + fx.retrim(dst, trim, start, end, cancel=self.cancel)
            self.status.set("Cutting clip %d again..." % c["rank"])
            self._start(trim_job, c["rank"], saved, trim, *got)
        else:
            self.retimed(c, *got)
            self.status.set("Clip %d changed. It is cut this way when you press Cut ticked." % c["rank"])

    def retimed(self, c, start, end):
        c["start"], c["end"] = start, end
        self.tree.set(str(c["rank"]), "start", clock(start))
        self.tree.set(str(c["rank"]), "end", clock(end))

    def preview(self, c, trim, start, end):
        src = trim["src"] if os.path.isabs(trim["src"]) else os.path.join(c["folder"], trim["src"])
        try:
            self.stop_watching()
            self.player = subprocess.Popen(
                fx.watch_command(src, start - float(trim.get("zero", 0.0)), end - start, title="Preview (Escape closes)",
                                 reframe=trim.get("reframe", "blur")),
                creationflags=fx.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, core.ClipsError) as e:
            tell(self.root, "Clips", "It could not be played: %s" % e)

    def stop_watching(self):
        if self.player and self.player.poll() is None:
            self.player.kill()

    def open_folder(self):
        try:
            os.startfile(self.saved_in)
        except OSError as e:
            tell(self.root, "Clips", "The folder could not be opened: %s" % e)

    def broke(self, kind, value, tb):
        """A fault in the window itself: written down and shown, not lost (pythonw has no console)."""
        log("fault: " + "".join(traceback.format_exception(kind, value, tb)))
        tell(self.root, "Clips", "Something went wrong: %s: %s" % (kind.__name__, value))

    # ---- the list ----
    def show(self, sug):
        self.tree.heading("tick", text="Cut")
        self.tree.column("tick", width=44, minwidth=44)
        self.ticked, self.saved = set(), {}
        self.tree.delete(*self.tree.get_children())
        for c in sug:
            self.tree.insert("", "end", iid=str(c["rank"]), values=(
                UNTICK, c["rank"], clock(c["start"]), clock(c["end"]), "%.2f" % c["score"], "", c["why"]))

    def refresh_ticks(self):
        for iid in self.tree.get_children():
            self.tree.set(iid, "tick", TICK if int(iid) in self.ticked else UNTICK)

    def on_click(self, e):
        if self.tree.identify_region(e.x, e.y) == "cell" and self.tree.identify_column(e.x) == "#1":
            self.toggle(self.tree.identify_row(e.y))

    def toggle(self, iid):
        if not iid or not self.data or self.busy:
            return
        rank = int(iid)
        if rank in self.ticked:
            self.ticked.remove(rank)
        else:
            clash = [r for r in self.data[4][rank - 1]["overlaps"] if r in self.ticked]
            if clash:
                self.status.set("Clip %d overlaps ticked clip %s. Untick that one first." % (rank, ", ".join(map(str, clash))))
                return
            self.ticked.add(rank)
        self.refresh_ticks()
        if self.review_only:
            if self.save_approved(self.data[4][rank - 1]["folder"]):
                self.status.set("%d approved." % len(self.ticked))
            self._busy(False)
        else:
            self.status.set("%d ticked." % len(self.ticked))


def work_area(root):
    """(left, top, right, bottom) of the screen without the taskbar."""
    if os.name == "nt":
        r = (ctypes.c_long * 4)()
        if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, r, 0):
            return tuple(r)
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight() - 40


def clock(t):
    h, rest = divmod(int(t), 3600)
    return ("%d:%02d:%02d" % (h, rest // 60, rest % 60)) if h else "%d:%02d" % (rest // 60, rest % 60)


def main():
    sys.modules.setdefault("clips_window", sys.modules[__name__])
    root = tk.Tk()
    if os.name == "nt":
        root.iconbitmap(default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "clips.ico"))
    ClipsWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
