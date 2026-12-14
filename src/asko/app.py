import os
import signal
import sys
import threading
import time
from urllib.parse import urlsplit

import anthropic

from . import audio, config, desktop
from .hotkey import EvdevHotkey, SocketTrigger
from .llm import Assistant
from .stt import Transcriber
from .tts import SentenceSplitter, Voice
from .ui import NoWindow, Window


def log(message):
    print(message, flush=True)


def source_links(urls, limit=4):
    """One (site, url) per site, in the order cited."""
    links = {}
    for url in urls:
        links.setdefault(urlsplit(url).netloc.removeprefix("www."), url)
    return list(links.items())[:limit]


def input_device(value):
    value = str(value).strip()
    return int(value) if value.isdigit() else value or None


class App:
    def __init__(self, cfg, ui):
        self.cfg = cfg
        self.ui = ui
        self.lock = threading.Lock()
        self.gen = 0
        self.recording = None
        self.stt = Transcriber(cfg["speech_to_text"], log)
        self.assistant = Assistant(cfg["llm"])
        self.voice = Voice(cfg["voice"], self.is_current, log) if cfg["voice"]["enabled"] else None

    def is_current(self, gen):
        return gen == self.gen

    def press(self):
        with self.lock:
            if self.recording:
                return
            self.gen += 1
            gen = self.gen
            try:
                self.recording = audio.Recording(input_device(self.cfg["speech_to_text"]["input_device"]))
            except Exception as e:
                self.ui.post("error", f"Microphone error: {e}")
                return
        if self.cfg["feedback"]["beeps"]:
            audio.beep(True, self.cfg["feedback"]["beep_volume"])
        self.ui.post("listening", self.assistant.expired())
        timer = threading.Timer(self.cfg["speech_to_text"]["max_hold"], self._timeout, (gen,))
        timer.daemon = True
        timer.start()

    def _timeout(self, gen):
        if self.is_current(gen):
            self.release()

    def release(self):
        with self.lock:
            recording, self.recording = self.recording, None
            gen = self.gen
        if recording:
            threading.Thread(target=self._answer, args=(recording, gen), daemon=True).start()

    def toggle(self):
        if self.recording:
            self.release()
        else:
            self.press()

    def silence(self):
        """Stop the answer and the voice, but keep the window and its text."""
        with self.lock:
            if self.recording:
                return
            self.gen += 1
        self.ui.post("done")

    def replay(self, text):
        if not self.voice:
            return
        with self.lock:
            if self.recording:
                return
            self.gen += 1
            gen = self.gen
        threading.Thread(target=self._replay, args=(text, gen), daemon=True).start()

    def _replay(self, text, gen):
        splitter = SentenceSplitter()
        self.ui.post("speaking")
        for chunk in splitter.feed(text) + splitter.flush():
            self.voice.say(chunk, gen)
        self.voice.wait(gen)
        if self.is_current(gen):
            self.ui.post("done")

    def reset(self):
        """Forget the conversation and clear the window."""
        with self.lock:
            if self.recording:
                return
            self.gen += 1
        self.assistant.reset()
        self.ui.post("reset")

    def stop(self):
        with self.lock:
            recording, self.recording = self.recording, None
            self.gen += 1
        if recording:
            try:
                recording.stop()
            except Exception as e:
                log(f"microphone error: {e}")
        self.ui.post("hide")

    def _answer(self, recording, gen):
        stt = self.cfg["speech_to_text"]
        time.sleep(stt["tail"])
        try:
            samples = recording.stop()
        except Exception as e:
            return self._fail(gen, f"Microphone error: {e}")
        if self.cfg["feedback"]["beeps"]:
            audio.beep(False, self.cfg["feedback"]["beep_volume"])
        if not self.is_current(gen):
            return
        if len(samples) < stt["min_audio"] * audio.RATE:
            self.ui.post("cancelled")
            return

        self.ui.post("thinking")
        try:
            question = self.stt.transcribe(samples)
        except Exception as e:
            return self._fail(gen, f"Speech recognition failed: {e}")
        if not self.is_current(gen):
            return
        if not question:
            self.ui.post("cancelled")
            return
        log(f"Q: {question}")
        self.ui.post("asked", question)

        def notify(kind, value):
            with self.lock:
                if not self.is_current(gen):
                    return
                if kind == "tool":
                    self.ui.post("busy", "Reading the page" if value == "web_fetch" else "Searching the web")
                elif kind == "sources":
                    self.ui.post("sources", source_links(value))

        splitter = SentenceSplitter()
        reply = []
        try:
            for piece in self.assistant.ask(question, lambda: not self.is_current(gen), notify):
                with self.lock:
                    if not self.is_current(gen):
                        break
                    self.ui.post("append", piece)
                reply.append(piece)
                if self.voice:
                    for sentence in splitter.feed(piece):
                        self.voice.say(sentence, gen)
        except anthropic.AuthenticationError:
            return self._fail(gen, "The API key was rejected. Set llm.api_key in the config or ANTHROPIC_API_KEY.")
        except anthropic.RateLimitError:
            return self._fail(gen, "Rate limited by the API. Try again in a moment.")
        except anthropic.APIStatusError as e:
            return self._fail(gen, f"API error {e.status_code}: {e.message}")
        except anthropic.APIConnectionError:
            return self._fail(gen, "Cannot reach the API. Check the network.")
        except anthropic.AnthropicError as e:
            return self._fail(gen, str(e))
        except Exception as e:
            return self._fail(gen, f"Unexpected error: {e}")
        if not self.is_current(gen):
            return

        if self.voice:
            for sentence in splitter.flush():
                self.voice.say(sentence, gen)
        text = "".join(reply).strip()
        log(f"A: {text}")
        if isinstance(self.ui, NoWindow):
            desktop.notify(question, text)
        if self.voice:
            self.voice.wait(gen)
        if self.is_current(gen):
            self.ui.post("done")

    def _fail(self, gen, message):
        log(f"error: {message}")
        if not self.is_current(gen):
            return
        self.ui.post("error", message)
        if isinstance(self.ui, NoWindow):
            desktop.notify("asko", message)


def open_window(cfg):
    """The layer-shell panel on Wayland compositors that support it, else the X11 panel."""
    if os.environ.get("WAYLAND_DISPLAY"):
        try:
            from .gtkui import Window as LayerWindow

            return LayerWindow(cfg)
        except (ImportError, ValueError, RuntimeError, OSError) as e:
            log(f"layer-shell panel unavailable ({e}), using the X11 panel")
    try:
        return Window(cfg)
    except Exception as e:
        sys.exit(f"cannot open the window ({e}). Set window.enabled = false to run without it")


def run():
    cfg = config.load()
    ui = open_window(cfg["window"]) if cfg["window"]["enabled"] else NoWindow()

    app = App(cfg, ui)
    if not isinstance(ui, NoWindow):
        ui.actions = {"stop": app.silence, "reset": app.reset, "close": app.stop}
        if app.voice:
            ui.actions["replay"] = app.replay
    handlers = {"press": app.press, "release": app.release, "toggle": app.toggle, "stop": app.stop,
                "reset": app.reset, "ping": lambda: None}
    try:
        trigger = SocketTrigger(config.SOCKET_PATH, handlers)
    except RuntimeError as e:
        sys.exit(str(e))
    trigger.start()
    if cfg["hotkey"]["source"] == "evdev":
        try:
            EvdevHotkey(cfg["hotkey"]["key"], app.press, app.release, log).start()
        except ValueError as e:
            sys.exit(str(e))

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: ui.post("quit"))
    log(f"ready. Hold {cfg['hotkey']['key']} to ask" if cfg["hotkey"]["source"] == "evdev"
        else "ready. Waiting for `asko press` / `asko release`")
    try:
        ui.run()
    finally:
        trigger.close()
