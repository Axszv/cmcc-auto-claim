"""从 Cloudflare Worker 读取短信验证码（SmsForwarder -> Worker -> Actions）。

免费、国内直连走自定义域名，环境变量：
    CMCC_SMS_URL    Worker 地址，默认 https://sms.axs.dpdns.org
    CMCC_SMS_TOKEN  与 Worker secret RELAY_TOKEN 一致
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request


class ImapSmsProvider:
    """保持类名兼容旧调用；实际走 HTTP。"""

    def __init__(self) -> None:
        self.url = (os.environ.get("CMCC_SMS_URL") or "https://sms.axs.dpdns.org").rstrip("/")
        self.token = os.environ.get("CMCC_SMS_TOKEN", "")

    def configured(self) -> bool:
        return bool(self.token)

    def _get(self, path: str, params: dict[str, str] | None = None) -> dict:
        query = urllib.parse.urlencode(params or {})
        target = f"{self.url}{path}" + (f"?{query}" if query else "")
        req = urllib.request.Request(target, headers={"User-Agent": "cmcc-auto-claim/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def wait_for_code(self, label: str, timeout: int = 300, after_ts: int = 0) -> str | None:
        """等待一条比 after_ts 新的短信码。"""
        if not self.configured():
            raise RuntimeError("未配置 CMCC_SMS_TOKEN")

        deadline = time.time() + timeout
        print(f"[sms] 等待「{label}」，只接受 ts>{after_ts} 的新短信", flush=True)
        while time.time() < deadline:
            try:
                data = self._get(
                    "/latest", {"token": self.token}
                )
                ts = int(data.get("ts") or 0)
                code = str(data.get("code") or "")
                if ts > after_ts and len(code) == 6 and code.isdigit():
                    print(f"[sms] 收到 {label}: {code} (ts={ts})", flush=True)
                    return code
            except urllib.error.HTTPError as exc:
                if exc.code not in (404, 401):
                    print(f"[sms] HTTP {exc.code}", flush=True)
            except Exception as exc:
                print(f"[sms] 轮询异常: {type(exc).__name__}: {exc}", flush=True)
            time.sleep(3)
        return None
