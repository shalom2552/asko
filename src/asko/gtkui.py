import ctypes
import ctypes.util
import signal
import threading
import traceback

ctypes.CDLL(ctypes.util.find_library("gtk4-layer-shell") or "libgtk4-layer-shell.so")

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango
from gi.repository import Gtk4LayerShell as LayerShell

from . import desktop
from .monitors import focused_output

CSS = """
window.asko { background: transparent; }
.panel {
  background: #15171c;
  border: 1px solid alpha(white, 0.09);
  border-radius: 14px;
  padding: 14px 16px 8px 16px;
  color: #e6e8ec;
  font-family: "FONT";
  font-size: SIZEpt;
}
.q { color: #8ab4ff; font-weight: bold; margin-top: 14px; }
.q.first { margin-top: 0; }
.a { margin-top: 4px; }
.err { color: #ff6b81; margin-top: 6px; }
.src { color: #7d838f; font-size: 0.8em; margin-top: 2px; }
.src link { color: #8ab4ff; }
.status { color: #7d838f; font-size: 0.8em; margin-left: 8px; }
.dot { min-width: 8px; min-height: 8px; border-radius: 99px; background: #4a505c; }
.dot.listening { background: #ff4d6a; }
.dot.thinking { background: #ffb347; }
.dot.answering, .dot.speaking { background: #4da3ff; }
.dot.error { background: #ff6b81; }
.dot.pulse { animation: pulse 1.2s ease-in-out infinite; }
@keyframes pulse { 50% { opacity: 0.25; } }
.bar { margin-top: 8px; }
button.icon {
  background: none; border: none; box-shadow: none; outline: none;
  min-width: 0; min-height: 0; padding: 4px; border-radius: 8px;
  color: #7d838f;
}
button.icon:hover { background: alpha(white, 0.07); color: #e6e8ec; }
button.icon.stop { color: #ff6b81; }
button.icon.done { color: #8ab4ff; }
.actions { margin-top: 2px; }
label selection { background: #33415c; color: #e6e8ec; }
"""

STATES = ("listening", "thinking", "answering", "speaking", "error")
BUSY = ("thinking", "answering", "speaking")


class Window:
    """The panel as a Wayland layer-shell surface: the compositor places it, so it lands on the right monitor.

    Every method runs on the GTK thread; other threads call post(name, *args).
    """

    def __init__(self, cfg):
        if not Gtk.init_check() or not LayerShell.is_supported():
            raise RuntimeError("the compositor has no layer-shell support")
        self.cfg = cfg
        self.actions = {}
        self.history = []
        self.state = ("done", "")
        self.hide_job = None
        self.hovering = False
        self.follow = True
        self.answer = None
        self.loop = GLib.MainLoop()

        css = Gtk.CssProvider()
        css.load_from_string(CSS.replace("FONT", cfg["font"]).replace("SIZE", str(cfg["font_size"])))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._build()

    def post(self, name, *args):
        GLib.idle_add(self._call, name, args)

    def _call(self, name, args):
        try:
            getattr(self, name)(*args)
        except Exception:
            traceback.print_exc()
        return False

    def run(self):
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self._quit_signal)
        self.loop.run()

    def _quit_signal(self):
        self.quit()
        return False

    def quit(self):
        self.loop.quit()

    def listening(self, fresh=False):
        if fresh:
            self._clear()
        else:
            self._finish_answer()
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
        text = " · ".join(f'<a href="{GLib.markup_escape_text(url)}">{GLib.markup_escape_text(site)}</a>'
                          for site, url in links)
        label = Gtk.Label(label=f"Sources: {text}", use_markup=True, css_classes=["src"], xalign=0, wrap=True,
                          wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=1, focusable=False)
        self._scroll_after(lambda: self.list.append(label))

    def asked(self, text):
        self._add("q", text)

    def append(self, text):
        last = self.history[-1] if self.history else None
        if last and last["tag"] == "a" and not last["done"]:
            last["text"] += text
            self._scroll_after(lambda: self.answer.set_text(last["text"]))
        else:
            self._add("a", text)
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
        self._add("err", message)
        self._set_state("error", "Error")
        self._schedule_hide()

    def reset(self):
        self._clear()
        self._set_state("done", "New conversation")
        self._schedule_hide()

    def hide(self):
        self._cancel_hide()
        self.win.set_visible(False)

    def _close(self):
        self.actions.get("close", self.hide)()

    def _build(self):
        cfg = self.cfg
        self.win = Gtk.Window(css_classes=["asko"], resizable=False)
        LayerShell.init_for_window(self.win)
        LayerShell.set_namespace(self.win, "asko")
        LayerShell.set_layer(self.win, LayerShell.Layer.OVERLAY)
        LayerShell.set_keyboard_mode(self.win, LayerShell.KeyboardMode.ON_DEMAND)
        pos = cfg["position"]
        edges = {LayerShell.Edge.TOP: "top" in pos, LayerShell.Edge.BOTTOM: "bottom" in pos,
                 LayerShell.Edge.LEFT: "left" in pos, LayerShell.Edge.RIGHT: "right" in pos}
        for edge, on in edges.items():
            LayerShell.set_anchor(self.win, edge, on)
            LayerShell.set_margin(self.win, edge, cfg["margin"])

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["panel"])
        panel.set_size_request(cfg["width"], -1)
        self.win.set_child(panel)

        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                         max_content_height=cfg["max_height"], vexpand=True, visible=False)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.scroll.set_child(self.list)
        panel.append(self.scroll)
        adj = self.scroll.get_vadjustment()
        adj.connect("value-changed", lambda a: setattr(self, "follow", self._at_bottom(a)))
        adj.connect("notify::upper", lambda a, _p: self.follow and a.set_value(a.get_upper() - a.get_page_size()))

        bar = Gtk.Box(css_classes=["bar"])
        self.dot = Gtk.Box(css_classes=["dot"], valign=Gtk.Align.CENTER)
        self.status = Gtk.Label(css_classes=["status"], xalign=0, hexpand=True)
        self.stop_button = self._button("media-playback-stop-symbolic", "Stop",
                                        lambda: self.actions.get("stop", lambda: None)(), "stop")
        self.new_button = self._button("list-add-symbolic", "New chat",
                                       lambda: self.actions.get("reset", lambda: None)())
        for w in (self.dot, self.status, self.stop_button, self.new_button,
                  self._button("window-close-symbolic", "Close", self._close)):
            bar.append(w)
        panel.append(bar)

        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_: self._hold())
        motion.connect("leave", lambda *_: self._release())
        self.win.add_controller(motion)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, key, _code, _mod: key == Gdk.KEY_Escape and (self._close() or True))
        self.win.add_controller(keys)
        self._set_state("done", "")

    def _button(self, icon, tip, command, *classes):
        b = Gtk.Button(icon_name=icon, tooltip_text=tip, css_classes=["icon", *classes],
                       valign=Gtk.Align.CENTER, focus_on_click=False)
        b.connect("clicked", lambda _b: command())
        return b

    def _show(self):
        self._cancel_hide()
        name = self.cfg["monitor"] or focused_output()
        monitors = Gdk.Display.get_default().get_monitors()
        target = next((m for m in monitors if m.get_connector() == name), None) if name else None
        if target is not LayerShell.get_monitor(self.win):
            LayerShell.set_monitor(self.win, target)
        self.win.set_visible(True)

    def _set_state(self, state, label):
        self.state = (state, label)
        self.dot.set_css_classes(["dot"] + ([state] if state in STATES else [])
                                 + (["pulse"] if state in ("listening", "thinking") else []))
        self.status.set_text(label)
        self.stop_button.set_visible(state in BUSY)
        self.new_button.set_visible(state in ("done", "error") and bool(self.history))

    def _clear(self):
        self.history = []
        self.answer = None
        while child := self.list.get_first_child():
            self.list.remove(child)
        self.scroll.set_visible(False)

    def _add(self, tag, text):
        entry = {"tag": tag, "text": text, "done": tag != "a"}
        classes = [tag] + ([] if self.history else ["first"])
        self.history.append(entry)
        label = Gtk.Label(label=text, css_classes=classes, xalign=0, wrap=True, selectable=True,
                          wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=1, focusable=False)
        if tag == "a":
            self.answer = label
        self.scroll.set_visible(True)
        self._scroll_after(lambda: self.list.append(label))

    def _finish_answer(self):
        last = self.history[-1] if self.history else None
        if not (last and last["tag"] == "a" and not last["done"]):
            return
        last["done"] = True
        row = Gtk.Box(css_classes=["actions"], spacing=2)
        copy = self._button("edit-copy-symbolic", "Copy", lambda: self._copy(last, copy))
        row.append(copy)
        if "replay" in self.actions:
            row.append(self._button("media-playback-start-symbolic", "Replay", lambda: self._replay(last)))
        self._scroll_after(lambda: self.list.append(row))

    def _replay(self, entry):
        if self.state[0] not in ("listening", "thinking", "answering"):
            self.actions["replay"](entry["text"])

    def _copy(self, entry, button):
        threading.Thread(target=desktop.copy, args=(entry["text"].strip(),), daemon=True).start()
        button.set_icon_name("object-select-symbolic")
        button.add_css_class("done")

        def back():
            button.set_icon_name("edit-copy-symbolic")
            button.remove_css_class("done")
            return False
        GLib.timeout_add(1200, back)

    def _scroll_after(self, change):
        self.follow = self._at_bottom(self.scroll.get_vadjustment())
        change()

    @staticmethod
    def _at_bottom(adj):
        return adj.get_value() >= adj.get_upper() - adj.get_page_size() - 2

    def _hold(self):
        self.hovering = True
        self._cancel_hide()

    def _release(self):
        self.hovering = False
        if self.state[0] in ("done", "error"):
            self._schedule_hide()

    def _schedule_hide(self):
        self._cancel_hide()
        if self.cfg["hide_after"] > 0 and not self.hovering:
            self.hide_job = GLib.timeout_add(int(self.cfg["hide_after"] * 1000), self._auto_hide)

    def _auto_hide(self):
        self.hide_job = None
        self.hide()
        return False

    def _cancel_hide(self):
        if self.hide_job:
            GLib.source_remove(self.hide_job)
            self.hide_job = None
