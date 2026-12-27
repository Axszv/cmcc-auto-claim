"""在 Redroid 里 attach App，hook WebView/CookieManager，并通过 JS RPC 完成 H5 短信登录。"""

import base64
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
PHONE = os.environ.get("PHONE", "13681128743")
# ADB 点击坐标按 1080x2280 截图标定；H5 实际渲染在 X5 WebView，JS 选择器不稳定，UI 点击用坐标。
SCREEN = (1080, 2280)
CLAIM_TAP = (849, 1630)              # 成长礼第一项「立即领取」
VERIFY_GET_CODE_TAP = (719, 1372)    # 安全验证弹窗「获取验证码」
VERIFY_INPUT_TAP = (389, 1372)       # 安全验证弹窗验证码输入框
VERIFY_CONFIRM_TAP = (540, 1577)     # 安全验证弹窗「确认领取」（需先收键盘）
MODE = os.environ.get("MODE", "claim_redeem")
RESTORE_LS = {}
RESTORE_SS = {}
MANUAL_CODES = [c.strip() for c in os.environ.get("SMS_CODES", "").split(",") if c.strip()]
_manual_idx = 0


def next_manual_code():
    global _manual_idx
    if _manual_idx < len(MANUAL_CODES):
        c = MANUAL_CODES[_manual_idx]
        _manual_idx += 1
        print("[sms] use manual code", c, flush=True)
        return c
    return None
CLAIM_SUCCESS_VIEW_TAP = (540, 1495)  # 领取成功弹窗「去查看」
# 兑换路径坐标按用户手机 1080x2340 截图换算到 Redroid 1080x2280
REDEEM_V4_TAP = (875, 475)           # 网龄页右上角 V4 等级徽章
REDEEM_PRIZE_VIEW_TAP = (827, 1167)  # 我的奖品弹窗第一条「去查看」
REDEEM_COUPON_USE_TAP = (886, 1193)  # 我的卡券 2GB 兑换券「去使用」
REDEEM_DETAIL_USE_TAP = (540, 2121)  # 卡券详情底部「去使用」
REDEEM_GET_CODE_TAP = (842, 1948)    # 兑换验证弹窗「获取验证码」
REDEEM_INPUT_TAP = (475, 1948)       # 兑换验证弹窗验证码输入框
REDEEM_CONFIRM_TAP = (540, 2105)     # 兑换验证弹窗「确定」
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
RELAY_ACCOUNT = os.environ.get("RELAY_ACCOUNT", "")
print("[relay] token prefix", RELAY_TOKEN[:8], "account", RELAY_ACCOUNT, flush=True)


def on_message(message, data):
    if message.get("type") == "send":
        print(message.get("payload"), flush=True)
    elif message.get("type") == "error":
        print("[frida-error]", message.get("description"), message.get("stack"), flush=True)


def relay_latest():
    try:
        params = {"token": RELAY_TOKEN}
        if RELAY_ACCOUNT:
            params["account"] = RELAY_ACCOUNT
        url = "https://sms.axs.dpdns.org/latest?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
            "Accept": "application/json,text/plain,*/*",
            "Referer": "https://sms.axs.dpdns.org/",
        })
        with urllib.request.urlopen(req, timeout=15) as r:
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


def js_eval(script, code):
    js(script, code)
    for _ in range(20):
        try:
            r = script.exports_sync.result()
        except Exception:
            r = ""
        if r:
            return r
        time.sleep(0.3)
    return ""


def dump_page_text(script, tag):
    r = js_eval(script, "document.body.innerText.slice(0,1200)+'||BTNS:'+JSON.stringify(Array.from(document.querySelectorAll('button,div,span,a')).filter(e=>e.textContent&&e.textContent.trim()&&e.offsetParent!==null).slice(0,50).map(e=>e.textContent.trim().slice(0,40)))" )
    print("[page %s]" % tag, str(r)[:1000], flush=True)


def screenshot(name):
    path = pathlib.Path("diagnostics") / name
    path.write_bytes(subprocess.check_output(
        ["adb", "-s", "127.0.0.1:5555", "exec-out", "screencap", "-p"], timeout=20))
    print("[shot] saved", path, flush=True)


def adb_tap(xy, tag):
    subprocess.run(["adb", "-s", "127.0.0.1:5555", "shell", "input", "tap", str(xy[0]), str(xy[1])], timeout=20, check=False)
    print("[tap]", tag, xy, flush=True)


def guard_source(script, tag, keywords):
    """页面文本非空时必须命中所有关键词，防止误领其他卡券。"""
    txt = js_eval(script, "document.body.innerText")
    if not txt:
        print("[guard] WARN empty text at", tag, "- rely on screenshot", flush=True)
        return True
    missing = [k for k in keywords if k not in txt]
    if missing:
        print("[guard] FAIL", tag, "missing", missing, "text", txt[:300], flush=True)
        return False
    print("[guard] PASS", tag, flush=True)
    return True


def redeem_tail(script, finalize):
    """从卡券中心开始：2GB 券去使用 -> 卡券详情去使用 -> 短信验证。"""
    for xy, tag, wait in [
        (REDEEM_COUPON_USE_TAP, "coupon-use", 8),
        (REDEEM_DETAIL_USE_TAP, "detail-use", 8),
    ]:
        adb_tap(xy, tag)
        time.sleep(wait)
        screenshot("redeem-%s.png" % tag)
        dump_page_text(script, "redeem-" + tag)
    if tag == "coupon-use" and not guard_source(script, "coupon", ["2GB", "网龄"]):
        return
    if tag == "detail-use" and not guard_source(script, "detail", ["网龄成长计划"]):
        return
    if not finalize:
        print("[redeem] probe stop before verification code", flush=True)
        return
    base = int(relay_latest().get("ts") or 0)
    print("[redeem] baseline", base, flush=True)
    adb_tap(REDEEM_GET_CODE_TAP, "redeem-get-code")
    code = next_manual_code()
    end = time.time() + 120
    while not code and time.time() < end:
        rec = relay_latest()
        ts = int(rec.get("ts") or 0)
        c = str(rec.get("code") or "")
        if ts > base and re.fullmatch(r"\d{6}", c):
            code = c
            print("[redeem] sms", c, flush=True)
            break
        time.sleep(3)
    if not code:
        print("[redeem] NO CODE", flush=True)
        return
    adb_tap(REDEEM_INPUT_TAP, "redeem-input")
    subprocess.run(["adb", "-s", "127.0.0.1:5555", "shell", "input", "text", code], timeout=20, check=False)
    time.sleep(1)
    subprocess.run(["adb", "-s", "127.0.0.1:5555", "shell", "input", "keyevent", "4"], timeout=20, check=False)
    time.sleep(1)
    adb_tap(REDEEM_CONFIRM_TAP, "redeem-confirm")
    time.sleep(10)
    screenshot("redeem-final.png")
    dump_page_text(script, "redeem-final")


def redeem_flow(script, finalize):
    # 已领取后，网龄页同一位置变成「2GB 流量月包券 本月已领取 / 去使用」
    adb_tap(CLAIM_TAP, "netage-use")
    # 美国 runner 访问卡券中心可能很慢：轮询到真实券内容出现，最多 300s
    found = False
    end = time.time() + 300
    while time.time() < end:
        txt = js_eval(script, "document.body.innerText") or ""
        if "2GB" in txt or "流量兑换券" in txt or "可使用(" in txt and "{{totalNum" not in txt:
            print("[wait] coupon page content detected", flush=True)
            found = True
            break
        print("[wait] coupon page loading len", len(txt), flush=True)
        time.sleep(15)
    if not found:
        print("[wait] coupon page timeout 300s", flush=True)
    time.sleep(3)
    screenshot("redeem-netage-use.png")
    dump_page_text(script, "redeem-netage-use")
    redeem_tail(script, finalize)


def login_state(script):
    # 判断放在 JS 里做，避免 Frida 回传中文编码不一致；返回 ASCII 状态。
    return str(js_eval(
        script,
        "(function(){"
        "var n=document.querySelector('img[src*=\"noLogin.png\"]');"
        "if(n && (n.offsetParent!==null || n.getClientRects().length>0)) return 'NOLOGIN';"
        "var t=document.body.innerText||'';"
        "if(!t.trim()) return 'NOLOGIN';"
        "if(t.indexOf('\\u6b63\\u5728\\u767b\\u5f55')>=0 || t.indexOf('\\u83b7\\u53d6\\u9a8c\\u8bc1\\u7801')>=0 || t.indexOf('\\u767b\\u5f55\\u540e')>=0) return 'NOLOGIN';"
        "return 'OTHER'})()",
    ))


def read_storage(script, name):
    js_code = (
        "(function(){try{var o={};for(var i=0;i<%s.length;i++){var k=%s.key(i);o[k]=%s.getItem(k);}"
        "return btoa(unescape(encodeURIComponent(JSON.stringify(o))))}catch(e){return ''}})()"
        % (name, name, name)
    )
    raw = str(js_eval(script, js_code) or "").strip()
    if not raw or raw in ("err", "null"):
        return {}
    try:
        if raw.startswith('"') and raw.endswith('"'):
            raw = json.loads(raw)
        return json.loads(base64.b64decode(raw).decode("utf-8"))
    except Exception as e:
        print("[state] read_storage err", name, e, str(raw)[:80], flush=True)
        return {}


def export_cookies(script):
    cookies = {}
    for url in ("https://dev.coc.10086.cn", "https://clientaccess.10086.cn"):
        try:
            val = script.exports_sync.cookies(url)
        except Exception as e:
            val = ""
            print("[state] cookie read err", url, e, flush=True)
        if val and not str(val).startswith("err"):
            cookies[url] = str(val)
    ls = read_storage(script, "localStorage")
    ss = read_storage(script, "sessionStorage")
    data = {
        "phone": PHONE,
        "saved_at": int(time.time()),
        "cookies": cookies,
        "local_storage": ls,
        "session_storage": ss,
    }
    out = os.environ.get("STATE_OUT", "")
    if out:
        path = pathlib.Path(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        dev = cookies.get("https://dev.coc.10086.cn", "")
        print("[state] saved", out, "has_user_token=", "User-Token=" in dev,
              "ls_keys=", list(ls.keys()), "len=", len(dev), flush=True)
    return data


def drive_login(script):
    print("[login] wait for H5 url", flush=True)
    end = time.time() + 40
    while time.time() < end:
        try:
            u = script.exports_sync.url()
        except Exception:
            u = ""
        if "ageFeedback" in str(u):
            print("[login] url", str(u)[:160], flush=True)
            break
        time.sleep(2)
    time.sleep(8)
    try:
        print("[login] select", script.exports_sync.select("ageFeedbackV2Yk"), flush=True)
        print("[login] urls", script.exports_sync.urls(), flush=True)
    except Exception as e:
        print("[login] select err", e, flush=True)

    dump_page_text(script, "initial")
    r = login_state(script)
    print("[login] state", r, flush=True)

    if "NOLOGIN" in r and (RESTORE_LS or RESTORE_SS):
        print("[login] injecting localStorage/sessionStorage keys", list(RESTORE_LS.keys()), list(RESTORE_SS.keys()), flush=True)
        payload = json.dumps({"local": RESTORE_LS, "session": RESTORE_SS}, ensure_ascii=True)
        js(script, (
            "(function(){var d=%s;"
            "try{Object.keys(d.local).forEach(function(k){localStorage.setItem(k,d.local[k])});}catch(e){}"
            "try{Object.keys(d.session).forEach(function(k){sessionStorage.setItem(k,d.session[k])});}catch(e){}"
            "return 'storage set'})()" % payload
        ))
        time.sleep(1)
        js(script, "location.reload()")
        time.sleep(12)
        dump_page_text(script, "afterStorageReload")
        r = login_state(script)
        print("[login] state_after_storage", r, flush=True)

    exported = False

    if "NOLOGIN" in r:
        app_login_js = (
            "(function(){function walk(vm,d){if(!vm||d>12)return null;"
            "if(typeof vm.checkLoginApp==='function')return vm;"
            "var cs=vm.$children||[];for(var i=0;i<cs.length;i++){var r=walk(cs[i],d+1);if(r)return r;}"
            "return null;}var root=document.querySelector('#app');"
            "var vm=walk(root&&root.__vue__,0);if(!vm)return 'no-vm';"
            "vm.checkLoginApp();return 'called'})()"
        )
        print("[login] checkLoginApp", js_eval(script, app_login_js), flush=True)
        time.sleep(10)
        dump_page_text(script, "afterAppLogin")
        r = login_state(script)
        print("[login] state2", r, flush=True)

    if "NOLOGIN" in r:
        print("[login] click noLogin", js(script, "(function(){var i=document.querySelector('img[src*=\"noLogin.png\"]');if(i)i.click();return 'clicked'})()"), flush=True)
        time.sleep(6)
        dump_page_text(script, "afterNoLogin")

        base = int(relay_latest().get("ts") or 0)
        print("[login] baseline", base, flush=True)
        fill = (
            "(function(){var i=document.querySelector('.o-input');"
            "if(!i)return 'no-input';"
            "var setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;"
            "setter.call(i,'%s');"
            "i.dispatchEvent(new Event('input',{bubbles:true}));"
            "i.dispatchEvent(new Event('change',{bubbles:true}));"
            "var c=document.querySelector('img.circle');if(c)c.click();"
            "return 'filled'})()" % PHONE
        )
        print("[login] fill", js(script, fill), flush=True)
        time.sleep(3)
        print("[login] check", js_eval(script, "JSON.stringify({phone:document.querySelector('.o-input')?document.querySelector('.o-input').value:'',cls:document.querySelector('.sfx')?document.querySelector('.sfx').className:''})"), flush=True)
        dump_page_text(script, "filled")
        send_js = (
            "(function(){var b=document.querySelector('.sfx');if(!b)return 'no-send';"
            "b.classList.remove('disabledBtn');b.disabled=false;"
            "b.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}));"
            "return 'clicked '+b.className})()"
        )
        print("[login] send", js(script, send_js), flush=True)
        time.sleep(2)
        print("[login] send2", js(script, send_js), flush=True)
        dump_page_text(script, "sent")

        code = next_manual_code()
        end = time.time() + 120
        while not code and time.time() < end:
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
            "if(!e)return 'no-code-input';"
            "e.value='%s';"
            "e.dispatchEvent(new Event('input',{bubbles:true}));"
            "e.dispatchEvent(new Event('change',{bubbles:true}));"
            "var b=document.querySelector('.login-btn');if(b)b.click();"
            "return 'submitted'})()" % code
        )
        print("[login] submit", js(script, submit), flush=True)
        time.sleep(15)
        dump_page_text(script, "loggedIn")
        r = login_state(script)
        if "NOLOGIN" in r:
            time.sleep(10)
            r = login_state(script)
        if "NOLOGIN" in r:
            print("[login] LOGIN FAILED (still NOLOGIN)", flush=True)
            return
        print("[login] fresh login success", flush=True)
        export_cookies(script)
        exported = True
    else:
        print("[login] already logged in (restored cookie), skip sms login", flush=True)
        export_cookies(script)
        exported = True

    if not exported:
        print("[login] already logged in (app bridge), skip sms login", flush=True)
        export_cookies(script)

    if MODE == "login_probe":
        print("[runner] login_probe done (no claim)", flush=True)
        return

    if MODE in ("probe", "redeem", "capture"):
        print("[runner] mode", MODE, flush=True)
        redeem_flow(script, finalize=(MODE == "redeem"))
        return

    click_js = (
        "(function(){var t='%s';"
        "var es=Array.from(document.querySelectorAll('div,button,span,a'));"
        "for(var i=0;i<es.length;i++){var e=es[i];"
        "if(e.textContent&&e.textContent.trim()===t&&e.offsetParent!==null){e.click();return 'clicked '+e.tagName;}}"
        "return 'not-found'})()"
    )
    click_contains_js = (
        "(function(){var t='%s';"
        "var es=Array.from(document.querySelectorAll('div,button,span,a,img'));"
        "for(var i=0;i<es.length;i++){var e=es[i];"
        "if(e.textContent&&e.textContent.indexOf(t)>=0&&e.textContent.length<40&&e.offsetParent!==null){e.click();return 'clicked '+e.tagName+':'+e.textContent.trim();}}"
        "return 'not-found'})()"
    )
    try:
        import pathlib as _p
        _p.Path("diagnostics/h5-loggedin.png").write_bytes(subprocess.check_output(["adb", "-s", "127.0.0.1:5555", "exec-out", "screencap", "-p"], timeout=20))
        print("[shot] saved diagnostics/h5-loggedin.png", flush=True)
    except Exception as e:
        print("[shot] err", e, flush=True)
    print("[claim] html片段", js_eval(script, "(function(){var h=document.body.innerHTML;var i=h.indexOf('立即领取');return i+'|'+(i>=0?h.slice(i-300,i+300):'none')})()"), flush=True)
    print("[claim] adb tap 立即领取", CLAIM_TAP, flush=True)
    subprocess.run(["adb", "-s", "127.0.0.1:5555", "shell", "input", "tap", str(CLAIM_TAP[0]), str(CLAIM_TAP[1])], timeout=20, check=False)
    time.sleep(4)
    dump_page_text(script, "after立即领取")
    try:
        pathlib.Path("diagnostics/h5-after2GB.png").write_bytes(subprocess.check_output(["adb", "-s", "127.0.0.1:5555", "exec-out", "screencap", "-p"], timeout=20))
        print("[shot] saved diagnostics/h5-after2GB.png", flush=True)
    except Exception as e:
        print("[shot] err", e, flush=True)
    base2 = int(relay_latest().get("ts") or 0)
    print("[claim2] baseline", base2, flush=True)
    subprocess.run(["adb", "-s", "127.0.0.1:5555", "shell", "input", "tap", str(VERIFY_GET_CODE_TAP[0]), str(VERIFY_GET_CODE_TAP[1])], timeout=20, check=False)
    print("[claim2] tapped 获取验证码", flush=True)

    code2 = next_manual_code()
    end = time.time() + 120
    while not code2 and time.time() < end:
        rec = relay_latest()
        ts = int(rec.get("ts") or 0)
        c = str(rec.get("code") or "")
        if ts > base2 and re.fullmatch(r"\d{6}", c):
            code2 = c
            print("[claim2] sms", c, flush=True)
            break
        time.sleep(3)
    if not code2:
        print("[claim2] NO CODE", flush=True)
    else:
        # 确认领取后检查页面是否出现「恭喜获得」；没成功则重新填码+确认（最多 2 次）
        for attempt in range(2):
            subprocess.run(["adb", "-s", "127.0.0.1:5555", "shell", "input", "tap", str(VERIFY_INPUT_TAP[0]), str(VERIFY_INPUT_TAP[1])], timeout=20, check=False)
            subprocess.run(["adb", "-s", "127.0.0.1:5555", "shell", "input", "text", code2], timeout=20, check=False)
            time.sleep(1)
            subprocess.run(["adb", "-s", "127.0.0.1:5555", "shell", "input", "keyevent", "4"], timeout=20, check=False)
            time.sleep(1)
            subprocess.run(["adb", "-s", "127.0.0.1:5555", "shell", "input", "tap", str(VERIFY_CONFIRM_TAP[0]), str(VERIFY_CONFIRM_TAP[1])], timeout=20, check=False)
            print(f"[claim2] tapped 确认领取 attempt {attempt}", flush=True)
            time.sleep(10)
            try:
                txt = str(js_eval(script, "document.body.innerText"))
            except Exception:
                txt = ""
            print(f"[claim2] after confirm: {txt[:200]}", flush=True)
            compact = re.sub(r"\s+", "", txt)
            if "恭喜" in txt or "2GB" in compact:
                print("[claim2] claim success detected", flush=True)
                break
    time.sleep(10)
    dump_page_text(script, "final")
    try:
        pathlib.Path("diagnostics/h5-final.png").write_bytes(subprocess.check_output(["adb", "-s", "127.0.0.1:5555", "exec-out", "screencap", "-p"], timeout=20))
        print("[shot] saved diagnostics/h5-final.png", flush=True)
    except Exception as e:
        print("[shot] err", e, flush=True)

    if MODE == "claim_redeem":
        print("[runner] continue to redeem", flush=True)
        adb_tap(CLAIM_SUCCESS_VIEW_TAP, "claim-success-view")
        time.sleep(60)
        screenshot("redeem-coupon-center.png")
        dump_page_text(script, "redeem-coupon-center")
        redeem_tail(script, finalize=True)

    export_cookies(script)
    js(script, "document.title='DONE'")



def main():
    device = frida.get_usb_device(timeout=20)
    if MODE == "capture":
        # spawn 模式：在 App 创建 WebView 之前安装 hook，才能抓到 addJavascriptInterface
        try:
            device.kill(PKG)
        except Exception:
            pass
        time.sleep(2)
        pid = device.spawn([PKG])
        print("[runner] spawn pid", pid, flush=True)
        session = device.attach(pid)
        bridge_path = pathlib.Path("scripts/bridge_hook.bundle.js")
        if not bridge_path.exists():
            bridge_path = pathlib.Path("scripts/bridge_hook.js")
        bridge_src = bridge_path.read_text(encoding="utf-8")
        script = session.create_script(bridge_src)
        script.on("message", on_message)
        script.load()
        print("[runner] bridge hook loaded, resume", flush=True)
        device.resume(pid)
        time.sleep(30)
        try:
            session.detach()
        except Exception:
            pass
        return
    else:
        pid = int(sys.argv[1]) if len(sys.argv) > 1 else device.get_process(PKG).pid
        print("[runner] attach pid", pid, flush=True)
        session = device.attach(pid)
        inject = {}
        state_in = os.environ.get("STATE_IN", "")
        if state_in and pathlib.Path(state_in).exists():
            try:
                state_data = json.loads(pathlib.Path(state_in).read_text(encoding="utf-8"))
                inject = state_data.get("cookies") or {}
                RESTORE_LS.update(state_data.get("local_storage") or {})
                RESTORE_SS.update(state_data.get("session_storage") or {})
                print("[state] loaded cookies for", list(inject.keys()),
                      "ls_keys", list(RESTORE_LS.keys()), flush=True)
            except Exception as e:
                print("[state] load err", e, flush=True)
        script_src = SCRIPT.replace("const PHONE = '13681128743'", "const PHONE = '%s'" % PHONE)
        script = session.create_script(script_src)
        script.on("message", on_message)
        script.load()
        print("[runner] script loaded", flush=True)
        if inject:
            try:
                print("[state] inject", script.exports_sync.set_cookies(inject), flush=True)
            except Exception as e:
                print("[state] inject err", e, flush=True)
    time.sleep(20)
    drive_login(script)
    time.sleep(20)
    try:
        session.detach()
    except Exception:
        pass


if __name__ == "__main__":
    main()
