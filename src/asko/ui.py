import os
import queue
import threading
import traceback
import webbrowser

from . import desktop, icons
from .monitors import monitor_area

BG = "#15171c"
OUTLINE = "#2b2f38"
FG = "#e6e8ec"
DIM = "#7d838f"
ACCENT = "#8ab4ff"
ERROR = "#ff6b81"
SELECT = "#33415c"
HOVER = "#262a32"
DOT = {"listening": "#ff4d6a", "thinking": "#ffb347", "answering": "#4da3ff", "speaking": "#4da3ff",
       "done": "#4a505c", "error": ERROR}
BUSY = ("thinking", "answering", "speaking")


class Window:
    """Small always-on-top panel in a corner of the active monitor, showing the current conversation.

    Every method runs on the Tk thread; other threads call post(name, *args).
    The conversation lives in self.history, so closing the panel loses nothing.
    actions holds the app's "replay" and "stop" callbacks for the buttons.
    """

    def __init__(self, cfg):
        import tkinter as tk
        from tkinter import font as tkfont

        self.tk = tk
        self.cfg = cfg
        self.actions = {}
        self.calls = queue.Queue()
        self.hide_job = None
        self.pulse_job = None
        self.panel = None
        self.area = None
        self.history = []
        self.links = 0
        self.state = ("done", "")
        self.hovering = False
        os.environ.setdefault("XCURSOR_SIZE", "24")
        self.root = tk.Tk(className="asko")
        self.root.withdraw()
        family, size = cfg["font"], cfg["font_size"]
        self.font = (family, size)
        self.small = (family, max(size - 3, 8))
        self.images = {}
        self.icon_size = round(size * 1.4)
        self.linespace = tkfont.Font(font=self.font).metrics("linespace")
        self.max_lines = max(3, cfg["max_height"] // self.linespace)
        self.root.after(30, self._poll)

    def post(self, name, *args):
        self.calls.put((name, args))

    def run(self):
        self.root.mainloop()

    def _poll(self):
        while not self.calls.empty():
            name, args = self.calls.get()
            try:
                getattr(self, name)(*args)
            except Exception:
                traceback.print_exc()
        self.root.after(30, self._poll)

    def quit(self):
        self.root.destroy()

    def listening(self, fresh=False):
        if fresh:
            self.history = []
            if self.panel:
                self.hide()
        else:
            self._finish_answer()
            if self.panel and monitor_area(self.root, self.cfg["monitor"]) != self.area:
                self.hide()
        self._show()
        self._set_state("listening", "Listening")

    def thinking(self):
        self._set_state("thinking", "Thinking")

    def busy(self, label):
        """Still working on the answer, with a label saying on what."""
        self._set_state("thinking", label)

    def speaking(self):
        self._set_state("speaking", "Speaking")

    def sources(self, links):
        self._finish_answer()
        self._add({"tag": "src", "links": links})

    def asked(self, text):
        self._add({"tag": "q", "text": text})

    def append(self, text):
        last = self.history[-1] if self.history else None
        if last and last["tag"] == "a" and not last["done"]:
            last["text"] += text
            if self.panel:
                self._insert(text, "a")
        else:
            self._add({"tag": "a", "text": text, "done": False})
        if self.state[0] != "answering":
            self._set_state("answering", "Answering")

    def done(self):
        self._finish_answer()
        self._set_state("done", "")
        self._schedule_hide()

    def cancelled(self):
        if self.history:
            self.done()
        else:
            self.hide()

    def error(self, message):
        self._show()
        self._finish_answer()
        self._add({"tag": "err", "text": message})
        self._set_state("error", "Error")
        self._schedule_hide()

    def reset(self):
        self.history = []
        if not self.panel:
            return
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
        self._fit()
        self._set_state("done", "New conversation")
        self._schedule_hide()

    def hide(self):
        self._cancel_hide()
        self._stop_pulse()
        self.hovering = False
        if self.panel:
            self.panel.destroy()
            self.panel = None

    def _close(self):
        self.actions.get("close", self.hide)()

    def _show(self):
        self._cancel_hide()
        if self.panel:
            return
        tk, cfg = self.tk, self.cfg
        family, size = self.font
        self.area = monitor_area(self.root, cfg["monitor"])
        self.panel = tk.Toplevel(self.root, class_="Asko", bg=OUTLINE)
        self.panel.withdraw()
        self.panel.overrideredirect(True)
        self.panel.attributes("-topmost", True)
        self.panel.bind("<Enter>", lambda _e: self._hold())
        self.panel.bind("<Leave>", lambda _e: self._leave())
        frame = tk.Frame(self.panel, bg=BG, padx=16, pady=12)
        frame.pack(fill="both", expand=True, padx=1, pady=1)

        bar = tk.Frame(frame, bg=BG)
        bar.pack(side="bottom", fill="x")
        self.dot = tk.Label(bar, text="●", bg=BG, fg=DIM, font=self.small)
        self.dot.pack(side="left")
        self.status = tk.Label(bar, bg=BG, fg=DIM, font=self.small, anchor="w")
        self.status.pack(side="left", padx=(6, 0))
        self._button(bar, "close", "Close", self._close).pack(side="right")
        self.stop_button = self._button(bar, "stop", "Stop", lambda: self.actions.get("stop", lambda: None)(), fg=ERROR)
        self.new_button = self._button(bar, "new", "New chat", lambda: self.actions.get("reset", lambda: None)())

        self.text = tk.Text(frame, bg=BG, fg=FG, font=self.font, wrap="word", width=1, height=1,
                            relief="flat", borderwidth=0, highlightthickness=0, padx=0, pady=0,
                            cursor="xterm", selectbackground=SELECT, selectforeground=FG,
                            inactiveselectbackground=SELECT, spacing2=2)
        self.text.tag_configure("q", foreground=ACCENT, font=(family, size, "bold"), spacing1=14, spacing3=4)
        self.text.tag_configure("first", spacing1=0)
        self.text.tag_configure("a", spacing3=2)
        self.text.tag_configure("err", foreground=ERROR, spacing1=6)
        self.text.tag_configure("src", foreground=DIM, font=self.small)
        self.text.tag_configure("link", foreground=ACCENT)
        self.text.tag_bind("link", "<Enter>", lambda _e: self.text.configure(cursor="hand2"))
        self.text.tag_bind("link", "<Leave>", lambda _e: self.text.configure(cursor="xterm"))
        self.text.tag_raise("first")
        self.text.configure(state="disabled")
        for entry in self.history:
            self._render(entry, fit=False)

        self._fit()
        self.panel.deiconify()
        self.panel.lift()
        self.root.after(50, lambda: self.panel and self._fit())

    def _image(self, kind, color, bg):
        key = (kind, color, bg)
        if key not in self.images:
            self.images[key] = icons.image(self.tk, kind, color, bg, self.icon_size)
        return self.images[key]

    def _button(self, parent, kind, tip, command, fg=DIM):
        b = self.tk.Label(parent, bg=BG, padx=4, pady=3, cursor="hand2")
        b.hover = False
        b.bind("<Button-1>", lambda _e: command())
        b.bind("<Enter>", lambda _e: self._look(b, hover=True))
        b.bind("<Leave>", lambda _e: self._look(b, hover=False))
        self._look(b, kind, tip, fg)
        return b

    def _look(self, b, kind=None, tip=None, fg=None, hover=None):
        if kind:
            b.kind, b.tip, b.fg = kind, tip, fg
        if hover is not None:
            b.hover = hover
            self._tip(tip or b.tip if hover else None)
        bg = HOVER if b.hover else BG
        b.configure(bg=bg, image=self._image(b.kind, FG if b.hover and b.fg == DIM else b.fg, bg))

    def _tip(self, text):
        if self.panel:
            self.status.configure(text=text or self.state[1])

    def _set_state(self, state, label):
        self.state = (state, label)
        if not self.panel:
            return
        self.dot.configure(fg=DOT[state])
        self.status.configure(text=label)
        self.stop_button.pack_forget()
        self.new_button.pack_forget()
        if state in BUSY:
            self.stop_button.pack(side="right", padx=(0, 4))
        elif state != "listening" and self.history:
            self.new_button.pack(side="right", padx=(0, 4))
        self._stop_pulse()
        if state in ("listening", "thinking"):
            self._pulse(True)
        self._place()

    def _pulse(self, bright):
        state = self.state[0]
        if self.panel and state in ("listening", "thinking"):
            self.dot.configure(fg=DOT[state] if bright else "#4a505c")
            self.pulse_job = self.root.after(600, self._pulse, not bright)

    def _stop_pulse(self):
        if self.pulse_job:
            self.root.after_cancel(self.pulse_job)
            self.pulse_job = None

    def _add(self, entry):
        self.history.append(entry)
        if self.panel:
            self._render(entry)

    def _finish_answer(self):
        last = self.history[-1] if self.history else None
        if last and last["tag"] == "a" and not last["done"]:
            last["done"] = True
            if self.panel:
                self._actions(last)

    def _render(self, entry, fit=True):
        if entry["tag"] == "src":
            self._insert("\nSources: ", "src", fit=False)
            for n, (site, url) in enumerate(entry["links"]):
                self.links += 1
                tag = f"link{self.links}"
                self.text.tag_bind(tag, "<Button-1>", lambda _e, url=url: webbrowser.open(url))
                self._insert(" · " if n else "", "src", fit=False)
                self._insert(site, ("src", "link", tag), fit=False)
            if fit:
                self._fit(self._at_bottom())
            return
        empty = self.text.compare("end-1c", "==", "1.0")
        tags = (entry["tag"], "first") if empty else (entry["tag"],)
        self._insert(("" if empty else "\n") + entry["text"], tags, fit=fit)
        if entry["tag"] == "a" and entry["done"]:
            self._actions(entry, fit)

    def _actions(self, entry, fit=True):
        follow = self._at_bottom()
        row = self.tk.Frame(self.text, bg=BG, pady=4, cursor="arrow")
        copy = self._button(row, "copy", "Copy", lambda: self._copy(entry, copy))
        copy.pack(side="left")
        if "replay" in self.actions:
            replay = self._button(row, "play", "Replay", lambda: self._replay(entry))
            replay.pack(side="left", padx=(4, 0))
        self.text.configure(state="normal")
        self.text.insert("end", "\n")
        self.text.window_create("end", window=row)
        self.text.configure(state="disabled")
        if fit:
            self._fit(follow)

    def _replay(self, entry):
        if self.state[0] not in ("listening", "thinking", "answering"):
            self.actions["replay"](entry["text"])

    def _copy(self, entry, button):
        threading.Thread(target=desktop.copy, args=(entry["text"].strip(),), daemon=True).start()
        self._look(button, "check", "Copied", ACCENT)
        self._tip("Copied")
        self.root.after(1200, lambda: button.winfo_exists() and self._look(button, "copy", "Copy", DIM))

    def _insert(self, text, tags, fit=True):
        follow = self._at_bottom()
        self.text.configure(state="normal")
        self.text.insert("end", text, tags)
        self.text.configure(state="disabled")
        if fit:
            self._fit(follow)

    def _at_bottom(self):
        return self.text.yview()[1] >= 0.999

    def _hold(self):
        self.hovering = True
        self._cancel_hide()

    def _leave(self):
        self.hovering = False
        self.root.after(50, self._release)

    def _release(self):
        if self.panel and not self.hovering and self.state[0] in ("done", "error"):
            self._schedule_hide()

    def _fit(self, follow=True):
        if self.text.compare("end-1c", "==", "1.0"):
            self.text.pack_forget()
        else:
            if not self.text.winfo_ismapped():
                self.text.pack(side="top", fill="both", expand=True, pady=(0, 10))
            self._place()
            self.panel.update_idletasks()
            px = self.text.count("1.0", "end", "update", "ypixels")
            px = px[0] if isinstance(px, tuple) else (px or 0)
            lines = -(-px // self.linespace)
            self.text.configure(height=min(max(lines, 1), self.max_lines))
            if follow:
                self.text.see("end")
        self._place()

    def _place(self):
        self.panel.update_idletasks()
        w, h = self.cfg["width"], self.panel.winfo_reqheight()
        ax, ay, aw, ah = self.area
        m, pos = self.cfg["margin"], self.cfg["position"]
        x = ax + ((aw - w) // 2 if pos == "center" else (m if "left" in pos else aw - w - m))
        y = ay + ((ah - h) // 2 if pos == "center" else (ah - h - m if "bottom" in pos else m))
        self.panel.geometry(f"{w}x{h}+{x}+{y}")

    def _schedule_hide(self):
        self._cancel_hide()
        if self.cfg["hide_after"] > 0 and not self.hovering:
            self.hide_job = self.root.after(int(self.cfg["hide_after"] * 1000), self.hide)

    def _cancel_hide(self):
        if self.hide_job:
            self.root.after_cancel(self.hide_job)
            self.hide_job = None


class NoWindow:
    """Stand-in when the window is turned off: answers go to a desktop notification instead."""

    def __init__(self):
        self.stopped = threading.Event()

    def post(self, name, *args):
        if name == "quit":
            self.stopped.set()

    def run(self):
        while not self.stopped.wait(0.2):
            pass
