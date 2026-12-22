"""Runs the two AI programs on this computer, one at a time: speech to words, and the text model."""
import json
import os
import secrets
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request

import clips_core as core
import clips_ffmpeg as fx
from addon import state

PIECE = 90.0        # seconds of sound given to the speech model at once
CONTEXT = 16384     # tokens the text model holds at once
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))     # this computer only, never through a proxy


def program(name, engine):
    for base, _, files in os.walk(state.path_of(engine)):
        if name + ".exe" in files or name in files:
            return os.path.join(base, name + ".exe" if name + ".exe" in files else name)
    raise core.ClipsError("The AI add-on is not fully downloaded. Open AI add-on and press Download.")


def pieces(duration, silences, longest=PIECE):
    """[(start, end)] covering the whole sound, cut in the middle of a silence wherever one is near enough."""
    gaps = sorted((a + b) / 2 for a, b in silences)
    out, at = [], 0.0
    while duration - at > longest:
        near = [g for g in gaps if at + longest / 2 <= g <= at + longest]
        cut = near[-1] if near else at + longest
        out.append((at, cut))
        at = cut
    out.append((at, duration))
    return out


def parse_words(text):
    """The speech program's JSON -> [(start, end, word)]. Anything before the JSON (log lines) is passed over."""
    at = text.find('{"')
    if at < 0:
        raise core.ClipsError("The speech program gave nothing back. See the AI test for what it said.")
    try:
        got = json.JSONDecoder().raw_decode(text[at:])[0]
        return [(float(w["start"]), float(w["end"]), str(w["w"]).strip()) for w in got.get("words", [])
                if str(w["w"]).strip()]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise core.ClipsError("The speech program's answer could not be read.")


def words(path, m, cancel=None, progress=None):
    """Every spoken word of the file with its times."""
    exe, model = program("parakeet-cli", "speech engine"), state.path_of("speech model")
    ff, out, parts = fx.find_ffmpeg(), [], pieces(m["duration"], m.get("silences", []))
    with tempfile.TemporaryDirectory(prefix="clips_speech_") as work:
        wav = os.path.join(work, "piece.wav")
        for n, (a, b) in enumerate(parts):
            if progress:
                progress(n, len(parts), "Writing down the words (%d%%)" % (100 * a / m["duration"]))
            rc, _, err = fx._run([ff, "-nostdin", "-y", "-v", "error", "-ss", "%.3f" % a, "-t", "%.3f" % (b - a), "-i", path,
                                  "-vn", "-ac", "1", "-ar", "16000", wav], cancel)
            if rc != 0:
                raise core.ClipsError("The sound could not be read: %s" % err.strip()[-200:])
            rc, said, err = fx._run([exe, "transcribe", "--model", model, "--input", wav, "--json"], cancel)
            if rc != 0:
                raise core.ClipsError("The speech program stopped: %s" % err.strip()[-300:])
            out += [(a + s, a + e, w) for s, e, w in parse_words(said)]
    return out


def ask(address, key, system, user, schema, cancel=None, timeout=3600):
    """One question to the text model's local server -> the JSON object it answered with."""
    body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0.2, "max_tokens": 3000, "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {"type": "json_schema", "json_schema": {"name": "clips", "schema": schema}}}
    req = urllib.request.Request(address + "/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer " + key})
    got = []

    def send():
        try:
            with LOCAL.open(req, timeout=timeout) as r:
                got.append(json.load(r)["choices"][0]["message"]["content"])
        except Exception as e:      # handed to the waiting thread
            got.append(e)
    t = threading.Thread(target=send, daemon=True)
    t.start()
    while t.is_alive():
        t.join(0.3)
        if cancel is not None and cancel.is_set():
            raise core.ClipsError("Cancelled.")
    if isinstance(got[0], Exception):
        raise core.ClipsError("The text model did not answer: %s" % got[0])
    try:
        return json.loads(got[0])
    except (ValueError, TypeError):
        raise core.ClipsError("The text model's answer could not be read.")


class TextModel:
    """with TextModel() as model: model(system, user, schema) -> dict. The server is stopped on the way out."""

    def __init__(self, cancel=None, log=None):
        self.cancel, self.log, self.p = cancel, log, None

    def __enter__(self):
        which = state.settings()["model"]
        exe, model = program("llama-server", "text engine"), state.path_of(which)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.address, self.key = "http://127.0.0.1:%d" % port, secrets.token_hex(16)
        self.out = open(self.log or os.path.join(state.data_dir(), "text-model.log"), "wb")
        args = [exe, "-m", model, "-c", str(CONTEXT), "-np", "1", "--host", "127.0.0.1",
                "--port", str(port), "--api-key", self.key, "--no-webui", "--reasoning", "off"]
        try:
            # first with what fits on the graphics card; if the card runs out of memory, the processor alone
            self.start(args)
            if self.p.poll() is not None:
                self.out.write(b"\nThe graphics card could not take the model: no offload, processor only.\n")
                self.out.flush()
                fx._live.discard(self.p)
                self.start(args + ["--device", "none"])
            if self.p.poll() is not None:
                raise core.ClipsError("The text model did not start. Its log is in %s" % state.data_dir())
        except BaseException:
            self.__exit__()
            raise
        return self

    def start(self, args):
        """Starts the server and waits until it answers, or has stopped."""
        self.p = subprocess.Popen(args, stdout=self.out, stderr=self.out, stdin=subprocess.DEVNULL,
                                  creationflags=fx.CREATE_NO_WINDOW)
        fx._live.add(self.p)        # Cancel can cut it off like any other program
        self.wait()

    def wait(self, seconds=600):
        end = time.time() + seconds
        while time.time() < end:
            if self.cancel is not None and self.cancel.is_set():
                raise core.ClipsError("Cancelled.")
            if self.p.poll() is not None:
                return
            try:
                with LOCAL.open(self.address + "/health", timeout=5) as r:
                    if r.status == 200:
                        return
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(0.5)
        raise core.ClipsError("The text model did not start. Its log is in %s" % state.data_dir())

    def __call__(self, system, user, schema):
        return ask(self.address, self.key, system, user, schema, self.cancel)

    def __exit__(self, *a):
        if self.p is not None:
            if self.p.poll() is None:
                self.p.kill()
            self.p.wait()
            fx._live.discard(self.p)
            self.out.close()
