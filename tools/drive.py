#!/usr/bin/env python3
"""交互式浏览器驱动：通过文件命令控制一个持久化的浏览器会话。

命令放到 tools/cmd/ 下（JSON 文件），结果写到 tools/out/<文件名>.json。
用途：人工参与登录时逐屏观察页面、填入验证码、定位真实按钮文案。
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

ENGINE = os.environ.get("DRIVE_ENGINE", "playwright").lower()
if ENGINE == "patchright":
    # patchright 抹掉了 CDP 特征，能过瑞数；配合系统 Edge 无需额外内核
    from patchright.sync_api import sync_playwright
else:
    from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
EVENTS: list[dict] = []
NETWORK: list[dict] = []
CMD_DIR = ROOT / "tools" / "cmd"
OUT_DIR = ROOT / "tools" / "out"
PROFILE_DIR = ROOT / ".profile"
SHOT_DIR = OUT_DIR / "screens"

CMD_DIR.mkdir(parents=True, exist_ok=True)
OUT_DIR.mkdir(parents=True, exist_ok=True)
SHOT_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)
UA = os.environ.get("DRIVE_UA") or DEFAULT_UA
MOBILE = os.environ.get("DRIVE_MOBILE", "1") == "1"
VIEWPORT = (
    {"width": 1280, "height": 900} if not MOBILE else {"width": 390, "height": 844}
)

STEALTH_JS = r"""
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN', 'zh', 'en'] });
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
window.chrome = window.chrome || { runtime: {} };
"""


def do_action(page, cmd: dict) -> object:
    action = cmd.get("action")

    if action == "goto":
        page.goto(cmd["url"], wait_until=cmd.get("wait_until", "domcontentloaded"),
                  timeout=int(cmd.get("timeout", 60000)))
        page.wait_for_timeout(int(cmd.get("wait", 2500)))
        return {"url": page.url, "title": page.title()}

    if action == "wait":
        page.wait_for_timeout(int(cmd.get("ms", 2000)))
        return {"url": page.url}

    if action == "screenshot":
        name = cmd.get("name") or "shot"
        path = SHOT_DIR / f"{name}.png"
        page.screenshot(path=str(path), full_page=bool(cmd.get("full_page", True)))
        return {"path": str(path)}

    if action == "dump":
        return {"url": page.url, "title": page.title(),
                "text": page.inner_text("body", timeout=8000)}

    if action == "html":
        return {"url": page.url, "html": page.content()[:int(cmd.get("limit", 200000))]}

    if action == "eval":
        return {"value": page.evaluate(cmd["js"])}

    if action == "fill":
        loc = page.locator(cmd["selector"]).first
        loc.fill(str(cmd.get("value", "")), timeout=8000)
        return {"filled": cmd["selector"]}

    if action == "click":
        loc = page.locator(cmd["selector"]).first
        loc.click(timeout=8000, force=bool(cmd.get("force", False)))
        page.wait_for_timeout(int(cmd.get("wait", 1200)))
        return {"clicked": cmd["selector"], "url": page.url}

    if action == "click_text":
        loc = page.get_by_text(cmd["text"], exact=bool(cmd.get("exact", True))).first
        loc.click(timeout=8000, force=bool(cmd.get("force", False)))
        page.wait_for_timeout(int(cmd.get("wait", 1500)))
        return {"clicked": cmd["text"], "url": page.url}

    if action == "cookies":
        return {"cookies": page.context.cookies()}

    if action == "storage":
        return {"localStorage": page.evaluate(
            "() => { const o={}; for(let i=0;i<localStorage.length;i++){const k=localStorage.key(i);o[k]=localStorage.getItem(k);} return o; }"
        )}

    if action == "scan":
        return {"targets": page.evaluate(r"""
          (args) => {
            const out=[];
            for (const el of document.body.querySelectorAll('*')) {
              const t=(el.innerText||'').replace(/\s+/g,'');
              if(!t||t.length>12) continue;
              let leaf=true;
              for(const c of el.children){ if((c.innerText||'').replace(/\s+/g,'')===t){leaf=false;break;} }
              if(!leaf) continue;
              const r=el.getBoundingClientRect();
              if(r.width<8||r.height<8) continue;
              out.push({tag:el.tagName, text:t, cls:el.className&&String(el.className).slice(0,80)});
            }
            return out.slice(0, args.limit||200);
          }
        """, {"limit": int(cmd.get("limit", 200))})}

    if action == "events":
        events = list(EVENTS)
        EVENTS.clear()
        return {"events": events[-int(cmd.get("limit", 200)):]}

    if action == "network":
        items = list(NETWORK)
        NETWORK.clear()
        return {"requests": items[-int(cmd.get("limit", 200)):]}

    if action == "close":
        return {"closing": True}

    if action == "slider":
        return solve_slider(page, cmd)

    raise ValueError(f"未知 action: {action}")


def solve_slider(page, cmd: dict) -> dict:
    """解 tianai-captcha 滑块：模板匹配算缺口 → 拟人拖动。"""
    import base64

    import cv2
    import numpy as np

    bg_sel = cmd.get("bg", ".bg-img-div img")
    piece_sel = cmd.get("piece", ".slider-img-div img")
    handle_sel = cmd.get("handle", ".slider-move-btn")

    # 用 canvas 读已加载的 img 像素：既不发新请求（避免服务端换图），
    # 也不会把背景合成进来（元素截图会带背景，导致匹配到 x=0）
    def grab(selector: str) -> tuple[bytes, float]:
        """返回 (PNG 字节, 显示尺寸/原始尺寸 的缩放比)。"""
        info = page.evaluate(
            """(sel) => {
                const el = document.querySelector(sel);
                if (!el || !el.complete) return null;
                const c = document.createElement('canvas');
                c.width = el.naturalWidth; c.height = el.naturalHeight;
                const ctx = c.getContext('2d');
                ctx.drawImage(el, 0, 0);
                return {
                    url: c.toDataURL('image/png'),
                    nw: el.naturalWidth,
                    cw: el.clientWidth || el.getBoundingClientRect().width
                };
            }""",
            selector,
        )
        if not info:
            raise RuntimeError(f"取图失败: {selector}")
        scale = (info["cw"] / info["nw"]) if info["nw"] else 1.0
        return base64.b64decode(info["url"].split(",", 1)[1]), scale

    bg_bytes, bg_scale = grab(bg_sel)
    piece_bytes, _ = grab(piece_sel)
    bg = cv2.imdecode(np.frombuffer(bg_bytes, np.uint8), cv2.IMREAD_COLOR)
    piece = cv2.imdecode(np.frombuffer(piece_bytes, np.uint8), cv2.IMREAD_UNCHANGED)
    if bg is None or piece is None:
        raise RuntimeError("图片解码失败")

    # 缺口是「变暗的拼图形状」，内容与拼图块不一致，模板匹配会跑偏。
    # 可靠做法：Canny 提轮廓 + matchShapes 找形状最像的那块。
    piece_gray = piece[:, :, 3] if piece.ndim == 3 and piece.shape[2] == 4 else None
    if piece_gray is None:
        raise RuntimeError("拼图块没有 alpha 通道")
    ys, xs = np.where(piece_gray > 10)
    if len(xs) == 0:
        raise RuntimeError("拼图块为空")
    mask = (piece_gray[ys.min():ys.max() + 1, xs.min():xs.max() + 1] > 10).astype(np.uint8) * 255
    pcs, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not pcs:
        raise RuntimeError("拼图块轮廓提取失败")
    piece_contour = max(pcs, key=cv2.contourArea)

    gray = cv2.cvtColor(bg, cv2.COLOR_BGR2GRAY)
    best: tuple[float, int] | None = None
    for lo, hi in ((30, 90), (50, 150), (20, 60), (40, 120)):
        edges = cv2.dilate(cv2.Canny(gray, lo, hi), np.ones((3, 3), np.uint8))
        cands, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in cands:
            area = cv2.contourArea(c)
            if area < 1500 or area > 40000:
                continue
            x, y, w, h = cv2.boundingRect(c)
            if abs(w - h) > 60:
                continue
            score = cv2.matchShapes(piece_contour, c, cv2.CONTOURS_MATCH_I1, 0)
            if best is None or score < best[0]:
                best = (float(score), int(x))

    if best is None:
        raise RuntimeError("没找到缺口轮廓")
    score, offset = best
    if offset <= 0:
        raise RuntimeError(f"缺口定位失败: {best}")

    # 识别结果在原图坐标系，换算成页面显示坐标
    offset = int(round(offset * bg_scale))

    # 合成 MouseEvent 驱动：tianai 监听的是 document 上的 mousedown/mousemove，
    # 实测 page.mouse 的移动没被它接管，合成事件反而有效
    transform = page.evaluate(
        """async (offset) => {
            const btn = document.querySelector('.slider-move-btn');
            const r = btn.getBoundingClientRect();
            const x0 = r.x + r.width / 2, y0 = r.y + r.height / 2;
            const sleep = (ms) => new Promise(res => setTimeout(res, ms));
            const fire = (type, x, y, target, buttons) => target.dispatchEvent(
                new MouseEvent(type, {
                    clientX: x, clientY: y, bubbles: true, cancelable: true,
                    view: window, button: 0, buttons: buttons
                })
            );
            fire('mousedown', x0, y0, btn, 1);
            await sleep(60);
            const steps = 32;
            for (let i = 1; i <= steps; i++) {
                const ratio = i / steps;
                const eased = 1 - Math.pow(1 - ratio, 3);
                fire('mousemove', x0 + offset * eased, y0 + (Math.random() * 2 - 1), document, 1);
                await sleep(6 + Math.random() * 10);
            }
            await sleep(80);
            fire('mouseup', x0 + offset, y0, document, 0);
            return getComputedStyle(btn).transform;
        }""",
        offset,
    )
    page.wait_for_timeout(2500)

    still = page.query_selector(".tianai-captcha-slider")
    visible = bool(still and still.bounding_box())
    return {
        "offset": offset,
        "score": round(float(score), 4),
        "transform": transform,
        "passed": not visible,
    }


def main() -> int:
    headless = os.environ.get("DRIVE_HEADLESS", "0") == "1"
    print(f"[driver] headless={headless} profile={PROFILE_DIR}", flush=True)

    launch_kwargs: dict = {
        "user_data_dir": str(PROFILE_DIR),
        "headless": headless,
        "viewport": VIEWPORT,
        "locale": "zh-CN",
        "timezone_id": "Asia/Shanghai",
    }
    if ENGINE == "patchright":
        launch_kwargs["channel"] = os.environ.get("DRIVE_CHANNEL", "msedge")
    else:
        launch_kwargs.update({
            "user_agent": UA,
            "device_scale_factor": 1 if not MOBILE else 2,
            "is_mobile": MOBILE,
            "has_touch": MOBILE,
            "args": ["--disable-blink-features=AutomationControlled", "--no-first-run"],
        })

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(**launch_kwargs)
        if ENGINE != "patchright":
            # patchright 自带指纹处理，再注入反而容易被识别
            context.add_init_script(STEALTH_JS)
        page = context.pages[0] if context.pages else context.new_page()
        page.on("dialog", lambda d: d.accept())

        # 页面自带的反调试脚本会检测 CDP 并直接掐掉页面（type = 6）。
        # 它只是防调试，不参与业务，拦掉后走正常的短信登录流程。
        if os.environ.get("BLOCK_GUARD", "1") == "1":
            page.route("**/devtoolGuard.auto.js", lambda route: route.abort())
            page.route("**/CM-GuardX/**", lambda route: route.abort())
        page.on("console", lambda m: EVENTS.append(
            {"type": "console", "level": m.type, "text": m.text[:800]}
        ))
        page.on("pageerror", lambda e: EVENTS.append(
            {"type": "pageerror", "text": str(e)[:1200]}
        ))
        page.on("requestfailed", lambda r: EVENTS.append(
            {"type": "requestfailed", "url": r.url[:250], "failure": str(r.failure)}
        ))
        page.on("response", lambda r: EVENTS.append(
            {"type": "http", "status": r.status, "url": r.url[:250]}
        ) if r.status >= 400 else None)

        def on_request(req):
            if req.resource_type in ("xhr", "fetch", "document"):
                NETWORK.append({
                    "method": req.method,
                    "url": req.url[:400],
                    "post": (req.post_data or "")[:600],
                    "headers": {k: v[:200] for k, v in req.headers.items()
                                if k.lower() in ("user-agent", "referer", "content-type",
                                                 "x-forwarded-for", "x-real-ip", "user-token",
                                                 "cookie")},
                })

        def on_response(resp):
            item = next((x for x in reversed(NETWORK) if x["url"] == resp.url[:400]), None)
            if item is not None:
                item["status"] = resp.status
                try:
                    item["body"] = resp.text()[:800]
                except Exception:
                    pass

        page.on("request", on_request)
        page.on("response", on_response)
        print("[driver] READY", flush=True)

        while True:
            # 不删除命令文件：用是否已有结果文件判断是否处理过，避免触发批量删除阈值
            files = [
                f for f in sorted(CMD_DIR.glob("*.json"))
                if not (OUT_DIR / f"{f.stem}.json").exists()
            ]
            if not files:
                time.sleep(0.4)
                continue

            for f in files:
                try:
                    cmd = json.loads(f.read_text(encoding="utf-8"))
                except Exception as exc:
                    (OUT_DIR / f"{f.stem}.json").write_text(
                        json.dumps({"ok": False, "error": f"bad command: {exc}"}, ensure_ascii=False),
                        encoding="utf-8",
                    )
                    continue

                result = {"id": f.stem, "ok": True, "data": None}
                try:
                    result["data"] = do_action(page, cmd)
                except Exception as exc:
                    result["ok"] = False
                    result["error"] = f"{type(exc).__name__}: {exc}"
                    result["trace"] = traceback.format_exc()[-1200:]

                (OUT_DIR / f"{f.stem}.json").write_text(
                    json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
                )

                if cmd.get("action") == "close":
                    context.close()
                    print("[driver] CLOSED", flush=True)
                    return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
