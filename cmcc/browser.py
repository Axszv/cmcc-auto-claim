"""浏览器上下文构建：移动端伪装 + 凭证注入。

凭证支持三种粘贴格式，全部通过环境变量传入，不落盘：
  1. Cookie 请求头原串        "JSESSIONID=xxx; UID=xxx"
  2. Cookie-Editor 导出的 JSON 数组
  3. Playwright storage_state JSON  {"cookies": [...], "origins": [...]}
以上任一格式都可以再套一层 base64（方便塞进 Secret）。
"""

from __future__ import annotations

import base64
import json
from typing import Any

from playwright.sync_api import BrowserContext, Playwright

MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)

# 抹掉最容易被 WAF / 反爬脚本识别的几个自动化特征
STEALTH_JS = r"""
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN', 'zh', 'en'] });
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
window.chrome = window.chrome || { runtime: {} };
if (window.navigator.permissions && window.navigator.permissions.query) {
  const orig = window.navigator.permissions.query.bind(window.navigator.permissions);
  window.navigator.permissions.query = (p) =>
    p && p.name === 'notifications'
      ? Promise.resolve({ state: Notification.permission })
      : orig(p);
}
"""

LAUNCH_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--disable-features=IsolateOrigins,site-per-process",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-dev-shm-usage",
]


def _norm_samesite(value: Any) -> str:
    text = str(value or "").strip().capitalize()
    return text if text in ("Strict", "Lax", "None") else "Lax"


def _normalize_cookie(item: dict, default_domain: str) -> dict:
    """把 Cookie-Editor / storage_state 的 cookie 统一成 Playwright 需要的形状。"""
    expires = item.get("expirationDate", item.get("expires", -1))
    try:
        expires = float(expires)
    except (TypeError, ValueError):
        expires = -1.0
    return {
        "name": item["name"],
        "value": item.get("value", ""),
        "domain": item.get("domain") or default_domain,
        "path": item.get("path") or "/",
        "expires": expires,
        "httpOnly": bool(item.get("httpOnly", False)),
        "secure": bool(item.get("secure", True)),
        "sameSite": _norm_samesite(item.get("sameSite")),
    }


def _parse_cookie_header(raw: str, domain: str) -> list[dict]:
    cookies = []
    for chunk in raw.split(";"):
        chunk = chunk.strip()
        if not chunk or "=" not in chunk:
            continue
        name, _, value = chunk.partition("=")
        name, value = name.strip(), value.strip()
        if not name:
            continue
        cookies.append(
            {
                "name": name,
                "value": value,
                "domain": domain,
                "path": "/",
                "expires": -1.0,
                "httpOnly": False,
                "secure": True,
                "sameSite": "Lax",
            }
        )
    return cookies


def unwrap_blob(text: str) -> str:
    """如果整段内容是 base64（常见于塞进 Secret），先解码；否则原样返回。"""
    stripped = text.strip()
    if stripped.startswith(("{", "[")) or ";" in stripped or "=" not in stripped:
        return stripped
    try:
        decoded = base64.b64decode(stripped + "=" * (-len(stripped) % 4)).decode("utf-8")
    except Exception:
        return stripped
    return decoded if decoded.strip().startswith(("{", "[")) else stripped


def load_credential(raw: str | None, default_domain: str) -> dict | None:
    """把任意受支持格式的凭证转成 storage_state 结构。"""
    if not raw or not raw.strip():
        return None

    text = unwrap_blob(raw)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        cookies = _parse_cookie_header(text, default_domain)
        return {"cookies": cookies, "origins": []} if cookies else None

    if isinstance(data, dict):
        if "cookies" in data:
            return {
                "cookies": [_normalize_cookie(c, default_domain) for c in data.get("cookies") or []],
                "origins": data.get("origins") or [],
            }
        return None

    if isinstance(data, list):
        return {
            "cookies": [_normalize_cookie(c, default_domain) for c in data],
            "origins": [],
        }

    return None


def build_context(p: Playwright, credential: dict | None, headless: bool = True) -> BrowserContext:
    browser = p.chromium.launch(headless=headless, args=LAUNCH_ARGS)
    context = browser.new_context(
        user_agent=MOBILE_UA,
        viewport={"width": 390, "height": 844},
        device_scale_factor=3,
        is_mobile=True,
        has_touch=True,
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
        extra_http_headers={"Accept-Language": "zh-CN,zh;q=0.9"},
    )
    context.add_init_script(STEALTH_JS)
    if credential and credential.get("cookies"):
        context.add_cookies(credential["cookies"])
    if credential and credential.get("origins"):
        # 部分页面把 User-Token 放在 localStorage，需按 origin 精确注入，避免污染其他域
        mapping: dict[str, dict[str, str]] = {}
        for origin in credential["origins"]:
            origin_url = origin.get("origin")
            if not origin_url:
                continue
            mapping[origin_url] = {
                kv["name"]: kv["value"] for kv in origin.get("localStorage") or []
            }
        if mapping:
            script = (
                "(() => { const m = %s; const items = m[location.origin]; if (!items) return; "
                "try { for (const k in items) localStorage.setItem(k, items[k]); } catch (e) {} })();"
                % json.dumps(mapping, ensure_ascii=False)
            )
            context.add_init_script(script)
    return context
