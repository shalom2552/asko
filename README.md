# asko

Hold a key, ask out loud, let go. The answer is spoken and shown in a small window in the corner.

<p align="center"><img src="docs/screenshot.png" alt="asko answering two questions" width="480"></p>

## How it works

- Speech to text runs locally with faster-whisper (GPU if there is one, CPU otherwise).
- Answers come from the Claude API, streamed.
- It searches the web when a question needs current facts.
- The voice is piper, local. It starts after the first sentence arrives.
- Follow-ups within a few minutes keep the conversation going.
- Works on any Linux desktop, Wayland or X11.

## Requirements

Needs Python 3.11+, PortAudio, Tk and a Claude API key (billed per question). On Wayland, add the GTK4 layer-shell packages for a native overlay; without them the window uses Tk.

| Distro | Packages | Wayland window |
|---|---|---|
| Arch | `portaudio tk` | `gtk4-layer-shell python-gobject` |
| Debian/Ubuntu | `libportaudio2 python3-tk python3-venv` | `gir1.2-gtk4layershell-1.0 python3-gi` |
| Fedora | `portaudio python3-tkinter` | `gtk4-layer-shell python3-gobject` |

## Install

```sh
git clone https://github.com/shalom2552/asko.git
cd asko
./install.sh
```

The installer makes a venv in the repo, links `asko` into `~/.local/bin`, copies the config and writes a systemd user service. With an NVIDIA GPU it also installs the CUDA libraries.

Then:

1. Give it an API key: set `llm.api_key` in the config, or run `ant auth login`.
2. Pick a key to hold: run `asko keys`, press it, put the name in `hotkey.key`. Default is `KEY_INSERT`.
3. Start it: `systemctl --user enable --now asko`

The first start downloads the Whisper model and the voice. Logs: `journalctl --user -u asko -f`

## The hotkey

By default asko reads the key straight from the keyboard, which needs the input group:

```sh
sudo usermod -aG input $USER   # then log out and in
```

The key still reaches the focused app. To stop that, bind it to nothing in your compositor.

Without the input group, set `hotkey.source = "none"` and bind the key yourself:

```lua
-- Hyprland
hl.bind("Insert", hl.dsp.exec_cmd("asko press"))
hl.bind("Insert", hl.dsp.exec_cmd("asko release"), { release = true })
```

If your desktop cannot bind key release, use `asko toggle`: press once to start, once to stop.

## Commands

```
asko           start the assistant
asko press     start recording
asko release   stop and answer
asko toggle    start or stop
asko stop      cancel and silence
asko reset     start a new conversation
asko keys      show key names
asko version   print the version
```

The window keeps the conversation for `llm.memory_minutes`. Answers have copy and replay icons, and the bar has stop, new chat and close. Tap the key to stop an answer, hold it to ask again.

## Config

Everything is in `~/.config/asko/config.toml`, with comments. Restart after changes: `systemctl --user restart asko`

## Notes

- With layer-shell (Hyprland, Sway, KDE, most others) the window is a GTK4 layer surface named `asko`. On X11 and GNOME it uses Tk.
- Installed the GTK packages later? Run `install.sh` again.
- Window or clipboard missing under systemd: `systemctl --user import-environment DISPLAY WAYLAND_DISPLAY`

## Uninstall

```sh
systemctl --user disable --now asko
rm ~/.config/systemd/user/asko.service ~/.local/bin/asko
rm -r ~/.config/asko ~/.local/share/asko
```

Then delete the repo folder. The Whisper model is in `~/.cache/huggingface`.

## License

MIT. Dependencies keep their own licenses; piper-tts is GPL-3.0, and each voice has its own license on its model card. Not affiliated with Anthropic. Claude is a trademark of Anthropic.\
Built with Claude Code.
