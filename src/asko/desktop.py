import os
import shutil
import subprocess


def notify(summary, body=""):
    if shutil.which("notify-send"):
        subprocess.Popen(["notify-send", "-a", "asko", summary, body[:500]],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def copy(text):
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        cmd = ["wl-copy"]
    elif shutil.which("xclip"):
        cmd = ["xclip", "-selection", "clipboard"]
    elif shutil.which("xsel"):
        cmd = ["xsel", "--clipboard", "--input"]
    else:
        return
    try:
        subprocess.run(cmd, input=text, text=True, timeout=2,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        pass

