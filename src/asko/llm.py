import threading
import time
from datetime import datetime

import anthropic

FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1", "claude-sonnet-5-5"}
# The plain versions. The newer ones filter results through code execution, which is slower
# and drops the citations the window shows as sources.
WEB_TOOLS = {"web_search": "web_search_20250305", "web_fetch": "web_fetch_20250910"}
MAX_RESUMES = 5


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

    def ask(self, question, cancelled, notify=lambda kind, value: None):
        """Yield the answer as text pieces. Stops early once cancelled() is true.

        notify("tool", name) fires when a web tool starts, notify("sources", urls) once the
        answer is complete and cites web pages.

        The exchange is remembered only if no newer question or reset came in meanwhile.
        A cut-off answer is remembered as far as it got, so follow-ups match what was shown.
        """
        with self.lock:
            self.turn += 1
            turn = self.turn
            now = f"<context>Current time: {datetime.now().astimezone():%A, %B %-d, %Y, %H:%M %Z}</context>"
            asked = ([] if self.expired() else list(self.messages)) + [
                {"role": "user", "content": [{"type": "text", "text": now}, {"type": "text", "text": question}]}]
        messages = list(asked)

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
        tools = [{"type": kind, "name": name, "max_uses": self.cfg["max_searches"]}
                 for name, kind in WEB_TOOLS.items() if self.cfg[name]]
        effort = f" at {self.cfg['effort']} effort" if self.cfg["effort"] else ""
        params["system"] += (
            f"\nYou are asko, a voice assistant running on {self.cfg['model']}{effort}."
            " You cannot see the screen, read files or run commands on this computer."
            f" You remember this conversation for {self.cfg['memory_minutes']} minutes after the last question."
            " Each question includes the current time in <context> tags."
        )
        if tools:
            params["tools"] = tools
            params["system"] += " When you use the web, say nothing until you have the answer."

        final = None
        said = []
        sources = []
        gap = False
        try:
            for _ in range(MAX_RESUMES + 1):
                final = None
                with self.client.beta.messages.stream(**params) as stream:
                    for event in stream:
                        if cancelled():
                            return
                        if event.type == "content_block_start" and event.content_block.type == "server_tool_use":
                            gap = bool(said)
                            notify("tool", event.content_block.name)
                        elif event.type == "text" and event.text:
                            text = event.text
                            if gap and not said[-1][-1:].isspace() and not text[:1].isspace():
                                text = " " + text
                            gap = False
                            said.append(text)
                            yield text
                    final = stream.get_final_message()
                for block in final.content:
                    for cite in (getattr(block, "citations", None) or []):
                        url = getattr(cite, "url", None)
                        if url and url not in sources:
                            sources.append(url)
                if final.stop_reason != "pause_turn":
                    break
                # The server stopped mid-search. Send the turn back as is and it carries on.
                messages.append({"role": "assistant", "content": final.content})
                if final.container:
                    params["container"] = final.container.id
            if final.stop_reason == "refusal" and not said:
                yield "Sorry, I can't help with that one."
            elif sources:
                notify("sources", sources)
        finally:
            if final is not None and final.stop_reason not in ("refusal", "pause_turn"):
                history = messages + [{"role": "assistant", "content": final.content}]
            else:
                reply = "".join(said).strip()
                history = asked + [{"role": "assistant", "content": reply}] if reply else None
            with self.lock:
                if history and turn == self.turn:
                    self.messages = history
                    self.last = time.monotonic()
