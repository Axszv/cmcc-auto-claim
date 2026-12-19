"""把本机 ADB 手机的新验证码实时转发到 SMS relay 的指定 account。

用途：GitHub Actions 里的 Redroid 无法直接读用户手机短信，本地这台机器
通过 ADB 读短信后 POST 到 /ingest?account=<account>，工作流按同名 account 轮询。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADB = str(ROOT / "tools" / "platform-tools" / "adb.exe")
RELAY = "https://sms.axs.dpdns.org"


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


def extract_code(text):
    m = re.search(r"(?:验证码|随机码|密码|code)[^\d]{0,8}(\d{6})(?!\d)", text, re.I)
    if m:
        return m.group(1)
    m = re.search(r"(?<!\d)\d{6}(?!\d)", text)
    return m.group(1) if m else ""


def post(token, account, text, sender=""):
    url = RELAY + "/ingest?" + urllib.parse.urlencode({"account": account})
    data = json.dumps({"token": token, "text": text, "from": sender}).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read().decode()[:200]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--account", default="test")
    ap.add_argument("--token", default="")
    ap.add_argument("--duration", type=int, default=900)
    args = ap.parse_args()

    token = args.token or (ROOT / "tools" / "relay-token.txt").read_text(encoding="utf-8").strip()
    base = max((d for d, _ in adb_sms()), default=0)
    print("baseline", base, "account", args.account, flush=True)

    end = time.time() + args.duration
    while time.time() < end:
        try:
            for date, body in adb_sms():
                if date <= base:
                    continue
                base = date
                code = extract_code(body)
                if not code:
                    continue
                print("new sms", date, code, flush=True)
                try:
                    print("post", post(token, args.account, body), flush=True)
                except Exception as e:
                    print("post err", e, flush=True)
        except Exception as e:
            print("adb err", e, flush=True)
        time.sleep(2)


if __name__ == "__main__":
    main()
