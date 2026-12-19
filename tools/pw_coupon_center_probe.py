"""用 PC 浏览器登录移动统一认证，进入卡券中心并 dump 页面。

手机号使用本机 ADB 连接的测试手机，验证码直接从短信收件箱读取。
只登录和查看，不点击任何兑换按钮。
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
ADB = str(ROOT / "tools" / "platform-tools" / "adb.exe")
PHONE = os.environ.get("PHONE", "13691121203")
STATE_OUT = os.environ.get("STATE_OUT", str(ROOT / "tools" / "coupon_center_state.json"))
URL = (
    "https://touch.10086.cn/i/mobile/mycoupons.html"
    "?pageId=99992208111531147&channelId=P00000004912"
)
UA = (
    "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)


def adb_sms():
    out = subprocess.check_output(
        [ADB, "shell", "content", "query", "--uri", "content://sms/inbox"],
        text=True,
        errors="ignore",
        timeout=20,
    )
    rows = []
    for line in out.splitlines():
        dm = re.search(r"date=(\d+),", line)
        bm = re.search(r"body=(.*)", line)
        if dm and bm:
            rows.append((int(dm.group(1)), bm.group(1)))
    return rows


RELAY_TOKEN = (ROOT / "tools" / "relay-token.txt").read_text(encoding="utf-8").strip()


def relay_latest():
    url = "https://sms.axs.dpdns.org/latest?" + urllib.parse.urlencode({"token": RELAY_TOKEN})
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
        "Accept": "application/json,text/plain,*/*",
        "Referer": "https://sms.axs.dpdns.org/",
    })
    for _ in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except Exception as e:
            print("relay err", e, flush=True)
            time.sleep(2)
    return {}


def latest_code(rows, base):
    for date, body in reversed(rows):
        if date <= base:
            continue
        m = re.search(r"验证码[为：:\s]*(\d{6})", body)
        if m:
            return date, m.group(1), body[:120]
    return None


def solve_slider(page):
    data = page.evaluate("""() => ({
        bg: document.querySelector('#tianai-captcha-slider-bg-img')?.src || '',
        piece: document.querySelector('#tianai-captcha-slider-move-img')?.src || '',
        bgW: document.querySelector('#tianai-captcha-slider-bg-img')?.getBoundingClientRect().width || 300
    })""")
    if not data["bg"] or not data["piece"]:
        print("no slider images", flush=True)
        return False
    bg = cv2.imdecode(np.frombuffer(base64.b64decode(data["bg"].split(",", 1)[1]), np.uint8), cv2.IMREAD_COLOR)
    piece = cv2.imdecode(np.frombuffer(base64.b64decode(data["piece"].split(",", 1)[1]), np.uint8), cv2.IMREAD_UNCHANGED)
    Path(".work").mkdir(exist_ok=True)
    cv2.imwrite(str(Path(".work") / "slider_bg.png"), bg)
    cv2.imwrite(str(Path(".work") / "slider_piece.png"), piece)
    alpha = piece[:, :, 3]
    ys, xs = np.where(alpha > 10)
    if not len(xs):
        print("piece alpha empty", flush=True)
        return False
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    # 用颜色分割找背景图里的灰色缺口；模板匹配拿蓝色拼图配灰色缺口会偏
    hsv = cv2.cvtColor(bg, cv2.COLOR_BGR2HSV)
    gray = ((hsv[:, :, 1] < 40) & (hsv[:, :, 2] > 80) & (hsv[:, :, 2] < 190)).astype(np.uint8) * 255
    n, lab, stats, _ = cv2.connectedComponentsWithStats(gray, 8)
    gap_x = None
    best = 0
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if 1000 < area < 6500 and 50 < w < 130 and 50 < h < 130 and area > best:
            best = area
            gap_x = x
    if gap_x is None:
        print("gap not found", [(int(stats[i][0]), int(stats[i][1]), int(stats[i][2]), int(stats[i][3]), int(stats[i][4])) for i in range(1, n) if stats[i][4] > 500], flush=True)
        return False
    scale = data["bgW"] / bg.shape[1]
    distance = (gap_x - x0) * scale
    print("gap", gap_x, "piece_x0", x0, "drag", distance, flush=True)
    if distance <= 0 or distance > 260:
        print("slider distance invalid", flush=True)
        return False
    btn = page.locator("#tianai-captcha-slider-move-btn")
    box = btn.bounding_box()
    sx, sy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(sx, sy)
    page.mouse.down()
    page.mouse.move(sx + distance, sy, steps=40)
    page.wait_for_timeout(500)
    page.mouse.up()
    page.wait_for_timeout(3000)
    ok = page.evaluate("() => document.querySelector('#codeResult')?.value")
    print("slider result", ok, flush=True)
    return str(ok).lower() == "true"


def main():
    base = int(relay_latest().get("ts") or 0)
    try:
        base = max(base, max((d for d, _ in adb_sms()), default=0))
    except Exception:
        pass
    print("sms baseline", base, flush=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent=UA,
            viewport={"width": 412, "height": 915},
            is_mobile=True,
            has_touch=True,
        )
        page = ctx.new_page()
        page.goto(URL, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_selector("#p_phone", timeout=30000)
        page.fill("#p_phone", PHONE)
        code = os.environ.get("CODE")
        if code:
            print("use provided code", code, flush=True)
        else:
            page.click("#getSMSpwd")
            print("clicked get SMS", flush=True)
            page.wait_for_timeout(2000)
            if page.locator("#tianai-captcha").count():
                solve_slider(page)
                page.wait_for_timeout(3000)
            end = time.time() + 120
            while time.time() < end:
                try:
                    hit = latest_code(adb_sms(), base)
                except Exception:
                    hit = None
                if hit:
                    _, code, text = hit
                    print("sms adb", code, text, flush=True)
                    break
                rec = relay_latest()
                ts = int(rec.get("ts") or 0)
                c = str(rec.get("code") or "")
                if ts > base and re.fullmatch(r"\d{6}", c):
                    code = c
                    print("sms relay", code, str(rec.get("text", ""))[:120], flush=True)
                    break
                time.sleep(3)
        if not code:
            print("NO CODE", flush=True)
            browser.close()
            return

        page.evaluate("""() => {
            ['fw','xx'].forEach(id => {
                const e = document.getElementById(id);
                if (e) { e.classList.remove('check_unchk'); e.classList.add('check_chk'); }
            });
        }""")
        page.fill("#p_sms", code)
        page.click("#submit_bt")
        page.wait_for_timeout(12000)
        print("url", page.url, flush=True)
        print("title", page.title(), flush=True)
        if "h.app.coc" in page.url:
            print("app redirect, retry original URL", flush=True)
            try:
                page.goto(URL, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(8000)
                print("retry url", page.url, flush=True)
            except Exception as e:
                print("retry err", e, flush=True)
        ctx.storage_state(path=STATE_OUT)
        print("state saved", STATE_OUT, flush=True)
        ck = ctx.cookies("https://touch.10086.cn")
        print("cookies", [(c["name"], c["value"][:40]) for c in ck], flush=True)
        for u in [
            "https://touch.10086.cn/v1/cust/couponQry/",
            "https://touch.10086.cn/v1/cust/couponTypeQry/",
        ]:
            try:
                r = ctx.request.get(u, headers={
                    "Referer": URL,
                    "Origin": "https://touch.10086.cn",
                    "X-Requested-With": "XMLHttpRequest",
                }, timeout=30000)
                body = r.text()
                print("api", u, r.status, body[:800].replace("\n", " "), flush=True)
            except Exception as e:
                print("api err", u, e, flush=True)
        text = page.inner_text("body")
        print("text", text[:2000].replace("\n", " | "), flush=True)
        page.screenshot(path=str(ROOT / "tools" / "coupon_center_probe.png"), full_page=True)
        (ROOT / "tools" / "coupon_center_probe.html").write_text(page.content(), encoding="utf-8")
        browser.close()


if __name__ == "__main__":
    main()
