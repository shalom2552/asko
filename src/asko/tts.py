import queue
import re
import threading
import time
from pathlib import Path

import numpy as np
import sounddevice as sd

from .config import DATA_DIR

SENTENCE_END = re.compile(r"[.!?]+[\"')\]]*\s+|\n+")


def clean(text):
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "link", text)
    text = re.sub(r"[*_`#>|]+", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text)
    return " ".join(text.split())


class SentenceSplitter:
    """Groups streamed text into whole sentences for the voice.

    Short sentences are joined until a chunk has MIN_CHUNK characters, so the voice
    gets enough context for natural intonation and never starts mid-sentence.
    """

    MIN_CHUNK = 60

    def __init__(self):
        self.buf = ""
        self.ready = []

    def feed(self, text):
        self.buf += text
        while m := SENTENCE_END.search(self.buf):
            self._keep(self.buf[:m.end()])
            self.buf = self.buf[m.end():]
        if sum(len(s) for s in self.ready) >= self.MIN_CHUNK:
            return [self._take()]
        return []

    def flush(self):
        self._keep(self.buf)
        self.buf = ""
        return [self._take()] if self.ready else []

    def _keep(self, sentence):
        sentence = clean(sentence)
        if sentence:
            if sentence[-1] not in ".!?:;,\"')]":
                sentence += "."
            self.ready.append(sentence)

    def _take(self):
        chunk, self.ready = " ".join(self.ready), []
        return chunk


def voice_path(name, log):
    path = Path(name).expanduser()
    if path.suffix == ".onnx":
        return path
    parts = name.split("-")
    if len(parts) < 3:
        raise ValueError(f"voice {name!r} is not a piper voice name like en_US-amy-medium or a path to a .onnx file")
    locale, speaker, quality = parts[0], "-".join(parts[1:-1]), parts[-1]
    rel = f"{locale.split('_')[0]}/{locale}/{speaker}/{quality}/{name}"
    root = DATA_DIR / "voices"
    model = root / f"{rel}.onnx"
    if not model.exists() or not (root / f"{rel}.onnx.json").exists():
        from huggingface_hub import hf_hub_download

        log(f"downloading voice {name}")
        for suffix in (".onnx", ".onnx.json"):
            hf_hub_download("rhasspy/piper-voices", f"{rel}{suffix}", local_dir=root)
    return model


class Voice:
    """Speaks queued sentences in order. Drops anything whose answer is no longer current."""

    def __init__(self, cfg, is_current, log):
        from piper import PiperVoice
        from piper.config import SynthesisConfig

        self.voice = PiperVoice.load(voice_path(cfg["voice"], log))
        self.syn = SynthesisConfig(length_scale=1.0 / cfg["speed"], volume=cfg["volume"])
        self.rate = self.voice.config.sample_rate
        self.is_current = is_current
        self.log = log
        self.queue = queue.Queue()
        self.pending = 0
        self.lock = threading.Lock()
        threading.Thread(target=self._run, daemon=True).start()

    def say(self, text, gen):
        with self.lock:
            self.pending += 1
        self.queue.put((gen, text))

    def wait(self, gen):
        while self.is_current(gen) and self.pending:
            time.sleep(0.05)

    def _run(self):
        stream = None
        block = self.rate // 10
        while True:
            try:
                gen, text = self.queue.get(timeout=1.5)
            except queue.Empty:
                if stream:
                    stream.close(ignore_errors=True)
                    stream = None
                continue
            try:
                if self.is_current(gen):
                    if stream is None:
                        stream = sd.OutputStream(samplerate=self.rate, channels=1, dtype="float32")
                        stream.start()
                    for chunk in self.voice.synthesize(text, syn_config=self.syn):
                        if not self.is_current(gen):
                            break
                        data = np.ascontiguousarray(chunk.audio_float_array, dtype=np.float32)
                        for i in range(0, len(data), block):
                            if not self.is_current(gen):
                                break
                            stream.write(data[i:i + block].reshape(-1, 1))
                if stream and not self.is_current(gen):
                    stream.abort()
                    stream.close()
                    stream = None
            except Exception as e:
                self.log(f"voice error: {e}")
                if stream:
                    stream.close(ignore_errors=True)
                    stream = None
            finally:
                with self.lock:
                    self.pending -= 1
