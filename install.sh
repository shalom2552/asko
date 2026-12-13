#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")" && pwd)
VENV=$ROOT/.venv
CONFIG_DIR=${XDG_CONFIG_HOME:-$HOME/.config}/asko
UNIT_DIR=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
BIN_DIR=$HOME/.local/bin

extras=""
if command -v nvidia-smi >/dev/null; then
    extras="[cuda]"
fi

gtk_ok='
import sys, ctypes, ctypes.util
if sys.version_info < (3, 11):
    sys.exit(1)
ctypes.CDLL(ctypes.util.find_library("gtk4-layer-shell") or "libgtk4-layer-shell.so")
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
'
tk_ok='
import sys, tkinter
from tkinter import font
if sys.version_info < (3, 11):
    sys.exit(1)
try:
    root = tkinter.Tk()
except tkinter.TclError:
    sys.exit(0)
sys.exit(len(font.families()) < 2)
'
py=""
site=""
for candidate in python3 python3.13 python3.12 python3.11; do
    path=$(command -v "$candidate" || true)
    if [ -n "$path" ] && "$path" -c "$gtk_ok" 2>/dev/null; then
        py=$path
        site="--system-site-packages"
        break
    fi
done
if [ -z "$py" ]; then
    echo "no Python with GTK4 layer-shell found, the window will use Tk (Arch: gtk4-layer-shell python-gobject)"
    for candidate in python3.13 python3.12 python3.11 python3; do
        path=$(command -v "$candidate" || true)
        if [ -n "$path" ] && "$path" -c "$tk_ok" 2>/dev/null; then
            py=$path
            break
        fi
    done
fi
if [ -z "$py" ]; then
    echo "need Python 3.11+ with Tk (Arch: tk, Debian/Ubuntu: python3-tk, Fedora: python3-tkinter)"
    exit 1
fi

echo "creating venv in $VENV with $py"
if command -v uv >/dev/null; then
    uv venv --python "$py" --clear $site "$VENV"
    uv pip install --python "$VENV/bin/python" -e "$ROOT$extras"
else
    "$py" -m venv --clear $site "$VENV"
    "$VENV/bin/pip" install -q --upgrade pip
    "$VENV/bin/pip" install -e "$ROOT$extras"
fi

missing=0
if ! "$VENV/bin/python" -c "import sounddevice" 2>/dev/null; then
    echo "missing: PortAudio (Arch: portaudio, Debian/Ubuntu: libportaudio2, Fedora: portaudio)"
    missing=1
fi

mkdir -p "$BIN_DIR" "$CONFIG_DIR" "$UNIT_DIR"
ln -sf "$VENV/bin/asko" "$BIN_DIR/asko"

if [ ! -f "$CONFIG_DIR/config.toml" ]; then
    cp "$ROOT/config.example.toml" "$CONFIG_DIR/config.toml"
    chmod 600 "$CONFIG_DIR/config.toml"
    echo "wrote $CONFIG_DIR/config.toml"
fi

cat > "$UNIT_DIR/asko.service" <<EOF
[Unit]
Description=asko voice assistant
PartOf=graphical-session.target
After=graphical-session.target

[Service]
ExecStart="$VENV/bin/asko" run
Environment=PYTHONUNBUFFERED=1
Restart=on-failure
RestartSec=3
RestartPreventExitStatus=1

[Install]
WantedBy=graphical-session.target
EOF
systemctl --user daemon-reload 2>/dev/null || true

echo
if ! id -nG | grep -qw input; then
    echo "note: to use the built-in hotkey, add yourself to the input group and log in again:"
    echo "  sudo usermod -aG input $USER"
fi
[ "$missing" = 1 ] && echo "note: install the missing packages above before starting"
cat <<EOF
next:
  1. put your API key in $CONFIG_DIR/config.toml (llm.api_key), or run: ant auth login
  2. pick a key: asko keys, then set hotkey.key in the config
  3. start it now and at every login: systemctl --user enable --now asko
     logs: journalctl --user -u asko -f
EOF
