#!/usr/bin/env python3
"""把登录态文件加密写回 GitHub Actions Secret（按手机号隔离）。

用法：
  python tools/sync_state_secret.py --file .bj_state.json --secret TYFREE_STATE_1203

可选：
  --baseline-sha SHA256   当前文件与基线相同则跳过写回（也可用环境变量 STATE_ORIG_SHA）

环境变量：
  GH_TOKEN / GITHUB_TOKEN  需要 repo secrets:write 权限（workflow 里用 GH_PAT）
  GITHUB_REPOSITORY        默认 Axszv/cmcc-auto-claim

写回失败只打印 [warn] 并返回 0，不中断领取流程（下次登录成功会再次写回）。
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

from nacl.public import PublicKey, SealedBox


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True, help="要保存的登录态文件（JSON）")
    ap.add_argument("--secret", default=os.environ.get("STATE_SECRET", ""), help="目标 GitHub Secret 名")
    ap.add_argument("--baseline-sha", default=os.environ.get("STATE_ORIG_SHA", ""),
                    help="恢复时的文件 sha256；相同则跳过写回")
    args = ap.parse_args()

    path = Path(args.file)
    name = args.secret
    if not name:
        print("[warn] sync_state_secret: --secret missing, skip", flush=True)
        return 0
    if not path.exists():
        print(f"[warn] sync_state_secret: {path} not found, skip", flush=True)
        return 0
    value = path.read_text(encoding="utf-8")
    if not value.strip():
        print(f"[warn] sync_state_secret: {path} is empty, skip", flush=True)
        return 0

    cur_sha = sha256_text(value)
    if args.baseline_sha and args.baseline_sha == cur_sha:
        print(f"[state] unchanged, skip secret write {name}", flush=True)
        return 0

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
    if not token:
        print("[warn] sync_state_secret: GH_TOKEN missing, skip", flush=True)
        return 0
    repo = os.environ.get("GITHUB_REPOSITORY", "Axszv/cmcc-auto-claim")
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "workbuddy",
        "Content-Type": "application/json",
    }
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/actions/secrets/public-key",
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            key = json.load(r)
        box = SealedBox(PublicKey(base64.b64decode(key["key"])))
        enc = base64.b64encode(box.encrypt(value.encode("utf-8"))).decode()
        body = json.dumps({"encrypted_value": enc, "key_id": key["key_id"]}).encode()
        put = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/actions/secrets/{name}",
            data=body,
            headers=headers,
            method="PUT",
        )
        with urllib.request.urlopen(put, timeout=20) as r:
            print(f"[state] secret refreshed {name} {r.status} ({len(value)} bytes)", flush=True)
    except Exception as exc:  # noqa: BLE001
        # GH_PAT 未配置或无 secrets:write 权限时不中断流程
        print(f"[warn] sync secret failed ({name}): {exc}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
