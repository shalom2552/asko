import copy
import os
import sys
import tomllib
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "asko"
CONFIG_PATH = CONFIG_DIR / "config.toml"
DATA_DIR = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "asko"
SOCKET_PATH = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/asko-{os.getuid()}") / "asko.sock"

DEFAULT_SYSTEM = """\
You are a voice assistant. The user talks to you through a microphone. Your reply is read aloud \
by a text-to-speech voice and shown in a small window.
Answer directly in plain spoken sentences. Keep it short: one to four sentences unless the user \
asks for more detail.
Do not use markdown, lists, tables, code blocks or emoji. Write numbers and symbols the way they \
should be said.
The question is a speech transcript and can contain recognition mistakes. Infer what was meant. \
If it is too garbled to understand, say so in one sentence."""

DEFAULTS = {
    "hotkey": {
        "source": "evdev",
        "key": "KEY_INSERT",
    },
    "speech_to_text": {
        "model": "large-v3-turbo",
        "device": "auto",
        "compute_type": "int8",
        "language": "",
        "beam_size": 5,
        "min_audio": 0.3,
        "tail": 0.2,
        "max_hold": 120,
        "input_device": "",
    },
    "llm": {
        "model": "claude-opus-5-5",
        "effort": "low",
        "max_tokens": 16000,
        "memory_minutes": 5,
        "web_search": True,
        "web_fetch": True,
        "max_searches": 3,
        "api_key": "",
        "system": DEFAULT_SYSTEM,
    },
    "voice": {
        "enabled": True,
        "voice": "en_US-amy-medium",
        "speed": 1.0,
        "volume": 1.0,
    },
    "window": {
        "enabled": True,
        "position": "top-right",
        "monitor": "",
        "margin": 24,
        "width": 480,
        "max_height": 420,
        "font": "Sans",
        "font_size": 13,
        "hide_after": 20,
    },
    "feedback": {
        "beeps": True,
        "beep_volume": 0.3,
    },
}


def load():
    cfg = copy.deepcopy(DEFAULTS)
    if not CONFIG_PATH.exists():
        return cfg
    try:
        with open(CONFIG_PATH, "rb") as f:
            user = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        sys.exit(f"config error in {CONFIG_PATH}: {e}")
    for section, values in user.items():
        if section not in cfg or not isinstance(values, dict):
            print(f"config: unknown section [{section}], ignored", file=sys.stderr)
            continue
        for key, value in values.items():
            if key not in cfg[section]:
                print(f"config: unknown key {section}.{key}, ignored", file=sys.stderr)
                continue
            cfg[section][key] = value
    return cfg
