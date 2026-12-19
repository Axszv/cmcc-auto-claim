"""在同源页面拦截 qy01/004 权益券的 rightsCouponsUse 请求（不发真实网络请求）。"""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import coupon_api as api  # noqa: E402

BASE = "https://touch.10086.cn"
UA = "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
PHONE = "13611136912"
STATE = str(ROOT / "tools" / "states" / "13611136912_coupon.json")

HOOK = r"""
(function(){
  window.__REQ = [];
  var O = XMLHttpRequest.prototype.open, S = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function(m,u){this.__m=m;this.__u=u;return O.apply(this,arguments)};
  XMLHttpRequest.prototype.send = function(b){window.__REQ.push({method:this.__m,url:this.__u,body:b==null?'':String(b)});return};
})();
"""

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(storage_state=STATE, user_agent=UA, viewport={"width": 412, "height": 915}, is_mobile=True, has_touch=True)
    page = ctx.new_page()
    page.add_init_script(HOOK)
    page.goto(BASE + "/", wait_until="domcontentloaded", timeout=60000)
    for src in ["/i/mobile/pkg/requirepkg_42f85eb.js", "/i/mobile/pkg/requiretool_8ffd4c2.js"]:
        page.add_script_tag(url=BASE + src)
        page.wait_for_timeout(400)
    page.evaluate(f"""() => {{
      require(["/i/mobile/service/couponNew/model/newCoupon_8d8ed9e.js"], function(m){{
        m.rightsCouponsUse({{
          user_id: "{PHONE}", customerId: "{PHONE}", loginType: "0",
          activityId: "1916306848492208128", pcardPassword: "3935624171785656",
          busiType: "qy01", pcardType: "004", channel: "11",
          goodsId: "", smsCode: ""
        }}, function(){{}}, function(a,b){{}});
      }});
    }}""")
    page.wait_for_timeout(1500)
    for req in page.evaluate("() => window.__REQ"):
        print("REQ", req["method"], req["url"], flush=True)
        if req["body"]:
            print("BODY", req["body"][:400], flush=True)
            try:
                print("PLAIN", api.cbc_decrypt(json.loads(req["body"])["inParam"]), flush=True)
            except Exception as exc:
                print("PLAIN ERR", str(exc)[:200], flush=True)
    browser.close()
