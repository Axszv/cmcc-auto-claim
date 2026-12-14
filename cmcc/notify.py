"""可选的结果推送：企业微信机器人 / Server酱 / 任意接收 JSON 的 Webhook。"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request


def _build_payload(url: str, title: str, body: str) -> tuple[bytes, str]:
    if "qyapi.weixin.qq.com" in url:
        payload = {"msgtype": "text", "text": {"content": f"{title}\n{body}"}}
        return json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json"

    if "sctapi.ftqq.com" in url or "sc.ftqq.com" in url:
        form = urllib.parse.urlencode({"title": title, "desp": body}).encode("utf-8")
        return form, "application/x-www-form-urlencoded"

    payload = {"title": title, "text": body, "content": body}
    return json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json"


def notify(url: str | None, title: str, body: str, timeout: int = 10) -> bool:
    if not url:
        return False
    data, content_type = _build_payload(url, title, body)
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": content_type}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return 200 <= response.status < 300
    except Exception as exc:  # 推送失败不能影响主流程
        print(f"[warn] 推送失败: {exc}")
        return False
