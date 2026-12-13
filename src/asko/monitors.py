import json
import os
import re
import subprocess

MONITOR_RE = re.compile(r"(\d+)/\d+x(\d+)/\d+([+-]\d+)([+-]\d+)\s+(\S+)\s*$")


def _run(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=1).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def x_monitors():
    """Monitor areas by output name, in X coordinates, as XWayland or Xorg report them."""
    found = {}
    for line in _run("xrandr", "--listactivemonitors").splitlines():
        m = MONITOR_RE.search(line)
        if m:
            w, h, x, y, name = m.groups()
            found[name] = (int(x), int(y), int(w), int(h))
    return found


def focused_output():
    """Name of the focused monitor, asked from the compositor when it can tell."""
    try:
        if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
            outputs = json.loads(_run("hyprctl", "monitors", "-j") or "[]")
        elif os.environ.get("SWAYSOCK"):
            outputs = json.loads(_run("swaymsg", "-t", "get_outputs", "-r") or "[]")
        else:
            return None
    except ValueError:
        return None
    return next((o.get("name") for o in outputs if o.get("focused")), None)


def monitor_area(root, name=""):
    """x, y, width, height of the monitor to show on: the named one, the focused one, or the one under the mouse."""
    monitors = x_monitors()
    if monitors:
        area = monitors.get(name) or monitors.get(focused_output())
        if area:
            return area
        px, py = root.winfo_pointerxy()
        for x, y, w, h in monitors.values():
            if x <= px < x + w and y <= py < y + h:
                return x, y, w, h
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()
