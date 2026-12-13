import glob
import os
import sys

from . import __version__

USAGE = """\
usage: asko [command]

  run        start the assistant (default)
  press      start recording      (for compositor key binds)
  release    stop and answer
  toggle     press or release, for binds that cannot tell press from release
  stop       cancel recording and silence the answer
  reset      forget the conversation and start a new one
  keys       print the name of each key you press, for hotkey.key
  version    print the version
"""


def use_pip_cuda_libs():
    libs = glob.glob(f"{sys.prefix}/lib/python*/site-packages/nvidia/*/lib")
    current = os.environ.get("LD_LIBRARY_PATH", "")
    if libs and libs[0] not in current:
        os.environ["LD_LIBRARY_PATH"] = ":".join(libs + ([current] if current else []))
        os.execv(sys.executable, [sys.executable, "-m", "asko", *sys.argv[1:]])


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd in ("version", "--version", "-V"):
        print(__version__)
    elif cmd in ("help", "--help", "-h"):
        print(USAGE, end="")
    elif cmd in ("press", "release", "toggle", "stop", "reset"):
        from .config import SOCKET_PATH
        from .hotkey import send

        if send(SOCKET_PATH, cmd):
            sys.exit("asko is not running")
    elif cmd == "keys":
        from .hotkey import print_keys

        print_keys()
    elif cmd == "run":
        use_pip_cuda_libs()
        from .app import run

        run()
    else:
        sys.exit(USAGE)


if __name__ == "__main__":
    main()
