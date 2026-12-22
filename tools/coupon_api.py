"""直接调用中国移动卡券中心接口：查询 2GB 券、发短信、确认兑换。

线上链路不依赖 WebView / 真机 ADB：
- 登录 Cookie 来自 tools/coupon_center_state.json
- 查询接口：/i/v1/cust/pcardAndGiftQry/<user_id>，AES-GCM + 双层 base64
- 发码接口：/i/v1/cust/commonSms/<user_id>，AES-CBC + 双层 base64
- 兑换接口：/i/v1/cust/flow/coupongive/<user_id>，AES-CBC + 双层 base64
- 风控预热：/i/v1/pay/getRiskToken/<user_id>（GET）
- 短信验证码来自 SmsForwarder -> Cloudflare Worker relay

用法：
  .venv/Scripts/python tools/coupon_api.py query
  .venv/Scripts/python tools/coupon_api.py redeem
  PHONE=136... RELAY_ACCOUNT=xxx .venv/Scripts/python tools/coupon_api.py redeem
  DRY_RUN=1 .venv/Scripts/python tools/coupon_api.py redeem
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = Path(__file__).resolve().parent.parent

# ownAjax 中的两组常量：
# b = ["AXtE","fxvN","T69B","MYHT","vHtb","kgoB","i8vI","XNBO","tAcmPQ=="]
# AES-GCM key/iv 取偶数/奇数下标拼接后的 base64 与字符串。
B = ["AXtE", "fxvN", "T69B", "MYHT", "vHtb", "kgoB", "i8vI", "XNBO", "tAcmPQ=="]
GCM_KEY = base64.b64decode("".join(B[0::2]))
GCM_IV = "".join(B[1::2]).encode()[:12]

# AES-CBC 的 key/iv 都是 "043AOQGK6ykklyZA"（ownAjax 的 k）。
CBC_KEY = b"043AOQGK6ykklyZA"

UA = (
    "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)
REFERER = (
    "https://touch.10086.cn/i/mobile/mycoupons.html"
    "?pageId=99992208111531147&channelId=P00000004912"
)
BASE = "https://touch.10086.cn"

RELAY_BASE = "https://sms.axs.dpdns.org"


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def flag(name: str) -> bool:
    """把 GitHub Actions 传入的字符串按布尔处理，避免 "false" 被当成真。"""
    return env(name).lower() not in ("", "0", "false", "no", "off")


def state_path() -> Path:
    return Path(env("COUPON_STATE", str(ROOT / "tools" / "coupon_center_state.json")))


def cookies() -> str:
    state = json.loads(state_path().read_text(encoding="utf-8"))
    return "; ".join(
        f"{c['name']}={c['value']}"
        for c in state["cookies"]
        if "10086" in c.get("domain", "")
    )


def user_id(phone: str) -> str:
    """手机号 AES-CBC(key=iv=k) -> base64 -> base64。"""
    pad = 16 - len(phone) % 16
    data = phone.encode() + bytes([pad]) * pad
    enc = Cipher(algorithms.AES(CBC_KEY), modes.CBC(CBC_KEY)).encryptor()
    raw = enc.update(data) + enc.finalize()
    return base64.b64encode(base64.b64encode(raw)).decode()


def gcm_encrypt(obj: dict) -> str:
    raw = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()
    blob = GCM_IV + AESGCM(GCM_KEY).encrypt(GCM_IV, raw, None)
    return base64.b64encode(base64.b64encode(blob)).decode()


def gcm_decrypt(text: str) -> str:
    inner = base64.b64decode(text)
    if b"\n" not in inner and b"\r" not in inner:
        try:
            text = inner.decode()
        except Exception:
            pass
    blob = base64.b64decode(text)
    return AESGCM(GCM_KEY).decrypt(blob[:12], blob[12:], None).decode()


def cbc_encrypt(obj: dict) -> str:
    """ownAjax.getAesString(JSON) + base64(utf16to8(...))：AES-CBC + 双层 base64。"""
    raw = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()
    pad = 16 - len(raw) % 16
    data = raw + bytes([pad]) * pad
    enc = Cipher(algorithms.AES(CBC_KEY), modes.CBC(CBC_KEY)).encryptor()
    blob = enc.update(data) + enc.finalize()
    return base64.b64encode(base64.b64encode(blob)).decode()


def cbc_decrypt(text: str) -> str:
    """兼容单层/双层 base64 的 AES-CBC 响应。"""
    candidates = []
    try:
        raw = base64.b64decode(text)
        candidates.append(raw)
        inner = raw.decode()
        if re.fullmatch(r"[A-Za-z0-9+/=]+", inner or ""):
            candidates.append(base64.b64decode(inner))
    except Exception:
        pass
    errors = []
    for raw in candidates:
        if len(raw) % 16:
            errors.append(f"length={len(raw)}")
            continue
        try:
            dec = Cipher(algorithms.AES(CBC_KEY), modes.CBC(CBC_KEY)).decryptor()
            plain = dec.update(raw) + dec.finalize()
            pad = plain[-1] if plain else 0
            if 1 <= pad <= 16 and plain[-pad:] == bytes([pad]) * pad:
                plain = plain[:-pad]
            return plain.decode("utf-8", "ignore")
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
    raise RuntimeError("cbc decrypt failed; " + "; ".join(errors))


def decrypt_any(text: str) -> str:
    errors = []
    for name, fn in (("gcm", gcm_decrypt), ("cbc", cbc_decrypt)):
        try:
            return fn(text)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: {exc}")
    raise RuntimeError("decrypt failed; " + "; ".join(errors))


def _headers() -> dict:
    return {
        "Content-Type": "application/json; charset=utf-8",
        "Cookie": cookies(),
        "User-Agent": UA,
        "Referer": REFERER,
        "Origin": BASE,
        "X-Requested-With": "XMLHttpRequest",
    }


def _open(req: urllib.request.Request, timeout: int = 30) -> dict:
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "ignore")
        raise RuntimeError(f"HTTP {exc.code}: {body[:300]}") from exc
    try:
        return json.loads(body)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"non-JSON response: {body[:300]}") from exc


def request_json(method: str, path: str, params: dict | None = None) -> dict:
    url = BASE + "/i/" + path.lstrip("/")
    if method == "GET":
        query = dict(params or {})
        query.setdefault("time", time.strftime("%Y%m%d%H%M%S") + f"{time.time_ns() % 1000:03d}")
        query.setdefault("channel", "02")
        url += "?" + urllib.parse.urlencode(query)
        data = None
    else:
        data = json.dumps(params or {}, separators=(",", ":"), ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=data, headers=_headers(), method=method)
    result = _open(req)
    print(f"[api] {method} {path} retCode={result.get('retCode')} retMsg={result.get('retMsg')}", flush=True)
    return result


def post_gcm(path: str, params: dict) -> dict:
    result = request_json("POST", path, {"inParam": gcm_encrypt(params)})
    out = (result.get("data") or {}).get("outParam")
    if out:
        try:
            result["data"] = json.loads(decrypt_any(out))
        except Exception as exc:  # noqa: BLE001
            print("[api] decrypt err", exc, flush=True)
    return result


def post_cbc(path: str, params: dict) -> dict:
    result = request_json("POST", path, {"inParam": cbc_encrypt(params)})
    out = (result.get("data") or {}).get("outParam")
    if out:
        try:
            result["data"] = json.loads(decrypt_any(out))
        except Exception as exc:  # noqa: BLE001
            print("[api] decrypt err", exc, flush=True)
    return result


def query_coupons(phone: str) -> list[dict]:
    # APP「可使用」tab 的 choseStatus 默认值就是 "1,8,9,21"（见 stc-coupon.js）。
    # 传空 status 会把「卡券历史」里的过期券一起返回，本地曾因此看到 14 张而 APP 只有 8 张。
    status = env("COUPON_STATUS", "1,8,9,21")
    if flag("INCLUDE_ALL_STATUS"):
        status = ""
    params = {
        "loginNo": phone,
        "loginType": "0",
        "channelId": "0003",
        "provCode": "100",
        "busiType": "",
        "status": status,
        "sortType": "2",
        "qryType": "",
        "page": "1",
        "pcardPasswd": "",
    }
    print(f"[query] status filter={status or '(all)'}", flush=True)
    result = post_gcm(f"v1/cust/pcardAndGiftQry/{user_id(phone)}", params)
    if str(result.get("retCode")) != "000000":
        raise RuntimeError(f"query failed: {result}")
    items = []
    usable = {"1", "8", "9", "21"}
    now = time.strftime("%Y%m%d%H%M%S")
    for group in (result.get("data") or {}).get("busiData", []) or []:
        for coupon in group.get("batchInfo", []) or []:
            # 双保险：即使服务端没按 status 过滤，也丢掉过期/历史券。
            if status and str(coupon.get("couponStatus") or "") not in usable:
                continue
            expire = str(coupon.get("expireTime") or "")
            if status and expire and expire < now:
                continue
            items.append(coupon)
    return items


def relay_token() -> str:
    token = env("RELAY_TOKEN")
    if token:
        return token
    path = ROOT / "tools" / "relay-token.txt"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    raise RuntimeError("RELAY_TOKEN missing")


def relay_latest() -> dict:
    params = {"token": relay_token()}
    account = env("RELAY_ACCOUNT")
    if account:
        params["account"] = account
    url = RELAY_BASE + "/latest?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
        "Accept": "application/json,text/plain,*/*",
        "Referer": RELAY_BASE + "/",
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {"code": "", "ts": 0}
        raise


def sms_code_from(record: dict) -> str:
    code = str(record.get("code") or "").strip()
    if re.fullmatch(r"\d{6}", code):
        return code
    text = str(record.get("text") or "")
    match = re.search(r"(?<!\d)\d{6}(?!\d)", text)
    return match.group(0) if match else ""


def wait_sms_code(baseline_ts: int, timeout: int = 120) -> str:
    manual = env("SMS_CODES").split(",")
    manual = [c.strip() for c in manual if re.fullmatch(r"\d{6}", c.strip())]
    if manual:
        print("[sms] use manual code", manual[0], flush=True)
        return manual[0]

    end = time.time() + timeout
    while time.time() < end:
        try:
            record = relay_latest()
            ts = int(record.get("ts") or 0)
            code = sms_code_from(record)
            if ts > baseline_ts and code:
                print(f"[sms] got code from {record.get('from', '')} text={str(record.get('text', ''))[:80]}", flush=True)
                return code
        except Exception as exc:  # noqa: BLE001
            print("[sms] relay err", str(exc)[:120], flush=True)
        time.sleep(3)
    raise RuntimeError("SMS code timeout")


def find_target(coupons: list[dict], wanted: str) -> dict:
    candidates = []
    for coupon in coupons:
        name = str(coupon.get("stallName") or "")
        if coupon.get("busiType") == "ll01" and coupon.get("pCardType") == "001":
            candidates.append(coupon)
        elif wanted and wanted in name:
            candidates.append(coupon)
    if not candidates:
        raise RuntimeError(
            "target 2GB coupon not found; current coupons: "
            + ", ".join(str(c.get("stallName")) for c in coupons)
        )
    if wanted:
        exact = [c for c in candidates if wanted in str(c.get("stallName") or "")]
        if exact:
            candidates = exact
    target = candidates[0]
    print(
        "[target]",
        json.dumps(
            {
                k: target.get(k)
                for k in (
                    "stallName", "busiType", "pCardType", "cardVersion", "smsCheck",
                    "pCardNo", "activityId", "couponValue", "unitFormat",
                    "pCardTypeName", "provPcardType", "stallMin", "useChannel",
                )
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    return target


WEB_CHAT_UA = (
    "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)


def pcard_info(phone: str, pcard_no: str, pcard_type: str) -> dict:
    """查券详情：列表里的 smsCheck 常为 null，真实值在详情里。"""
    params = {
        "loginNo": phone, "channelId": "12", "batchId": "", "loginType": "0",
        "pcardPasswd": pcard_no, "pcardType": pcard_type, "provincode": "100",
    }
    result = post_gcm(f"v1/cust/pcardInfoQry/{user_id(phone)}", params)
    if str(result.get("retCode")) != "000000":
        return {}
    return result.get("data") or {}


def send_sms_native(phone: str, target: dict, detail: dict) -> None:
    """用页面原生 sendSms 发码。

    commonSms 在存在 aqjg_cmcc_month 时会走带 msgId 的 W 加密，
    本地难以复现；直接让页面自己的模块发码最稳。
    """
    from playwright.sync_api import sync_playwright

    payload = {
        "usechale": True,
        "msgType": "05",
        "pCardName": detail.get("stallName") or target.get("stallName") or "",
        "pcardNo": detail.get("pCardNo") or target.get("pCardNo"),
        "provPcardId": detail.get("stallId") or target.get("stallId") or "",
        "marketCode": detail.get("marketCode") or "",
        "ifProvSendMsg": "1",
        "busiActId": detail.get("activityId") or target.get("activityId") or "",
        "phoneNo": phone,
        "channel": "11",
        "provCardType": detail.get("provPcardType") or target.get("provPcardType") or "",
        "productEncodeId": detail.get("activityId") or target.get("activityId") or "",
    }
    print("[sms] native params", json.dumps(payload, ensure_ascii=False), flush=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            storage_state=str(state_path()), user_agent=WEB_CHAT_UA,
            viewport={"width": 412, "height": 915}, is_mobile=True, has_touch=True,
        )
        page = ctx.new_page()
        page.goto("https://touch.10086.cn/", wait_until="domcontentloaded", timeout=60000)
        for src in ["/i/mobile/pkg/requirepkg_42f85eb.js", "/i/mobile/pkg/requiretool_8ffd4c2.js"]:
            page.add_script_tag(url="https://touch.10086.cn" + src)
            page.wait_for_timeout(400)
        js = (
            "() => new Promise(resolve => {"
            "require(['/i/mobile/service/couponNew/model/newCoupon_8d8ed9e.js'], function(m){"
            "m.sendSms(%s, function(a){resolve('OK '+JSON.stringify(a))},"
            "function(a,b){resolve('ERR '+JSON.stringify([a,b]))});});})"
        ) % json.dumps(payload, ensure_ascii=False)
        result = page.evaluate(js)
        browser.close()
    print("[sms] native result", result, flush=True)
    if str(result).startswith("ERR"):
        raise RuntimeError(f"native sendSms failed: {result}")


def redeem_rights(phone: str, target: dict, uid: str, channel: str) -> dict:
    """权益券（qy01/004 等）兑换：走 /rightsCouponsUse。"""
    detail = pcard_info(phone, target.get("pCardNo"), target.get("pCardType"))
    sms_check = str(detail.get("smsCheck") or target.get("smsCheck") or "")
    goods_id = detail.get("stallId") or target.get("stallId") or ""
    print(f"[detail] smsCheck={sms_check} stallId={goods_id}", flush=True)

    code = ""
    if sms_check == "1":
        baseline = int(relay_latest().get("ts") or 0)
        if flag("SMS_CODES"):
            code = wait_sms_code(baseline, 1)
        else:
            if flag("DRY_RUN"):
                print("[dry-run] skip native sendSms", flush=True)
                return {"dry_run": True, "detail": detail}
            send_sms_native(phone, target, detail)
            code = wait_sms_code(baseline, int(env("SMS_TIMEOUT", "120")))
        print("[sms] code", code, flush=True)

    use_params = {
        "customerId": phone,
        "loginType": env("LOGIN_TYPE", "0"),
        "activityId": detail.get("activityId") or target.get("activityId") or "",
        "pcardPassword": detail.get("pCardNo") or target.get("pCardNo"),
        "busiType": str(detail.get("busiType") or target.get("busiType") or ""),
        "pcardType": str(detail.get("pCardType") or target.get("pCardType") or ""),
        "channelId": "12",
        "goodsId": goods_id,
        "smsCode": code,
    }
    print("[redeem] rights params", json.dumps(use_params, ensure_ascii=False), flush=True)
    if flag("DRY_RUN"):
        print("[dry-run] skip rightsCouponsUse", flush=True)
        return {"dry_run": True, "use_params": use_params}

    request_json("GET", f"v1/pay/getRiskToken/{uid}", {"token": ""})
    result = post_cbc(f"v1/cust/rightsCouponsUse/{uid}", use_params)
    ret = str(result.get("retCode"))
    if ret in ("000000", "0", "550023", "571001"):
        print("[redeem] RIGHTS SUCCESS", json.dumps(result, ensure_ascii=False)[:1000], flush=True)
    else:
        print("[redeem] RIGHTS FAILED", json.dumps(result, ensure_ascii=False)[:1000], flush=True)
    return result


def redeem(phone: str, wanted: str) -> dict:
    channel = env("CHANNEL", "11")
    coupons = query_coupons(phone)
    target = find_target(coupons, wanted)
    uid = user_id(phone)

    # 券类型分流：
    # - busiType=qy01 / pCardType=004 是权益券，走 /rightsCouponsUse，
    #   且 smsCheck!=1 时不发短信，直接带空 smsCode 兑换。
    # - busiType=ll01 / pCardType=001 是流量券，走 /flow/coupongive，需短信码。
    if str(target.get("busiType")) == "qy01" and str(target.get("pCardType")) in ("002", "003", "004", "005", "008"):
        return redeem_rights(phone, target, uid, channel)

    # 1. 风控预热（GET）
    request_json("GET", f"v1/pay/getRiskToken/{uid}", {"token": ""})

    # 2. 发短信验证码（POST /commonSms）
    pcard_name = (
        f"{target.get('couponValue') or ''}{target.get('unitFormat') or ''}"
        f"{target.get('pCardTypeName') or ''}"
    )
    sms_params = {
        "phoneNo": phone,
        "msgType": "03",
        "pcardName": pcard_name,
        "pcardNo": target.get("pCardNo"),
        "busiActId": target.get("activityId") or "",
        "useChannelId": channel,
        "busiType": target.get("provPcardType") or "",
        "productEncodeId": target.get("activityId") or "",
    }
    sms_params = {k: v for k, v in sms_params.items() if v not in (None, "") or k in ("phoneNo", "msgType")}
    print("[sms] params", json.dumps(sms_params, ensure_ascii=False), flush=True)
    if flag("DRY_RUN"):
        print("[dry-run] skip sendSms", flush=True)
        return {"dry_run": True, "sms_params": sms_params}

    baseline = int(relay_latest().get("ts") or 0)
    send_result = post_cbc(f"v1/cust/commonSms/{uid}", sms_params)
    if str(send_result.get("retCode")) not in ("000000", "0"):
        raise RuntimeError(f"sendSms failed: {send_result}")
    code = wait_sms_code(baseline, int(env("SMS_TIMEOUT", "120")))

    # 3. 确认兑换（POST /flow/coupongive），页面在调用前会再次预热风控。
    request_json("GET", f"v1/pay/getRiskToken/{uid}", {"token": ""})
    use_params = {
        "cardVersion": str(target.get("cardVersion") or "2"),
        "channel": channel,
        "payPhoneNo": phone,
        "pcardNo": target.get("pCardNo"),
        "phoneNo": phone,
        "smsCode": code,
        "wtAc": env("WT_AC"),
        "wtAcId": env("WT_AC_ID"),
        "smsCheck": str(target.get("smsCheck") or ""),
    }
    print("[redeem] params", json.dumps(use_params, ensure_ascii=False), flush=True)
    if flag("DRY_RUN"):
        print("[dry-run] skip cardFlowGive", flush=True)
        return {"dry_run": True, "code": code, "use_params": use_params}

    result = post_cbc(f"v1/cust/flow/coupongive/{uid}", use_params)
    ret = str(result.get("retCode"))
    if ret in ("000000", "0", "571001", "571101"):
        print("[redeem] SUCCESS", json.dumps(result, ensure_ascii=False)[:1000], flush=True)
    else:
        print("[redeem] FAILED", json.dumps(result, ensure_ascii=False)[:1000], flush=True)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", nargs="?", default="redeem", choices=["query", "redeem"])
    parser.add_argument("--phone", default=env("PHONE", "13691121203"))
    parser.add_argument("--want", default=env("TARGET_NAME", "2GB"))
    args = parser.parse_args()

    if args.mode == "query":
        items = query_coupons(args.phone)
        print(f"[query] count={len(items)}", flush=True)
        for idx, item in enumerate(items):
            print(
                idx,
                json.dumps(
                    {
                        k: item.get(k)
                        for k in (
                            "stallName", "busiType", "pCardType", "cardVersion",
                            "smsCheck", "pCardNo", "activityId", "couponValue",
                            "unitFormat", "pCardTypeName", "provPcardType",
                        )
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
        return

    try:
        redeem(args.phone, args.want)
    except RuntimeError as exc:
        if "coupon not found" in str(exc):
            # 本月已兑换过 / 还没领到券：正常跳过，不算失败
            print(f"[redeem] no target coupon, skip: {exc}", flush=True)
            return
        raise


if __name__ == "__main__":
    main()
