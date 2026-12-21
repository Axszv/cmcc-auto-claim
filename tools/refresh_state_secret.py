"""把刷新后的卡券登录态写回同名 GitHub Secret。

ensure_login.py 发生重登后会在仓库根目录写 `.ensure_login_refreshed`，
workflow 检测到该文件就调用本脚本，把新的 tools/coupon_center_state.json
加密写回 STATE_SECRET（COUPON_STATE_JSON / COUPON_STATE_6912 / COUPON_STATE_8743）。
"""
from __future__ import annotations

import base64
import json
import os
import urllib.request

from nacl.public import PublicKey, SealedBox


def main() -> None:
    token = os.environ["GH_TOKEN"]
    repo = os.environ.get("GITHUB_REPOSITORY", "Axszv/cmcc-auto-claim")
    name = os.environ.get("STATE_SECRET") or "COUPON_STATE_JSON"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "workbuddy",
        "Content-Type": "application/json",
    }
    try:
        key = json.load(urllib.request.urlopen(urllib.request.Request(
            f"https://api.github.com/repos/{repo}/actions/secrets/public-key",
            headers=headers), timeout=20))
        value = open("tools/coupon_center_state.json", encoding="utf-8").read()
        box = SealedBox(PublicKey(base64.b64decode(key["key"])))
        enc = base64.b64encode(box.encrypt(value.encode())).decode()
        body = json.dumps({"encrypted_value": enc, "key_id": key["key_id"]}).encode()
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/actions/secrets/{name}",
            data=body, headers=headers, method="PUT")
        with urllib.request.urlopen(req, timeout=20) as r:
            print("secret refreshed", name, r.status)
    except Exception as exc:  # noqa: BLE001
        # GITHUB_TOKEN 不能管理 secrets（需 PAT，secret 名 GH_PAT）；
        # 写回失败不中断流程，下次运行 ensure_login 会再次自动重登。
        print(f"[warn] refresh secret failed (set GH_PAT to enable): {exc}", flush=True)


if __name__ == "__main__":
    main()
