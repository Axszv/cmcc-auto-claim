"""账号列表解析。

优先读 `CMCC_ACCOUNTS_JSON`（裸 JSON 或 base64），结构：

    [
      {"name": "主号", "phone_tail": "8888", "cookie_bj": "...", "cookie_coc": "..."},
      {"name": "副卡", "phone_tail": "6666", "storage_state": {...}}
    ]

没配就退回旧版的单账号环境变量，保证已有部署不炸。
"""

from __future__ import annotations

import json
import os

from cmcc.browser import unwrap_blob

ACCOUNT_FIELDS = ("cookie_bj", "cookie_coc", "storage_state")


def _normalize(item: dict, index: int) -> dict:
    account = {
        "id": str(item.get("id") or f"acc{index}"),
        "name": str(item.get("name") or f"账号{index}"),
        "phone_tail": str(item.get("phone_tail") or ""),
    }
    for key in ACCOUNT_FIELDS:
        value = item.get(key) or ""
        account[key] = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if not account["storage_state"]:
        account["storage_state"] = item.get("storage_state_b64") or ""
    return account


def load_accounts() -> list[dict]:
    raw = (os.environ.get("CMCC_ACCOUNTS_JSON") or "").strip()
    if raw:
        try:
            data = json.loads(unwrap_blob(raw))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"[error] CMCC_ACCOUNTS_JSON 不是合法 JSON：{exc}")
        if isinstance(data, dict):
            data = data.get("accounts") or []
        if isinstance(data, list):
            accounts = [_normalize(item, i) for i, item in enumerate(data, 1) if isinstance(item, dict)]
            if accounts:
                return accounts

    # 兼容旧版单账号变量
    legacy = {
        "cookie_bj": os.environ.get("CMCC_COOKIE_BJ") or "",
        "cookie_coc": os.environ.get("CMCC_COOKIE_COC") or "",
        "storage_state": os.environ.get("CMCC_STORAGE_STATE_B64") or "",
    }
    if any(legacy.values()):
        return [_normalize({"name": "主号", **legacy}, 1)]

    return []
