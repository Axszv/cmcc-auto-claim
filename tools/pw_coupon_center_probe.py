"""用 PC 浏览器登录移动统一认证，进入卡券中心并 dump 页面。

手机号使用本机 ADB 连接的测试手机，验证码直接从短信收件箱读取。
只登录和查看，不点击任何兑换按钮。
"""
from __future__ import annotations

import base64
import os
import re
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
ADB = str(ROOT / "tools" / "platform-tools" / "adb.exe")
PHONE = "13691121203"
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
    alpha = piece[:, :, 3]
    ys, xs = np.where(alpha > 10)
    if not len(xs):
        print("piece alpha empty", flush=True)
        return False
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    tpl = piece[y0:y1 + 1, x0:x1 + 1, :3]
    mask = alpha[y0:y1 + 1, x0:x1 + 1]
    res = cv2.matchTemplate(bg, tpl, cv2.TM_SQDIFF_NORMED, mask=mask)
    minv, _, minloc, _ = cv2.minMaxLoc(res)
    distance_natural = minloc[0] - x0
    scale = data["bgW"] / bg.shape[1]
    distance = distance_natural * scale
    print("slider match", minv, "natural", distance_natural, "drag", distance, flush=True)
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
    base = max((d for d, _ in adb_sms()), default=0)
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
            end = time.time() + 90
            while time.time() < end:
                hit = latest_code(adb_sms(), base)
                if hit:
                    _, code, text = hit
                    print("sms", code, text, flush=True)
                    break
                time.sleep(2)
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
        ctx.storage_state(path=str(ROOT / "tools" / "coupon_center_state.json"))
        text = page.inner_text("body")
        print("text", text[:2000].replace("\n", " | "), flush=True)
        page.screenshot(path=str(ROOT / "tools" / "coupon_center_probe.png"), full_page=True)
        (ROOT / "tools" / "coupon_center_probe.html").write_text(page.content(), encoding="utf-8")
        browser.close()


if __name__ == "__main__":
    main()
