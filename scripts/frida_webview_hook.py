"""在 Redroid 里用 Frida attach App，hook WebView/CookieManager，记录 cookie 行为。"""

import pathlib
import re
import subprocess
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
    time.sleep(40)
    try:
        subprocess.run(["adb", "-s", "127.0.0.1:5555", "shell", "uiautomator", "dump", "/sdcard/window.xml"], timeout=20, check=False)
        xml = subprocess.check_output(["adb", "-s", "127.0.0.1:5555", "exec-out", "cat", "/sdcard/window.xml"], text=True, errors="ignore", timeout=20)
        pathlib.Path("diagnostics/ui-home.xml").write_text(xml, encoding="utf-8")
        print("[runner] ui len", len(xml), flush=True)
        texts = []
        tapped = False
        for m in re.finditer(r'text="([^"]+)"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', xml):
            t = m.group(1).strip()
            if t:
                texts.append(t[:30])
            if "网龄" in t:
                x = (int(m.group(2)) + int(m.group(4))) // 2
                y = (int(m.group(3)) + int(m.group(5))) // 2
                print("[runner] tap", t, x, y, flush=True)
                subprocess.run(["adb", "-s", "127.0.0.1:5555", "shell", "input", "tap", str(x), str(y)], timeout=20, check=False)
                tapped = True
                break
        print("[runner] ui texts", texts[:40], flush=True)
        if not tapped:
            print("[runner] fallback tap 376 181", flush=True)
            subprocess.run(["adb", "-s", "127.0.0.1:5555", "shell", "input", "tap", "376", "181"], timeout=20, check=False)
    except Exception as e:
        print("[runner] tap err", e, flush=True)
    time.sleep(50)
    try:
        session.detach()
    except Exception:
        pass


if __name__ == "__main__":
    main()
