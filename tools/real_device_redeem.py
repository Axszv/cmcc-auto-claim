"""真机 ADB 自动兑换 2GB 流量兑换券（已按 136****1203 实测流程固化）。

流程：
1. 记录并设置常亮，避免中途息屏
2. 打开短信短链进入我的卡券
3. 上滑把 2GB 券移到屏幕中上部，避开底部悬浮广告
4. 点 2GB 券「去使用」-> 弹窗「获取验证码」
5. 从本机 ADB 短信收件箱读 6 位兑换码
6. 填码 -> 确定 -> 校验「兑换中」提示
7. finally 恢复手机常亮/超时设置
"""
from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADB = str(ROOT / "tools" / "platform-tools" / "adb.exe")
SERIAL = "14c6be35"
SHORT_URL = "https://dx.10086.cn/A/aIU7Gw"
PKG = "com.greenpoint.android.mc10086.activity"

# 1080x2340 真机坐标（2026-12-19 实测）
TAP_2GB_USE = (907, 995)
TAP_GET_CODE = (864, 1058)
TAP_CODE_INPUT = (432, 1923)
TAP_CONFIRM = (540, 2167)
TAP_KNOW = (540, 1235)


def sh(*args, timeout=30, check=False):
    return subprocess.run(
        [ADB, "-s", SERIAL, *args],
        capture_output=True, text=True, timeout=timeout, check=check,
    )


def tap(xy, tag=""):
    print(f"[tap] {tag or xy} {xy}", flush=True)
    sh("shell", "input", "tap", str(xy[0]), str(xy[1]))


def swipe_up():
    sh("shell", "input", "swipe", "540", "1900", "540", "500", "300")


def sms_rows():
    out = sh("shell", "content", "query", "--uri", "content://sms/inbox",
             "--projection", "date:address:body", "--sort", "date DESC", timeout=20).stdout
    rows = []
    for line in out.splitlines():
        dm = re.search(r"date=(\d+),", line)
        am = re.search(r"address=([^,]+),", line)
        bm = re.search(r"body=(.*)", line)
        if dm and bm:
            rows.append((int(dm.group(1)), am.group(1) if am else "", bm.group(1)))
    return rows


def wait_code(base, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        for date, addr, body in sms_rows():
            if date > base and "兑换" in body and "验证码" in body:
                m = re.search(r"(?<!\d)(\d{6})(?!\d)", body)
                if m:
                    print("[sms] code", m.group(1), "from", addr, flush=True)
                    return m.group(1)
        time.sleep(3)
    return ""


def main():
    orig_stay = sh("shell", "settings", "get", "global", "stay_on_while_plugged_in").stdout.strip()
    orig_timeout = sh("shell", "settings", "get", "system", "screen_off_timeout").stdout.strip()
    try:
        sh("shell", "settings", "put", "global", "stay_on_while_plugged_in", "7")
        sh("shell", "svc", "power", "stayon", "true")
        sh("shell", "input", "keyevent", "26")
        time.sleep(1)

        sh("shell", "am", "start", "-a", "android.intent.action.VIEW",
           "-d", SHORT_URL, "-p", PKG)
        time.sleep(5)
        swipe_up()
        time.sleep(2)

        tap(TAP_2GB_USE, "2gb-use")
        time.sleep(4)
        tap(TAP_CODE_INPUT, "code-input-focus")
        time.sleep(1)
        base = max((d for d, _, _ in sms_rows()), default=0)
        tap(TAP_GET_CODE, "get-code")
        code = wait_code(base)
        if not code:
            print("[redeem] no SMS code", flush=True)
            return 2

        tap(TAP_CODE_INPUT, "code-input")
        sh("shell", "input", "text", code)
        time.sleep(1)
        sh("shell", "input", "keyevent", "4")
        time.sleep(1)
        tap(TAP_CONFIRM, "confirm")
        time.sleep(6)

        rows = sms_rows()
        latest = rows[0][2] if rows else ""
        if "到账" in latest or "兑换中" in latest:
            print("[redeem] OK", latest[:160], flush=True)
            tap(TAP_KNOW, "know")
            return 0
        print("[redeem] result unverified, latest sms:", latest[:160], flush=True)
        return 1
    finally:
        sh("shell", "settings", "put", "global", "stay_on_while_plugged_in", orig_stay or "0")
        sh("shell", "svc", "power", "stayon", "false")
        if orig_timeout:
            sh("shell", "settings", "put", "system", "screen_off_timeout", orig_timeout)
        print("[restore] stay_on=", orig_stay, "timeout=", orig_timeout, flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
