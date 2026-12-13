import threading
import time

import anthropic

FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1", "claude-sonnet-5-5"}


class Assistant:
    def __init__(self, cfg):
        self.cfg = cfg
        self.client = anthropic.Anthropic(api_key=cfg["api_key"]) if cfg["api_key"] else anthropic.Anthropic()
        self.lock = threading.Lock()
        self.messages = []
        self.last = 0.0
        self.turn = 0

    def expired(self):
        """True when the next question starts a new conversation."""
        return not self.messages or time.monotonic() - self.last > self.cfg["memory_minutes"] * 60

    def reset(self):
        with self.lock:
            self.messages = []
            self.turn += 1

    def ask(self, question, cancelled):
        """Yield the answer as text pieces. Stops early once cancelled() is true.

        The exchange is remembered only if no newer question or reset came in meanwhile.
        A cut-off answer is remembered as far as it got, so follow-ups match what was shown.
        """
        with self.lock:
            self.turn += 1
            turn = self.turn
            messages = ([] if self.expired() else list(self.messages)) + [{"role": "user", "content": question}]

        params = {
            "model": self.cfg["model"],
            "max_tokens": self.cfg["max_tokens"],
            "system": self.cfg["system"],
            "messages": messages,
        }
        if self.cfg["effort"]:
            params["output_config"] = {"effort": self.cfg["effort"]}
        if self.cfg["model"] in FALLBACK_MODELS:
            params["betas"] = ["server-side-fallback-2026-07-01"]
            params["fallbacks"] = "default"

        final = None
        said = []
        try:
            with self.client.beta.messages.stream(**params) as stream:
                for text in stream.text_stream:
                    if cancelled():
                        return
                    said.append(text)
                    yield text
                final = stream.get_final_message()
            if final.stop_reason == "refusal" and not said:
                yield "Sorry, I can't help with that one."
        finally:
            if final is not None and final.stop_reason != "refusal":
                reply = final.content
            else:
                reply = "".join(said).strip()
            with self.lock:
                if reply and turn == self.turn:
                    self.messages = messages + [{"role": "assistant", "content": reply}]
                    self.last = time.monotonic()
