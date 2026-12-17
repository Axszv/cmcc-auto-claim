"""Attach Redroid App and inject LoginDataBridge login state via Frida."""

import pathlib
import sys
import time

import frida

PKG = "com.greenpoint.android.mc10086.activity"
SCRIPT = pathlib.Path("scripts/inject_login.bundle.js").read_text(encoding="utf-8")


def on_message(message, data):
    print(message, flush=True)


def main():
    device = frida.get_usb_device(timeout=20)
    pid = int(sys.argv[1]) if len(sys.argv) > 1 else device.get_process(PKG).pid
    print("[inject-runner] attach", pid, flush=True)
    session = device.attach(pid)
    script = session.create_script(SCRIPT)
    script.on("message", on_message)
    script.load()
    time.sleep(6)
    session.detach()


if __name__ == "__main__":
    main()
