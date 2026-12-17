"""在 Redroid 里 attach App，hook WebView/CookieManager，并通过 JS RPC 完成 H5 短信登录。"""

import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

import frida

PKG = "com.greenpoint.android.mc10086.activity"
PHONE = "13681128743"
SCRIPT_PATH = pathlib.Path("scripts/hook_webview.bundle.js")
if not SCRIPT_PATH.exists():
    SCRIPT_PATH = pathlib.Path("scripts/hook_webview.js")
SCRIPT = SCRIPT_PATH.read_text(encoding="utf-8")
RELAY_TOKEN = os.environ.get("RELAY_TOKEN") or (
    pathlib.Path("tools/relay-token.txt").read_text(encoding="utf-8").strip()
    if pathlib.Path("tools/relay-token.txt").exists() else ""
)
if not RELAY_TOKEN:
    raise SystemExit("RELAY_TOKEN missing")


def on_message(message, data):
    if message.get("type") == "send":
        print(message.get("payload"), flush=True)
    elif message.get("type") == "error":
        print("[frida-error]", message.get("description"), message.get("stack"), flush=True)


def relay_latest():
    try:
        url = "https://sms.axs.dpdns.org/latest?" + urllib.parse.urlencode({"token": RELAY_TOKEN})
        with urllib.request.urlopen(url, timeout=15) as r:
            return json.load(r)
    except Exception as e:
        print("[relay] err", e, flush=True)
        return {}


def js(script, code):
    try:
        return script.exports_sync.js(code)
    except Exception as e:
        print("[rpc-js] err", e, flush=True)
        return "err"


def title(script):
    try:
        return script.exports_sync.title()
    except Exception as e:
        print("[rpc-title] err", e, flush=True)
        return "err"


def page_flag(script, prop):
    js(script, "document.title='__'+(document.querySelector('%s')?'YES':'NO')" % prop)
    time.sleep(0.8)
    return title(script)


def drive_login(script):
    print("[login] wait for H5 url", flush=True)
    end = time.time() + 40
    while time.time() < end:
        try:
            u = script.exports_sync.url()
        except Exception:
            u = ""
        if "ageFeedback" in str(u):
            print("[login] url", u[:160], flush=True)
            break
        time.sleep(2)
    time.sleep(8)

    js(script, "document.title='BODY:'+document.body.innerText.slice(0,300)")
    time.sleep(1)
    print("[login] body", title(script)[:400], flush=True)

    flag = page_flag(script, ".o-input")
    print("[login] login form", flag, flush=True)
    if "YES" in str(flag):
        base = int(relay_latest().get("ts") or 0)
        print("[login] baseline", base, flush=True)
        fill = (
            "(function(){var i=document.querySelector('.o-input');"
            "i.value='%s';"
            "i.dispatchEvent(new Event('input',{bubbles:true}));"
            "i.dispatchEvent(new Event('change',{bubbles:true}));"
            "var c=document.querySelector('img.circle');if(c)c.click();"
            "return 'filled'})()" % PHONE
        )
        print("[login] fill", js(script, fill), flush=True)
        time.sleep(2)
        print("[login] send", js(script, "(function(){var b=document.querySelector('.sfx');if(b)b.click();return 'sent'})()"), flush=True)
        code = None
        end = time.time() + 120
        while time.time() < end:
            rec = relay_latest()
            ts = int(rec.get("ts") or 0)
            c = str(rec.get("code") or "")
            if ts > base and re.fullmatch(r"\d{6}", c):
                code = c
                print("[login] sms", c, str(rec.get("text", ""))[:80], flush=True)
                break
            time.sleep(3)
        if not code:
            print("[login] NO CODE", flush=True)
            return
        submit = (
            "(function(){var e=document.querySelector('.c-input');"
            "e.value='%s';"
            "e.dispatchEvent(new Event('input',{bubbles:true}));"
            "e.dispatchEvent(new Event('change',{bubbles:true}));"
            "var b=document.querySelector('.login-btn');if(b)b.click();"
            "return 'submitted'})()" % code
        )
        print("[login] submit", js(script, submit), flush=True)
        time.sleep(12)
    else:
        print("[login] no login form, assume logged in", flush=True)

    js(script, "document.title='AFTER:'+document.body.innerText.slice(0,500)")
    time.sleep(1)
    print("[login] after", title(script)[:600], flush=True)
    try:
        ck = script.exports_sync.cookies("https://dev.coc.10086.cn")
        print("[login] COOKIES", str(ck)[:1000], flush=True)
    except Exception as e:
        print("[login] cookie err", e, flush=True)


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
    time.sleep(20)
    drive_login(script)
    time.sleep(20)
    try:
        session.detach()
    except Exception:
        pass


if __name__ == "__main__":
    main()
