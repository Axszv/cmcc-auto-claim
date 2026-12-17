"""在 Redroid 里用 Frida attach App，hook WebView/CookieManager，记录 cookie 行为。"""

import pathlib
import sys
import time

import frida

PKG = "com.greenpoint.android.mc10086.activity"
SCRIPT_PATH = pathlib.Path("scripts/hook_webview.bundle.js")
if not SCRIPT_PATH.exists():
    SCRIPT_PATH = pathlib.Path("scripts/hook_webview.js")
SCRIPT = SCRIPT_PATH.read_text(encoding="utf-8")


def on_message(message, data):
    if message.get("type") == "send":
        print(message.get("payload"), flush=True)
    elif message.get("type") == "error":
        print("[frida-error]", message.get("description"), message.get("stack"), flush=True)
    else:
        print("[frida]", message, flush=True)


def main():
    device = frida.get_usb_device(timeout=20)
    spawn = len(sys.argv) > 1 and sys.argv[1] == "spawn"
    pid = None if spawn else (int(sys.argv[1]) if len(sys.argv) > 1 else None)
    if spawn:
        pid = device.spawn([PKG])
        print("[runner] spawned pid", pid, flush=True)
    elif pid is None:
        try:
            pid = device.get_process(PKG).pid
        except Exception:
            pid = device.spawn([PKG])
            print("[runner] spawned pid", pid, flush=True)
    print("[runner] attach pid", pid, flush=True)
    session = device.attach(pid)
    script = session.create_script(SCRIPT)
    script.on("message", on_message)
    script.load()
    print("[runner] script loaded", flush=True)
    if spawn:
        device.resume(pid)
        print("[runner] resumed", flush=True)
    time.sleep(90)
    try:
        session.detach()
    except Exception:
        pass


if __name__ == "__main__":
    main()
