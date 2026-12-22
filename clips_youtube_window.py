"""The 'From YouTube' tab. Opened only by its button; all network work is in clips_youtube.py."""
import os
import queue
import shutil
import threading
import tkinter as tk
from tkinter import filedialog, ttk

import clips_core as core
import clips_ffmpeg as fx
import clips_signin as signin
import clips_youtube as yt
import clips_window as cw
from clips_window import TICK, UNTICK, ask, clock, log, tell

GB_PER_HOUR = {"1080p": 2, "720p": 1, "best": 6}      # rough, only for the warning before a batch
NOT_SIGNED_IN = "Not signed in"
TAB_NAMES = {"Videos": "videos", "Live streams": "streams", "Shorts": "shorts"}      # for a channel link
LOW_DISK = 10 ** 9      # a recording stops by itself before the disk is full


class YouTubePanel(ttk.Frame):
    def __init__(self, parent, done, settings=None, main=None):
        """done(video, subtitles or None) is called after each fetched video. settings() gives the main window's
        cutting choices, for cutting a whole batch. main is the main window: the clips made are listed there."""
        super().__init__(parent)
        self.main, self.pending_review, self.made_dirs, self.ready = main, False, [], 0
        self.done, self.q, self.cancel = done, queue.Queue(), threading.Event()
        self.settings, self.newest_first = settings, True
        self.busy, self.videos, self.ticked = False, [], set()
        self.recording, self.summary = None, None      # recording: the folder of the live stream being recorded
        main = ttk.Frame(self, padding=(2, 8, 2, 2))
        main.pack(fill="both", expand=True)
        main.columnconfigure(1, weight=1)
        main.rowconfigure(4, weight=1)
        self.link = tk.StringVar(self)
        self.folder = tk.StringVar(self, os.path.expanduser(os.path.join("~", "Documents", "Clips", "downloads")))
        self.quality = tk.StringVar(self, "1080p")
        ttk.Label(main, text="Link").grid(row=0, column=0, sticky="w", padx=(0, 8))
        entry = ttk.Entry(main, textvariable=self.link)
        entry.grid(row=0, column=1, sticky="ew", pady=2)
        self.tab = tk.StringVar(self, "Videos")
        tabs = ttk.Combobox(main, textvariable=self.tab, values=list(TAB_NAMES), state="readonly", width=12)
        tabs.grid(row=0, column=2, padx=(8, 0))
        tabs.bind("<<ComboboxSelected>>", lambda e: self.clear_list())
        save = ttk.Label(main, text="Save in")
        save.grid(row=1, column=0, sticky="w")
        where = ttk.Entry(main, textvariable=self.folder)
        where.grid(row=1, column=1, sticky="ew", pady=2)
        pick = ttk.Button(main, text="Choose...", command=self.choose)
        pick.grid(row=1, column=2, padx=(8, 0))
        self.extras = [save, where, pick]           # grid widgets that More options shows
        ttk.Label(main, text=yt.NOTE, style="Dim.TLabel", wraplength=900, justify="left").grid(
            row=2, column=0, columnspan=3, sticky="w", pady=6)
        who = ttk.Frame(main)
        who.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(0, 6))
        ttk.Label(who, text="Download sign-in (private videos only)").pack(side="left", padx=(0, 8))
        self.cookies, self.cookies_for = None, ""      # the sign-in made in this app's window, in memory only
        self.sign = tk.StringVar(self, NOT_SIGNED_IN)
        self.sign_box = ttk.Combobox(who, textvariable=self.sign, values=[NOT_SIGNED_IN] + list(yt.BROWSERS.values()), state="readonly", width=18)
        self.sign_box.pack(side="left")
        self.picked = threading.Event()         # set by Use this channel, which shows while the sign-in window is open
        self.use_btn = ttk.Button(who, text="Use this channel", style="Accent.TButton", command=self.use_channel)
        self.studio_btn = ttk.Button(who, text="My videos in YouTube Studio...", command=self.studio)
        self.studio_btn.pack(side="right")
        self.linking = None                     # the Event of a channel connection that is waiting on Google's page
        self.link_btn = ttk.Button(who, command=self.connect_upload)
        self.link_btn.pack(side="right", padx=(0, 8))
        self.link_label()
        self.sign_note = ttk.Label(main, text="", style="Dim.TLabel", wraplength=900, justify="left")
        self.sign_box.bind("<<ComboboxSelected>>", lambda e: self.signed())
        self.tree = ttk.Treeview(main, columns=("tick", "length", "title"), show="headings", height=4)
        for col, head, width in (("tick", "Get", 66), ("length", "Length", 80), ("title", "Video", 420)):
            self.tree.heading(col, text=head, command=self.toggle_all if col == "tick" else "")
            self.tree.column(col, width=width, stretch=col == "title", anchor="w" if col == "title" else "center")
        self.tree.grid(row=4, column=0, columnspan=3, sticky="nsew")
        self.working = ttk.Label(main, style="Working.TLabel", justify="center", anchor="center", padding=16)
        self.batch = ttk.Frame(main, padding=(0, 6, 0, 0))      # shown with a list
        self.batch.grid(row=8, column=0, columnspan=3, sticky="ew")
        self.batch.grid_remove()
        self.first, self.last, self.day_from, self.day_to = (tk.StringVar(self) for _ in range(4))
        for col, (text, var, width) in enumerate((("Numbers", self.first, 4), ("to", self.last, 4),
                                                  ("or dates", self.day_from, 11), ("to", self.day_to, 11))):
            ttk.Label(self.batch, text=text).grid(row=0, column=col * 2, sticky="w", padx=(0 if not col else 6, 4))
            ttk.Entry(self.batch, textvariable=var, width=width).grid(row=0, column=col * 2 + 1, sticky="w")
        self.pick_btn = ttk.Button(self.batch, text="Tick them", command=self.pick)
        self.pick_btn.grid(row=0, column=8, padx=(8, 0))
        cuts = ttk.Frame(self.batch)
        cuts.grid(row=1, column=0, columnspan=9, sticky="w", pady=(4, 0))
        self.auto, self.auto_n = tk.BooleanVar(self), tk.StringVar(self, "5")
        ttk.Checkbutton(cuts, text="After getting them, cut the best", variable=self.auto).pack(side="left")
        ttk.Spinbox(cuts, textvariable=self.auto_n, from_=1, to=20, width=4).pack(side="left", padx=6)
        ttk.Label(cuts, text="clips of each (dates as 2026-11-30)").pack(side="left")
        self.tree.bind("<Button-1>", self.on_click)
        foot = ttk.Frame(main, padding=(0, 8, 0, 0))
        foot.grid(row=5, column=0, columnspan=3, sticky="ew")
        self.get_btn = ttk.Button(foot, text="Get", style="Accent.TButton", command=self.go)
        self.get_btn.pack(side="left")
        self.cancel_btn = ttk.Button(foot, text="Cancel", command=self.cancel_now, state="disabled")
        self.cancel_btn.pack(side="left", padx=8)
        self.sofar_btn = ttk.Button(foot, text="Use what's recorded so far", command=self.so_far)
        extra = self.foot_extra = ttk.Frame(foot)
        ttk.Label(extra, text="Quality").pack(side="left", padx=(12, 6))
        ttk.Combobox(extra, textvariable=self.quality, values=list(yt.QUALITY), state="readonly", width=7).pack(side="left")
        self.update_btn = ttk.Button(extra, text="Update yt-dlp", command=lambda: self.start(self.update_job))
        self.update_btn.pack(side="left", padx=(12, 0))
        self.status = tk.StringVar(self, "Paste a video, playlist or channel link, then press Get.")
        ttk.Label(main, textvariable=self.status, style="Status.TLabel", wraplength=900, justify="left").grid(
            row=6, column=0, columnspan=3, sticky="w", pady=(6, 0))
        just = ttk.Frame(main, padding=(0, 6, 0, 0))
        just.grid(row=9, column=0, columnspan=3, sticky="w")
        self.only, self.only_n = tk.BooleanVar(self, True), tk.StringVar(self, "5")
        ttk.Checkbutton(just, text="Only fetch the clips, not the whole video: the best", variable=self.only).pack(side="left")
        ttk.Spinbox(just, textvariable=self.only_n, from_=1, to=20, width=4).pack(side="left", padx=6)
        ttk.Label(just, text="of each").pack(side="left")
        self.review = tk.BooleanVar(self, True)
        review = ttk.Checkbutton(main, text="List the clips as they are made, to watch and approve",
                                 variable=self.review)
        review.grid(row=10, column=0, columnspan=3, sticky="w", pady=(2, 0))
        self.extras.append(review)
        self.set_more(False)
        entry.bind("<Return>", lambda e: self.go())
        entry.bind("<KeyRelease>", lambda e: e.keysym != "Return" and self.clear_list())
        entry.focus_set()
        self.after(150, self.poll)

    def set_more(self, more):
        for widget in self.extras:
            widget.grid() if more else widget.grid_remove()
        if more:
            self.foot_extra.pack(side="left")
        else:
            self.foot_extra.pack_forget()

    def signed_job(self, browser, keep, work, *args):
        """Run work(cookie file, *args). Signed in: open the sign-in window first; keep the sign-in only when keep
        is set (a list was read and its videos are fetched next), otherwise forget it."""
        if not browser:
            return work("", *args)
        try:
            if not self.cookies or self.cookies_for != browser:
                self.cookies = None
                self.q.put(("step", "Sign in to YouTube in the %s window that just opened." % yt.BROWSERS[browser]))
                self.picked.clear()
                self.cookies, self.cookies_for = signin.sign_in(
                    browser, self.cancel, done=self.picked, signed=lambda: self.q.put(("signed", None))), browser
                self.q.put(("step", "Signed in. Working..."))
            with signin.cookie_file(self.cookies) as path:
                return work(path, *args)
        except BaseException:
            keep = False
            raise
        finally:
            if not keep:
                self.cookies = None

    def link_label(self):
        """The upload connection button says whether the channel is connected."""
        import clips_upload
        self.link_btn.configure(text="YouTube connected for uploads (change)" if clips_upload.kept()
                                else "Connect YouTube for uploads...", state="normal")

    def connect_upload(self):
        """Connect the channel for uploading now, while choosing what to download (it works in the background)."""
        import clips_upload
        if self.linking is not None:
            return
        kept = clips_upload.kept()
        client = {k: kept[k] for k in ("client_id", "client_secret")} if kept else self.main.ask_client()
        if not client:
            return
        self.linking = cancel = threading.Event()
        self.link_btn.configure(text="Waiting for Google's page...", state="disabled")

        def run():
            try:
                clips_upload.keep(clips_upload.connect(client, cancel))
                self.q.put(("linked", None))
            except core.ClipsError as e:
                self.q.put(("linkfail", str(e)))
            except Exception as e:
                log("connect: %r" % (e,))
                self.q.put(("linkfail", "The channel could not be connected."))
        threading.Thread(target=run, daemon=True).start()

    def use_channel(self):
        self.picked.set()
        self.use_btn.pack_forget()

    def studio(self):
        """No link needed: sign in to YouTube Studio and download a video there."""
        if self.busy:
            return
        folder = self.folder.get().strip()
        if not folder:
            return tell(self, "YouTube", "Choose a folder to save into.")
        browser = self.browser() or next((b for b in signin.BROWSERS if signin.find(b)), "chrome")
        if not ask(self, "My videos in YouTube Studio",
                   "A separate %s window opens. Sign in, choose Content on the left, then a video's three dots and "
                   "Download. The window closes by itself and the video is filled in here. YouTube decides the quality "
                   "of this download (often 720p)." % signin.BROWSERS[browser], yes="Open"):
            return
        self.start(self.studio_job, browser, folder)

    def studio_job(self, browser, folder):
        self.q.put(("step", "Waiting for you to download a video in the %s window." % signin.BROWSERS[browser]))
        video = signin.studio(browser, folder, self.cancel)
        log("from Studio: " + video)
        self.q.put(("one", (video, None)))
        return 1, folder, []

    def browser(self):
        return next((k for k, v in yt.BROWSERS.items() if v == self.sign.get()), "")

    def signed(self):
        self.cookies = None
        if self.browser():
            self.sign_note.configure(text=yt.SIGNIN_NOTE)
            self.sign_note.grid(row=7, column=0, columnspan=3, sticky="w", pady=(6, 0))
        else:
            self.sign_note.grid_remove()

    def choose(self):
        p = filedialog.askdirectory(parent=self, mustexist=False)
        if p:
            self.folder.set(os.path.normpath(p))

    def clear_list(self):
        if self.videos and not self.busy:
            self.cookies = None
            self.videos, self.ticked = [], set()
            self.tree.delete(*self.tree.get_children())
            self.batch.grid_remove()
            self.head()

    def head(self):
        """The Get heading is a tick box for the whole list: filled when every video is ticked."""
        every = bool(self.videos) and len(self.ticked) == len(self.videos)
        self.tree.heading("tick", text=(TICK if every else UNTICK) + " Get")

    def toggle_all(self):
        if self.busy or not self.videos:
            return
        self.ticked = set() if len(self.ticked) == len(self.videos) else set(range(len(self.videos)))
        for i in range(len(self.videos)):
            self.tree.set(str(i), "tick", TICK if i in self.ticked else UNTICK)
        self.head()
        self.status.set("%d ticked." % len(self.ticked))

    def on_click(self, e):
        iid = self.tree.identify_row(e.y)
        if iid and not self.busy and self.tree.identify_column(e.x) == "#1":
            self.ticked ^= {int(iid)}
            self.tree.set(iid, "tick", TICK if int(iid) in self.ticked else UNTICK)
            self.head()
            self.status.set("%d ticked." % len(self.ticked))

    def go(self):
        if self.busy:
            return
        folder, quality = self.folder.get().strip(), self.quality.get()
        if not folder:
            return tell(self, "YouTube", "Choose a folder to save into.")
        only = None
        if self.only.get() and not (not self.videos and self.is_list()):
            only = self.cutting(self.only_n)
            if only is None:
                return
        if self.videos:
            picks = [self.videos[i] for i in sorted(self.ticked)]
            if not picks:
                return tell(self, "YouTube", "Tick the videos you want first.")
            if len(picks) > 1 and self.browser():
                return tell(self, "YouTube", "While signed in, get one video at a time, so your account is not flagged.")
            if only:
                return self.start(self.only_job, [v["url"] for v in picks], folder, quality, self.browser(), only)
            auto = None
            if self.auto.get():
                auto = self.cutting(self.auto_n)
                if auto is None:
                    return
            hours = sum(v["seconds"] for v in picks) / 3600.0
            if len(picks) > 1 and not ask(self, "Get several videos",
                                          "Get %d videos, about %.1f hours in all? At %s that is roughly %.0f GB."
                                          % (len(picks), hours, quality, hours * GB_PER_HOUR[quality]), yes="Get them"):
                return
            return self.start(self.fetch_job, [v["url"] for v in picks], folder, quality, self.browser(), auto)
        try:
            kind, address = yt.parse(self.link.get(), TAB_NAMES[self.tab.get()])
        except core.ClipsError as e:
            return tell(self, "YouTube", str(e))
        if kind == "list":
            self.newest_first = "/playlist?" not in address
            self.start(self.list_job, address, self.browser())
        elif only:
            self.start(self.only_job, [address], folder, quality, self.browser(), only)
        else:
            self.start(self.single_job, address, folder, quality, self.browser())

    def is_list(self):
        try:
            return yt.parse(self.link.get())[0] == "list"
        except core.ClipsError:
            return False

    def cutting(self, box):
        """The cutting choices for clips made without a look first, or None after saying what is wrong."""
        try:
            count = int(box.get())
            if not 1 <= count <= 50 or not self.settings:
                raise ValueError
            return dict(self.settings(), n=count)
        except core.ClipsError as e:
            tell(self, "YouTube", str(e))
        except ValueError:
            tell(self, "YouTube", "Choose how many clips (1 to 50), and check the lengths and weights in the main window.")

    def only_job(self, addresses, folder, quality, browser, choices):
        return self.signed_job(browser, False, self.only_clips, addresses, folder, quality, choices)

    def only_clips(self, cookies, addresses, folder, quality, choices):
        clips, total, failed, where = 0, 0.0, [], folder
        self.made_dirs = []
        for n, address in enumerate(addresses, 1):
            head = "Video %d of %d: " % (n, len(addresses)) if len(addresses) > 1 else ""
            try:        # one bad video does not stop the rest
                made, where, mb = yt.clips_only(address, folder, quality, cancel=self.cancel, cookies=cookies,
                                                progress=lambda done, of, what: self.q.put(("step", head + what)), **choices)
                clips += len(made)
                self.made_dirs.append(where)
                total += mb
                log("clips from the link: %d in %s, %.0f MB fetched" % (len(made), where, mb))
                self.q.put(("made", where))
            except (core.ClipsError, OSError) as e:
                if len(addresses) == 1 or self.cancel.is_set():
                    raise
                failed.append(n)
                log("video %d: %s" % (n, e))
        if not clips:
            raise core.ClipsError("No clips were made. See the log.")
        return clips, total, os.path.dirname(where) if len(addresses) > 1 else where, failed

    # ---- jobs (run off the window's thread; results come back through the queue) ----
    def start(self, job, *args):
        if self.busy:
            return
        self.cancel.clear()
        self.ready = 0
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

    def pick(self):
        if not self.busy and self.videos:
            asked = [v.get() for v in (self.first, self.last, self.day_from, self.day_to)]
            self.start(self.pick_job, list(self.videos), asked, self.newest_first)

    def pick_job(self, videos, asked, newest_first):
        looked = []

        def day_of(video):
            looked.append(1)
            self.q.put(("step", "Checking dates (%d looked up)..." % len(looked)))
            return yt.video_day(video["url"], self.cancel)
        return core.choose_videos(videos, *asked, day_of=day_of, newest_first=newest_first)

    def list_job(self, address, browser):
        return self.signed_job(browser, True, lambda cookies: yt.listing(address, self.cancel, cookies))

    def single_job(self, address, folder, quality, browser):
        return self.signed_job(browser, False, self.one_video, address, folder, quality)

    def one_video(self, cookies, address, folder, quality):
        """A finished video is fetched; a stream that is live now is recorded until Stop."""
        status = yt.live_status(address, self.cancel, cookies)
        if status == "is_upcoming":
            raise core.ClipsError("That stream has not started yet.")
        if status != "is_live":
            return self.fetch_all(cookies, [address], folder, quality)
        work = yt.live_folder(folder, address)
        self.q.put(("recording", work))
        video, warnings = yt.record(address, work, self.cancel, cookies=cookies)
        log("recorded: " + video)
        self.q.put(("one", (video, None)))
        return 1, folder, warnings

    def fetch_job(self, addresses, folder, quality, browser="", auto=None):
        return self.signed_job(browser, False, self.fetch_all, addresses, folder, quality, auto)

    def fetch_all(self, cookies, addresses, folder, quality, auto=None):
        warnings, failed, got, clips = [], [], 0, 0
        for n, address in enumerate(addresses, 1):
            head = "Video %d of %d: " % (n, len(addresses)) if len(addresses) > 1 else ""
            try:        # in a batch, one bad video does not stop the rest
                video, subs, problems = yt.fetch(address, folder, quality, self.cancel,
                                                 lambda text: self.q.put(("step", head + text)), cookies)
                warnings += problems
                log("fetched: " + video)
                self.q.put(("one", (video, subs)))
                got += 1
                if auto:
                    out = os.path.join(folder, "clips", os.path.splitext(os.path.basename(video))[0])
                    made, _ = fx.auto_clips(video, subs, out, cancel=self.cancel,
                                            progress=lambda *a: self.q.put(("step", head + a[2])), **auto)
                    clips += len(made)
                    if made:
                        self.q.put(("made", out))
            except (core.ClipsError, OSError) as e:
                if len(addresses) == 1 or self.cancel.is_set():
                    raise
                failed.append(n)
                warnings.append("video %d: %s" % (n, e))
        if not got:
            raise core.ClipsError(warnings[-1])
        self.q.put(("batch", (clips if auto else None, failed)))
        return got, folder, warnings

    def so_far(self):
        """A copy of what is recorded, to cut clips from while the recording goes on."""
        work = self.recording
        if not work:
            return
        self.sofar_btn.configure(state="disabled")

        def run():
            try:
                self.q.put(("snap", yt.join_parts(work, "so far")))
            except core.ClipsError as e:
                self.q.put(("snapfail", str(e)))
            except OSError as e:
                self.q.put(("snapfail", "The recording could not be read just now: %s" % e))
        threading.Thread(target=run, daemon=True).start()

    def update_job(self):
        return yt.update()

    def cancel_now(self):
        """Cancel, and if the job does not stop, cut off its programs, and then stop waiting for it."""
        self.cancel.set()
        self.after(int(cw.FORCE_AFTER * 1000), self.force_stop)

    def force_stop(self):
        if self.busy and self.cancel.is_set():
            log("Cancel: the job did not stop, cutting off its programs")
            cw.stop_programs()
            self.after(int(cw.ABANDON_AFTER * 1000), self.abandon)

    def abandon(self):
        if self.busy and self.cancel.is_set() and not self.recording:
            log("Cancel: the job still did not answer; the window stopped waiting for it")
            self.set_busy(False)
            self.status.set("Stopped. The job did not answer to Cancel, so it was cut off.")

    def set_busy(self, busy):
        self.busy = busy
        self.get_btn.configure(state="disabled" if busy else "normal")
        self.update_btn.configure(state="disabled" if busy else "normal")
        self.cancel_btn.configure(state="normal" if busy else "disabled")
        self.sign_box.configure(state="disabled" if busy else "readonly")
        self.studio_btn.configure(state="disabled" if busy else "normal")
        self.pick_btn.configure(state="disabled" if busy else "normal")
        if busy:
            self.working.place(in_=self.tree, relx=0.5, rely=0.5, anchor="center")
        else:
            self.working.place_forget()
            self.use_btn.pack_forget()
        if not busy:
            self.recording = None
            self.cancel_btn.configure(text="Cancel")
            self.sofar_btn.pack_forget()

    def poll(self):
        while not self.q.empty():
            what, value = self.q.get()
            if what == "step":
                self.status.set(value)
            elif what == "linked":
                self.linking = None
                self.link_label()
            elif what == "linkfail":
                self.linking = None
                self.link_label()
                tell(self, "YouTube", value)
            elif what == "signed":
                if self.busy and not self.picked.is_set():
                    self.use_btn.pack(side="left", padx=(8, 0))
                    self.status.set("Signed in. If you have more than one channel, switch to the one you want in that "
                                    "window, then press Use this channel.")
            elif what == "one":
                self.done(*value)
            elif what == "made":
                if self.review.get() and self.main is not None:
                    self.main.add_clips(value)
                    self.ready = len(self.main.saved)
            elif what == "batch":
                self.summary = value
            elif what == "recording":
                self.recording = value
                self.cancel_btn.configure(text="Stop recording")
                self.sofar_btn.configure(state="normal")
                self.sofar_btn.pack(side="left")
            elif what == "snap":
                self.sofar_btn.configure(state="normal")
                self.done(value, None)
                log("so far: " + value)
            elif what == "snapfail":
                self.sofar_btn.configure(state="normal")
                tell(self, "YouTube", value)
            else:
                self.set_busy(False)
                self.finished(what, value)
                if self.pending_review:
                    self.pending_review = False
                    self.main.review(self.made_dirs)
        if self.busy:
            ready = ("\n\n%d clips are ready to watch and approve, under A video on this computer." % self.ready
                     if self.ready else "")
            self.working.configure(text=self.status.get() + ready + "\n\nCancel stops it.")
        if self.recording:
            try:
                mb = yt.size_of(self.recording) // 1000000
                if shutil.disk_usage(self.recording).free < LOW_DISK and not self.cancel.is_set():
                    log("recording stopped: disk nearly full")
                    self.cancel.set()
                self.status.set("Saving the recording..." if self.cancel.is_set() else
                                "LIVE, still recording: %d MB so far. Stop recording ends it and keeps it." % mb)
            except OSError:
                pass
        self.after(150, self.poll)

    def finished(self, what, value):
        if what == "error":
            self.status.set(value)
            log(value)
            if value != "Cancelled.":
                tell(self, "YouTube", value)
        elif what == "update_job":
            self.status.set("yt-dlp updated." if value else "yt-dlp is already the latest.")
        elif what == "only_job":
            clips, mb, where, failed = value
            text = "Made %d clips in %s, fetching %d MB instead of the whole video." % (clips, where, mb)
            if failed:
                text += " These did not work: number %s. See the log." % ", ".join(map(str, failed))
            self.status.set(text)
            if self.review.get() and self.main is not None and self.made_dirs:
                self.pending_review = True       # the main window lists them, so no folder pops open
            else:
                try:
                    os.startfile(where)
                except OSError:
                    pass
        elif what == "pick_job":
            self.ticked = set(value)
            for i in range(len(self.videos)):
                self.tree.set(str(i), "tick", TICK if i in self.ticked else UNTICK)
            self.tree.see(str(value[0]))
            self.head()
            self.status.set("%d ticked. Press Get." % len(value))
        elif what == "list_job":
            self.videos, self.ticked = value, set()
            self.tree.delete(*self.tree.get_children())
            for i, v in enumerate(value):
                self.tree.insert("", "end", iid=str(i), values=(UNTICK, clock(v["seconds"]), v["title"]))
            self.batch.grid()
            self.head()
            self.status.set("%d videos, newest first. Tick the ones you want (the box at the top of Get ticks them all), "
                            "or choose them by number or date below, then press Get." % len(value))
        else:
            count, folder, warnings = value
            for w in warnings:
                log(w)
            text = "Saved %d video%s in %s. The last one is filled in under A video on this computer." % (
                count, "" if count == 1 else "s", folder)
            clips, failed = self.summary or (None, [])
            self.summary = None
            if clips is not None:
                text += " Cut %d clips, in the clips folder there." % clips
            if failed:
                text += " These did not work: number %s. See the log." % ", ".join(map(str, failed))
            self.status.set(text)
            if clips is None and count == 1 and self.main is not None:
                self.main.show_main_tab()       # one video fetched: on to choosing its clips

    def reset(self):
        """Back to an empty panel (nothing running)."""
        if not self.busy:
            self.link.set("")
            self.clear_list()
            self.status.set("Paste a video, playlist or channel link, then press Get.")
