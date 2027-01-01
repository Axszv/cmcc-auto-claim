#!/usr/bin/env python3
"""北京移动体验官活动领取 CLI（已实测跑通）。

本地手动：
    python claim_bj.py --phone 136xxxxxxxx --sms stdin --captcha stdin

接短信转发服务（SmsForwarder / 自建 webhook）：
    python claim_bj.py --phone 136xxxxxxxx --sms http --sms-url http://127.0.0.1:8080/latest

短信接口约定：GET {url} 返回纯数字，或 {"code":"123456"} / {"sms":"123456"}。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from cmcc import bj_tyfree  # noqa: E402


def make_sms_provider(mode: str, url: str):
    def stdin_provider(label: str, timeout: int) -> str:
        print(f"\n>>> 请把「{label}」发给我（{timeout}s 内），直接输入回车：", flush=True)
        try:
            return input().strip()
        except EOFError:
            return ""

    def http_provider(label: str, timeout: int) -> str:
        print(f"\n>>> 等待「{label}」从 {url} 推送…", flush=True)
        # 启动时先记一次 relay 最新 ts，只接受之后到达的码，避免拿到旧码
        baseline = 0
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
                "Accept": "application/json,text/plain,*/*",
                "Referer": "https://sms.axs.dpdns.org/",
            })
            with urllib.request.urlopen(req, timeout=8) as resp:
                first = json.loads(resp.read().decode("utf-8", "ignore"))
                baseline = int(first.get("ts") or 0)
        except Exception:
            pass
        print(f"    baseline ts={baseline}", flush=True)
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                req2 = urllib.request.Request(url, headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
                    "Accept": "application/json,text/plain,*/*",
                    "Referer": "https://sms.axs.dpdns.org/",
                })
                with urllib.request.urlopen(req2, timeout=8) as resp:
                    raw = resp.read().decode("utf-8", "ignore").strip()
                data = json.loads(raw) if raw.startswith("{") else {}
                ts = int(data.get("ts") or 0)
                code = extract_code(raw)
                # 有 ts 时必须严格大于基线；没有 ts 的旧接口退回只认 4/6 位码
                if code and (ts > baseline if baseline and ts else True):
                    print(f"    收到：{code} ts={ts}", flush=True)
                    return code
            except Exception as exc:
                print(f"    [warn] 拉取失败：{exc}", flush=True)
            time.sleep(3)
        return ""

    def extract_code(raw: str) -> str:
        if not raw:
            return ""
        if raw.isdigit() and len(raw) in (4, 6, 8):
            return raw
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            m = re.search(r"\b(\d{6})\b", raw)
            return m.group(1) if m else ""
        if isinstance(data, dict):
            for key in ("code", "sms", "text", "content", "msg"):
                val = str(data.get(key) or "")
                m = re.search(r"\b(\d{6})\b", val)
                if m:
                    return m.group(1)
        m = re.search(r"\b(\d{6})\b", raw)
        return m.group(1) if m else ""

    return stdin_provider if mode == "stdin" else http_provider


def make_captcha_solver(mode: str):
    def stdin_solver(path: Path) -> str:
        print(f"\n>>> 图形验证码已保存：{path}", flush=True)
        print("    打开图片算一下算术题，把结果填进来：", flush=True)
        try:
            return input().strip()
        except EOFError:
            return ""

    def ocr_solver(path: Path) -> str:
        try:
            from cmcc.captcha import solve_math_captcha  # 可选依赖
        except Exception:
            return stdin_solver(path)
        return solve_math_captcha(path)

    return ocr_solver if mode == "ocr" else stdin_solver


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phone", default=os.environ.get("CMCC_BJ_PHONE", ""))
    parser.add_argument("--sms", choices=["stdin", "http"], default="stdin")
    parser.add_argument("--sms-url", default=os.environ.get("CMCC_SMS_URL", ""))
    parser.add_argument("--captcha", choices=["stdin", "ocr"], default="stdin")
    parser.add_argument("--engine", choices=["patchright", "camoufox", "playwright"], default="patchright")
    parser.add_argument("--channel", default="msedge", help="patchright 用的浏览器通道")
    parser.add_argument("--exe", default=os.environ.get("CAMOUFOX_EXECUTABLE_PATH", ""),
                        help="camoufox 可执行文件（留空自动下载）")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--state", default=str(ROOT / ".bj_state.json"), help="登录态缓存文件")
    parser.add_argument("--out", default=str(ROOT / "artifacts"))
    parser.add_argument("--profile", default="",
                        help="浏览器 profile 目录（留空按手机号隔离）")
    parser.add_argument("--probe", action="store_true",
                        help="探测模式：走到二次验证页点发码，记录 sendDXSMS 状态后停止，绝不领取")
    parser.add_argument("--mobile", action="store_true",
                        help="移动端模拟：手机 UA / 390x844 / 触摸")
    parser.add_argument("--cdp", default="",
                        help="连接到已启动浏览器的 CDP 地址（如 http://127.0.0.1:9222）")
    args = parser.parse_args()

    if not args.phone:
        print("[error] 需要 --phone 或环境变量 CMCC_BJ_PHONE")
        return 1

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    state_path = Path(args.state)

    sms_provider = make_sms_provider(args.sms, args.sms_url)
    captcha_solver = make_captcha_solver(args.captcha)

    state_exists = state_path.exists()
    if state_exists:
        print(f"[info] 复用登录态 {state_path}", flush=True)

    marker = Path(".state_refreshed")
    try:
        marker.unlink()
    except FileNotFoundError:
        pass

    def run_on(context, page):
        page.set_default_timeout(20000)
        result = None
        try:
            result = bj_tyfree.run(page, args.phone, out_dir, captcha_solver, sms_provider,
                                   probe=args.probe)
            return result
        finally:
            bj_tyfree.save_state(context, state_path)
            if result is not None and getattr(result, "fresh_login", False):
                marker.write_text(str(state_path), encoding="utf-8")
                print("[state] fresh login succeeded, state saved for secret sync", flush=True)

    if args.engine == "patchright":
        # 2026-12-14 实测成功的确切配置（tools/patchright_probe.py）：
        #   patchright + launch_persistent_context + channel=msedge + headless=False
        # patchright 抹掉 Runtime.enable 等 CDP 特征，瑞数检测不到。
        # 关键：必须用 persistent_context，不能用 launch()+new_context()；
        #       且不能用 page.route()（会启用 CDP Fetch 域被瑞数抓到）。
        from patchright.sync_api import sync_playwright

        # 按手机号隔离 profile：否则多号共用登录态，
        # 用 6912 跑时会带着 1203 的 cookie，误判成"本月已领"。
        # 命名 browser-profile 而非 edge-profile：线上用的是 chromium channel。
        profile_dir = Path(args.profile) if args.profile else ROOT / f".browser-profile-{args.phone}"
        launch_kwargs: dict = {
            "user_data_dir": str(profile_dir),
            "headless": args.headless,
            "viewport": {"width": 1280, "height": 900},
            "locale": "zh-CN",
            "timezone_id": "Asia/Shanghai",
            "channel": args.channel,
        }
        if args.mobile:
            # 移动端模拟：手机真实浏览器能过 sendDXSMS，桌面 Edge 400。
            launch_kwargs.update({
                "viewport": {"width": 390, "height": 844},
                "user_agent": ("Mozilla/5.0 (Linux; Android 13; Pixel 7) "
                               "AppleWebKit/537.36 (KHTML, like Gecko) "
                               "Chrome/158.0.0.0 Mobile Safari/537.36 EdgA/158.0.0.0"),
                "is_mobile": True,
                "has_touch": True,
                "device_scale_factor": 2,
            })
        with sync_playwright() as p:
            if args.cdp:
                # 连接手动启动的 Edge（--remote-debugging-port=9222），
                # 浏览器启动参数干净，没有 Playwright launch 的自动化标记。
                browser = p.chromium.connect_over_cdp(args.cdp)
                context = browser.contexts[0]
                page = context.pages[0] if context.pages else context.new_page()
                result = run_on(context, page)
                browser.close()
            else:
                context = p.chromium.launch_persistent_context(**launch_kwargs)
                page = context.pages[0] if context.pages else context.new_page()
                # 注意：不能用 page.route()——会启用 CDP Fetch 域被瑞数抓到白屏。
                # 12-14 成功正是因为没在体验官页用 route（README 第7条）。
                result = run_on(context, page)
                context.close()
    elif args.engine == "camoufox":
        from camoufox.sync_api import Camoufox

        cam_kwargs: dict = {
            "headless": args.headless,
            "locale": "zh-CN",
            "os": "windows" if sys.platform.startswith("win") else "linux",
            "humanize": True,
        }
        if args.exe:
            cam_kwargs["executable_path"] = args.exe
        with Camoufox(**cam_kwargs) as browser:
            ctx_kwargs: dict = {"locale": "zh-CN"}
            if state_exists:
                ctx_kwargs["storage_state"] = str(state_path)
            context = browser.new_context(**ctx_kwargs)
            page = context.new_page()
            result = run_on(context, page)
    else:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=args.headless)
            ctx_kwargs: dict = {
                "viewport": {"width": 1280, "height": 900},
                "locale": "zh-CN",
                "timezone_id": "Asia/Shanghai",
                "user_agent": "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
            }
            if state_exists:
                ctx_kwargs["storage_state"] = str(state_path)
            context = browser.new_context(**ctx_kwargs)
            page = context.new_page()
            result = run_on(context, page)
            browser.close()

    print("\n" + "=" * 50)
    if result.ok:
        print("结果： ✅ 成功")
    elif result.stage == "activity_ended":
        print("结果： ⏭️ 活动已结束/下线/改版，跳过（非失败）")
    elif result.stage == "already_claimed":
        # 本月已领是正常状态，不是流程失败：整条链路已跑到结果弹窗。
        print("结果： ⏭️ 本月已领取，跳过（流程本身正常）")
    else:
        print(f"结果： ❌ 失败（{result.stage}）")
    if result.message:
        print("说明：", result.message)
    for step in result.steps:
        print("  ·", step)
    if result.screenshot:
        print("截图：", result.screenshot)
    # 只有真实办理成功（走完二次接码、结果页显示办理成功）才返回 0。
    # already_claimed 是"本月已领跳过"，不是领取成功——返回 3 明确区分，
    # 避免把"没领到"误报成成功。
    if result.ok:
        return 0
    if result.stage == "already_claimed":
        return 3
    if result.stage == "activity_ended":
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
