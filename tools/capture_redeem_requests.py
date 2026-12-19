"""在同源页面调用原生 newCoupon 模块，拦截并打印兑换链路的真实请求。

该脚本只拦截 XMLHttpRequest，不把请求发送到网络，因此不会真的发短信或兑换。
用途：确认 getRiskToken / sendSms / cardFlowGive 的 URL、明文参数与加密 body。
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import coupon_api as api  # noqa: E402

BASE = "https://touch.10086.cn"
UA = "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
PHONE = "13691121203"
PCARD = "TEST_PCARD_NO"
CHANNEL = "0003"

HOOK = r"""
(function(){
  window.__REQ = [];
  var OrigOpen = XMLHttpRequest.prototype.open;
  var OrigSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function(method, url){
    this.__method = method;
    this.__url = url;
    return OrigOpen.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function(body){
    window.__REQ.push({
      method: this.__method || 'GET',
      url: this.__url || '',
      body: body == null ? '' : String(body)
    });
    // 不调用 OrigSend：只记录请求，不产生真实短信/兑换。
    return;
  };
})();
"""

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(
        storage_state=str(ROOT / "tools" / "coupon_center_state.json"),
        user_agent=UA,
        viewport={"width": 412, "height": 915},
        is_mobile=True,
        has_touch=True,
    )
    page = ctx.new_page()
    page.add_init_script(HOOK)
    page.goto(BASE + "/", wait_until="domcontentloaded", timeout=60000)
    for src in ["/i/mobile/pkg/requirepkg_42f85eb.js", "/i/mobile/pkg/requiretool_8ffd4c2.js"]:
        page.add_script_tag(url=BASE + src)
        page.wait_for_timeout(400)

    calls = [
        (
            "getRiskToken",
            f"""
            (function(){{
              require(["/i/mobile/service/couponNew/model/newCoupon_8d8ed9e.js"], function(m){{
                m.getRiskToken({{user_id: "{PHONE}"}}, function(){{}}, function(a,b){{}});
              }});
              return "called";
            }})()
            """,
        ),
        (
            "sendSms",
            f"""
            (function(){{
              require(["/i/mobile/service/couponNew/model/newCoupon_8d8ed9e.js"], function(m){{
                m.sendSms({{
                  usechale: true, msgType: "03", busiActId: "",
                  pCardName: "2GB流量兑换券", pcardNo: "{PCARD}",
                  phoneNo: "{PHONE}", channel: "{CHANNEL}",
                  provCardType: "", productEncodeId: ""
                }}, function(){{}}, function(a,b){{}});
              }});
              return "called";
            }})()
            """,
        ),
        (
            "cardFlowGive",
            f"""
            (function(){{
              require(["/i/mobile/service/couponNew/model/newCoupon_8d8ed9e.js"], function(m){{
                m.cardFlowGive({{
                  cardVersion: "2", payPhoneNo: "{PHONE}", pCardNo: "{PCARD}",
                  phoneNo: "{PHONE}", channel: "{CHANNEL}", smsCode: "000000",
                  wtAc: "", wtAcId: "", smsCheck: "1"
                }}, function(){{}}, function(a,b){{}}, function(){{}});
              }});
              return "called";
            }})()
            """,
        ),
    ]

    for name, expr in calls:
        try:
            print(name, page.evaluate(expr), flush=True)
        except Exception as exc:
            print(name, "eval err", str(exc)[:200], flush=True)
        page.wait_for_timeout(300)

    reqs = page.evaluate("() => window.__REQ")
    out = []
    for req in reqs:
        print("REQ", req["method"], req["url"], flush=True)
        if req["body"]:
            print("BODY", req["body"][:500], flush=True)
            try:
                envelope = json.loads(req["body"])
                in_param = envelope.get("inParam")
                if in_param:
                    print("PLAIN", api.decrypt(in_param), flush=True)
            except Exception as exc:
                print("PLAIN ERR", str(exc)[:200], flush=True)
        out.append(req)
    (ROOT / ".work" / "redeem_requests.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    browser.close()
