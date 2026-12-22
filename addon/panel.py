"""The AI add-on window: the on/off switch, the model, the download and a speed test."""
import os
import platform
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

import clips_core as core
import clips_ffmpeg as fx
import clips_window as cw
from addon import choose, engine, fetch, state


def speed_report(video, cancel=None, progress=None):
    """Runs the whole job on one video and writes down how long each part took. Returns the report's path."""
    lines = ["Clips AI test, %s" % time.strftime("%Y-%m-%d %H:%M"), "Windows: %s" % platform.platform(),
             "Processor: %s" % platform.processor(), "Model: %s" % state.MODELS[state.settings()["model"]]]
    path = os.path.join(state.data_dir(), "ai-test.txt")
    try:
        t = time.time()
        m = fx.measure(video, cancel=cancel, progress=progress)
        lines.append("Video: %.0f s long; measured in %.0f s" % (m["duration"], time.time() - t))
        t = time.time()
        cues = choose.captions(engine.words(video, m, cancel=cancel, progress=progress))
        lines.append("Words written down in %.0f s" % (time.time() - t))
        t = time.time()
        found, _ = choose.choose(video, m, cues, cancel=cancel, progress=progress)
        lines.append("Clips chosen in %.0f s (%d found)" % (time.time() - t, len(found)))
        lines += [""] + ["%.0f-%.0f s  %s" % (c["start"], c["end"], c["why"]) for c in found[:8]]
    except core.ClipsError as e:
        lines.append("Stopped: %s" % e)
    try:        # which graphics card the text model used
        with open(os.path.join(state.data_dir(), "text-model.log"), encoding="utf-8", errors="replace") as f:
            said = [ln.strip() for ln in f if "vulkan" in ln.lower() or "offload" in ln.lower()]
        lines += [""] + said[:12]
    except OSError:
        pass
    os.makedirs(state.data_dir(), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


class AIBox(tk.Toplevel):
    def __init__(self, parent, changed=lambda: None):
        super().__init__(parent, bg=cw.BG)
        self.withdraw()
        self.title("AI add-on")
        self.transient(parent)
        cw.dark_title(self)
        self.changed, self.q, self.cancel, self.busy = changed, queue.Queue(), threading.Event(), False
        now = state.settings()
        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, wraplength=460, justify="left", text="AI writes captions when a video has none, chooses clips by "
                  "what is said and suggests titles. It runs only on this computer. With it off, Clips works as before.").pack(
            anchor="w")
        self.on = tk.BooleanVar(self, now["on"])
        self.on_box = ttk.Checkbutton(body, text="Use AI", variable=self.on, command=self.store)
        self.on_box.pack(anchor="w", pady=(10, 4))
        row = ttk.Frame(body)
        row.pack(anchor="w")
        ttk.Label(row, text="Model").pack(side="left", padx=(0, 8))
        self.model = tk.StringVar(self, state.MODELS[now["model"]])
        box = ttk.Combobox(row, textvariable=self.model, values=list(state.MODELS.values()), state="readonly", width=26)
        box.pack(side="left")
        box.bind("<<ComboboxSelected>>", lambda e: self.store())
        self.text = tk.StringVar(self)
        ttk.Label(body, textvariable=self.text, style="Status.TLabel", wraplength=460, justify="left").pack(anchor="w", pady=10)
        self.bar = ttk.Progressbar(body, mode="determinate", maximum=1)
        self.bar.pack(fill="x")
        foot = ttk.Frame(self, padding=(18, 0, 18, 14))
        foot.pack(fill="x")
        self.close_btn = ttk.Button(foot, text="Close", style="Accent.TButton", command=self.close)
        self.close_btn.pack(side="right")
        self.stop_btn = ttk.Button(foot, text="Cancel", command=self.cancel.set)
        self.stop_btn.pack(side="right", padx=8)
        self.get_btn = ttk.Button(foot, text="Download", command=self.download)
        self.get_btn.pack(side="left")
        self.test_btn = ttk.Button(foot, text="Test on a video...", command=self.test)
        self.test_btn.pack(side="left", padx=8)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda e: self.close())
        self.show()
        self.update_idletasks()
        self.geometry("+%d+%d" % (max(0, parent.winfo_rootx() + 80), max(0, parent.winfo_rooty() + 80)))
        self.deiconify()
        self.close_btn.focus_set()
        self.after(100, self.poll)

    def key(self):
        return next(k for k, v in state.MODELS.items() if v == self.model.get())

    def store(self):
        state.save(on=self.on.get(), model=self.key())
        self.show()
        self.changed()

    def show(self, say=None):
        left = state.missing(self.key())
        size = sum(state.FILES[n][3] for n in left) / 1e9
        self.text.set(say or ("Downloaded and ready." if not left else
                              "To download: %s, about %.1f GB. Each file is checked before it is used. Captions use "
                              "NVIDIA's Parakeet (CC-BY-4.0)." % (", ".join("text model" if n in state.MODELS else n for n in left), size)))
        self.get_btn.state(["!disabled"] if left and not self.busy else ["disabled"])
        self.test_btn.state(["!disabled"] if not left and not self.busy else ["disabled"])
        self.stop_btn.state(["!disabled"] if self.busy else ["disabled"])

    def run(self, job):
        self.busy = True
        self.cancel.clear()
        self.show("Working...")

        def work():
            try:
                self.q.put(("done", job(lambda done, of, what: self.q.put(("step", (done, of, what))))))
            except core.ClipsError as e:
                self.q.put(("fail", str(e)))
            except Exception as e:
                cw.log("AI: %r" % e)
                self.q.put(("fail", "Something went wrong: %s: %s" % (type(e).__name__, e)))
        threading.Thread(target=work, daemon=True).start()

    def download(self):
        model = self.key()
        self.run(lambda step: fetch.fetch_all(self.cancel, step, model))

    def test(self):
        video = filedialog.askopenfilename(parent=self, filetypes=[("Video", "*.mp4 *.mkv *.mov *.webm"), ("All files", "*.*")])
        if video:
            state.save(model=self.key())
            self.run(lambda step: speed_report(video, self.cancel, step))

    def poll(self):
        while not self.q.empty():
            what, value = self.q.get()
            if what == "step":
                self.bar.configure(value=value[0] / (value[1] or 1))
                self.text.set(value[2] + "...")
                continue
            self.busy = False
            self.bar.configure(value=0)
            if what == "fail":
                self.show(value)
            elif value:
                self.show("The test is written in %s. Send that file back." % value)
            else:
                self.show()
            self.changed()
        self.after(100, self.poll)

    def close(self):
        self.cancel.set()
        self.destroy()
