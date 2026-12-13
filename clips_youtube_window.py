"""The 'Get from YouTube' window. Opened only by its button; all network work is in clips_youtube.py."""
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk

import clips_core as core
import clips_youtube as yt
from clips_window import BG, TICK, UNTICK, ask, clock, dark_title, log, tell

GB_PER_HOUR = {"1080p": 2, "best": 6}      # rough, only for the warning before a batch


class YouTubeWindow(tk.Toplevel):
    def __init__(self, parent, done):
        """done(video, subtitles or None) is called after each fetched video."""
        super().__init__(parent, bg=BG)
        self.done, self.q, self.cancel = done, queue.Queue(), threading.Event()
        self.busy, self.videos, self.ticked = False, [], set()
        self.title("Get from YouTube")
        self.transient(parent)
        dark_title(self)
        self.minsize(620, 420)
        main = ttk.Frame(self, padding=14)
        main.pack(fill="both", expand=True)
        main.columnconfigure(1, weight=1)
        main.rowconfigure(3, weight=1)
        self.link = tk.StringVar(self)
        self.folder = tk.StringVar(self, os.path.expanduser(os.path.join("~", "Documents", "Clips", "downloads")))
        self.quality = tk.StringVar(self, "1080p")
        ttk.Label(main, text="Link").grid(row=0, column=0, sticky="w", padx=(0, 8))
        entry = ttk.Entry(main, textvariable=self.link)
        entry.grid(row=0, column=1, sticky="ew", pady=2)
        ttk.Label(main, text="Save in").grid(row=1, column=0, sticky="w")
        ttk.Entry(main, textvariable=self.folder).grid(row=1, column=1, sticky="ew", pady=2)
        ttk.Button(main, text="Choose...", command=self.choose).grid(row=1, column=2, padx=(8, 0))
        ttk.Label(main, text=yt.NOTE, style="Dim.TLabel", wraplength=580, justify="left").grid(
            row=2, column=0, columnspan=3, sticky="w", pady=6)
        self.tree = ttk.Treeview(main, columns=("tick", "length", "title"), show="headings", height=8)
        for col, head, width in (("tick", "Get", 44), ("length", "Length", 80), ("title", "Video", 420)):
            self.tree.heading(col, text=head)
            self.tree.column(col, width=width, stretch=col == "title", anchor="w" if col == "title" else "center")
        self.tree.grid(row=3, column=0, columnspan=3, sticky="nsew")
        self.tree.bind("<Button-1>", self.on_click)
        foot = ttk.Frame(main, padding=(0, 8, 0, 0))
        foot.grid(row=4, column=0, columnspan=3, sticky="ew")
        self.get_btn = ttk.Button(foot, text="Get", style="Accent.TButton", command=self.go)
        self.get_btn.pack(side="left")
        self.cancel_btn = ttk.Button(foot, text="Cancel", command=self.cancel.set, state="disabled")
        self.cancel_btn.pack(side="left", padx=8)
        ttk.Label(foot, text="Quality").pack(side="left", padx=(12, 6))
        ttk.Combobox(foot, textvariable=self.quality, values=list(yt.QUALITY), state="readonly", width=7).pack(side="left")
        self.update_btn = ttk.Button(foot, text="Update yt-dlp", command=lambda: self.start(self.update_job))
        self.update_btn.pack(side="right")
        self.status = tk.StringVar(self, "Paste a video, playlist or channel link, then press Get.")
        ttk.Label(main, textvariable=self.status, style="Dim.TLabel", wraplength=580, justify="left").grid(
            row=5, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self.protocol("WM_DELETE_WINDOW", self.close)
        entry.bind("<Return>", lambda e: self.go())
        entry.bind("<KeyRelease>", lambda e: e.keysym != "Return" and self.clear_list())
        entry.focus_set()
        self.after(150, self.poll)

    def choose(self):
        p = filedialog.askdirectory(parent=self, mustexist=False)
        if p:
            self.folder.set(os.path.normpath(p))

    def clear_list(self):
        if self.videos and not self.busy:
            self.videos, self.ticked = [], set()
            self.tree.delete(*self.tree.get_children())

    def on_click(self, e):
        iid = self.tree.identify_row(e.y)
        if iid and not self.busy and self.tree.identify_column(e.x) == "#1":
            self.ticked ^= {int(iid)}
            self.tree.set(iid, "tick", TICK if int(iid) in self.ticked else UNTICK)
            self.status.set("%d ticked." % len(self.ticked))

    def go(self):
        if self.busy:
            return
        folder, quality = self.folder.get().strip(), self.quality.get()
        if not folder:
            return tell(self, "YouTube", "Choose a folder to save into.")
        if self.videos:
            picks = [self.videos[i] for i in sorted(self.ticked)]
            if not picks:
                return tell(self, "YouTube", "Tick the videos you want first.")
            hours = sum(v["seconds"] for v in picks) / 3600.0
            if len(picks) > 1 and not ask(self, "Get several videos",
                                          "Get %d videos, about %.1f hours in all? At %s that is roughly %.0f GB."
                                          % (len(picks), hours, quality, hours * GB_PER_HOUR[quality]), yes="Get them"):
                return
            return self.start(self.fetch_job, [v["url"] for v in picks], folder, quality)
        try:
            kind, address = yt.parse(self.link.get())
        except core.ClipsError as e:
            return tell(self, "YouTube", str(e))
        if kind == "list":
            self.start(self.list_job, address)
        else:
            self.start(self.fetch_job, [address], folder, quality)

    # ---- jobs (run off the window's thread; results come back through the queue) ----
    def start(self, job, *args):
        if self.busy:
            return
        self.cancel.clear()
        self.set_busy(True)
        self.status.set("Working...")

        def run():
            try:
                self.q.put((job.__name__, job(*args)))
            except core.ClipsError as e:
                self.q.put(("error", str(e)))
            except Exception as e:
                log("fault: %r" % e)
                self.q.put(("error", "Something went wrong: %s: %s" % (type(e).__name__, e)))
        threading.Thread(target=run, daemon=True).start()

    def list_job(self, address):
        return yt.listing(address, self.cancel)

    def fetch_job(self, addresses, folder, quality):
        warnings = []
        for n, address in enumerate(addresses, 1):
            head = "Video %d of %d: " % (n, len(addresses)) if len(addresses) > 1 else ""
            video, subs, problems = yt.fetch(address, folder, quality, self.cancel,
                                             lambda text: self.q.put(("step", head + text)))
            warnings += problems
            log("fetched: " + video)
            self.q.put(("one", (video, subs)))
        return len(addresses), folder, warnings

    def update_job(self):
        return yt.update()

    def set_busy(self, busy):
        self.busy = busy
        self.get_btn.configure(state="disabled" if busy else "normal")
        self.update_btn.configure(state="disabled" if busy else "normal")
        self.cancel_btn.configure(state="normal" if busy else "disabled")

    def poll(self):
        while not self.q.empty():
            what, value = self.q.get()
            if what == "step":
                self.status.set(value)
            elif what == "one":
                self.done(*value)
            else:
                self.set_busy(False)
                self.finished(what, value)
        self.after(150, self.poll)

    def finished(self, what, value):
        if what == "error":
            self.status.set(value)
            log(value)
            if value != "Cancelled.":
                tell(self, "YouTube", value)
        elif what == "update_job":
            self.status.set("yt-dlp updated." if value else "yt-dlp is already the latest.")
        elif what == "list_job":
            self.videos, self.ticked = value, set()
            self.tree.delete(*self.tree.get_children())
            for i, v in enumerate(value):
                self.tree.insert("", "end", iid=str(i), values=(UNTICK, clock(v["seconds"]), v["title"]))
            self.status.set("%d videos. Tick the ones you want, then press Get." % len(value))
        else:
            count, folder, warnings = value
            for w in warnings:
                log(w)
            self.status.set("Saved %d video%s in %s. The last one is filled in on the main window."
                            % (count, "" if count == 1 else "s", folder))

    def close(self):
        if self.busy:
            if not ask(self, "Still working", "Stop the download and close this window?", yes="Stop", no="Keep going"):
                return
            self.cancel.set()
        self.destroy()
