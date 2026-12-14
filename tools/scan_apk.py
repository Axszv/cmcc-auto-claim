#!/usr/bin/env python3
"""在 APK 的 dex / assets 里搜索关键词，定位活动入口。"""

from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

APK = Path(r"H:/CM10086_android_V12.5.9_20261130192559130.apk")

KEYWORDS = [
    "ageFeedback", "ageFeeRevision", "tyFreePro", "体验官",
    "网龄", "成长计划", "growth/query", "templatePrize",
    "service.bj.10086.cn", "dev.coc.10086.cn", "obsp.coc.10086.cn",
]

# 可打印 ASCII + UTF-8 中文都按原样扫，够用
TEXT_EXT = {".js", ".json", ".html", ".xml", ".txt", ".jsbundle", ".data", ".cfg", ""}


def scan_bytes(name: str, data: bytes) -> list[tuple[str, bytes]]:
    hits = []
    for kw in KEYWORDS:
        needle = kw.encode("utf-8")
        start = 0
        while True:
            idx = data.find(needle, start)
            if idx < 0:
                break
            lo = max(0, idx - 90)
            hi = min(len(data), idx + len(needle) + 90)
            hits.append((kw, data[lo:hi]))
            start = idx + 1
            if len(hits) > 400:
                return hits
    return hits


def printable(raw: bytes) -> str:
    text = raw.decode("utf-8", "ignore")
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def main() -> int:
    with zipfile.ZipFile(APK) as zf:
        names = zf.namelist()
        targets = [n for n in names if n.endswith(".dex")]
        targets += [
            n for n in names
            if n.startswith("assets/") and Path(n).suffix in TEXT_EXT
        ]
        targets += [n for n in names if "h5" in n.lower() or "offline" in n.lower()]

        seen: set[str] = set()
        total = 0
        for name in targets:
            if name in seen:
                continue
            seen.add(name)
            try:
                info = zf.getinfo(name)
            except KeyError:
                continue
            if info.file_size > 80 * 1024 * 1024:
                continue
            try:
                data = zf.read(name)
            except Exception:
                continue
            hits = scan_bytes(name, data)
            if not hits:
                continue
            print(f"\n===== {name} ({info.file_size} bytes, {len(hits)} hits) =====")
            shown = 0
            for kw, raw in hits:
                snippet = printable(raw)
                if not snippet:
                    continue
                print(f"  [{kw}] {snippet[:220]}")
                shown += 1
                if shown >= 12:
                    print("  ...")
                    break
            total += shown

    print(f"\n[total] {total} snippets")
    return 0


if __name__ == "__main__":
    sys.exit(main())
