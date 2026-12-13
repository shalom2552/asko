import glob
import os
import select
import socket
import threading
import time


class EvdevHotkey(threading.Thread):
    """Watches every keyboard for one key, read straight from /dev/input. Works on any desktop."""

    def __init__(self, key_name, on_press, on_release, log):
        super().__init__(daemon=True)
        import evdev

        self.evdev = evdev
        self.code = evdev.ecodes.ecodes.get(key_name)
        if self.code is None or not key_name.startswith(("KEY_", "BTN_")):
            raise ValueError(f"unknown key {key_name!r}. Run `asko keys` to see key names")
        self.on_press = on_press
        self.on_release = on_release
        self.log = log
        self.devices = {}
        self.down = set()
        self.warned = False

    def _scan(self):
        denied = False
        for path in glob.glob("/dev/input/event*"):
            if path in self.devices:
                continue
            try:
                dev = self.evdev.InputDevice(path)
            except PermissionError:
                denied = True
                continue
            except OSError:
                continue
            if self.code in dev.capabilities().get(self.evdev.ecodes.EV_KEY, []):
                self.devices[path] = dev
            else:
                dev.close()
        if not self.devices and denied and not self.warned:
            self.warned = True
            self.log("cannot read /dev/input. Add yourself to the input group and log in again, "
                     "or use a compositor bind with `asko press` / `asko release`")

    def _drop(self, path):
        dev = self.devices.pop(path, None)
        if dev:
            try:
                dev.close()
            except OSError:
                pass
        if path in self.down:
            self.down.discard(path)
            if not self.down:
                self.on_release()

    def run(self):
        last_scan = 0.0
        while True:
            if time.monotonic() - last_scan > 3:
                self._scan()
                last_scan = time.monotonic()
            ready, _, _ = select.select(list(self.devices.values()), [], [], 1.0)
            for dev in ready:
                try:
                    events = list(dev.read())
                except OSError:
                    self._drop(dev.path)
                    continue
                for ev in events:
                    if ev.type != self.evdev.ecodes.EV_KEY or ev.code != self.code:
                        continue
                    if ev.value == 1:
                        first = not self.down
                        self.down.add(dev.path)
                        if first:
                            self.on_press()
                    elif ev.value == 0 and dev.path in self.down:
                        self.down.discard(dev.path)
                        if not self.down:
                            self.on_release()


class SocketTrigger(threading.Thread):
    """Accepts press/release/toggle/stop/reset from `asko <command>`, for compositor key binds."""

    def __init__(self, path, handlers):
        super().__init__(daemon=True)
        self.path = str(path)
        self.handlers = handlers
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        if send(path, "ping") == 0:
            raise RuntimeError("asko is already running")
        if os.path.exists(self.path):
            os.unlink(self.path)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.sock.bind(self.path)
        os.chmod(self.path, 0o600)

    def run(self):
        while True:
            handler = self.handlers.get(self.sock.recv(64).decode(errors="ignore").strip())
            if handler:
                try:
                    handler()
                except Exception as e:
                    print(f"command failed: {e}", flush=True)

    def close(self):
        try:
            os.unlink(self.path)
        except OSError:
            pass


def send(path, command):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        sock.sendto(command.encode(), str(path))
        return 0
    except OSError:
        return 1
    finally:
        sock.close()


def print_keys():
    import evdev

    devices = []
    for path in glob.glob("/dev/input/event*"):
        try:
            dev = evdev.InputDevice(path)
        except OSError:
            continue
        if evdev.ecodes.EV_KEY in dev.capabilities():
            devices.append(dev)
        else:
            dev.close()
    if not devices:
        print("no readable input devices. Add yourself to the input group and log in again.")
        return
    print("press keys to see their names, Ctrl+C to quit")
    try:
        while True:
            ready, _, _ = select.select(devices, [], [])
            for dev in ready:
                for ev in dev.read():
                    if ev.type == evdev.ecodes.EV_KEY and ev.value == 1:
                        name = evdev.ecodes.bytype[evdev.ecodes.EV_KEY].get(ev.code, ev.code)
                        print(" / ".join(name) if isinstance(name, (list, tuple)) else name, flush=True)
    except KeyboardInterrupt:
        pass
