"""极简 adb UI 驱动：不依赖 Appium，直接 uiautomator dump + input tap。

来自 etalien 项目的经验：Appium 在 CI 里比 adb 重且脆，
uiautomator dump 拿到 bounds 后 tap 中心即可。
"""

from __future__ import annotations

import os
import subprocess
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

SERIAL = os.environ.get("CMCC_ADB_SERIAL", "127.0.0.1:5555")


@dataclass
class Node:
    text: str
    rid: str
    cls: str
    bounds: tuple[int, int, int, int]

    @property
    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.bounds
        return ((x1 + x2) // 2, (y1 + y2) // 2)


def adb(*args: str, timeout: int = 30) -> str:
    # 固定串行号；CI 里 adb 可能同时看到 USB 和网络设备
    cmd = ["adb", "-s", SERIAL, *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"adb {' '.join(args)} failed: {proc.stderr.strip()[:200]}")
    return proc.stdout.strip()


class UI:
    def __init__(self, out_dir: Path):
        self.out = out_dir
        self.out.mkdir(parents=True, exist_ok=True)

    def wait_boot(self, limit: int = 120) -> None:
        adb("wait-for-device", timeout=limit)
        for _ in range(limit // 3):
            if adb("shell", "getprop", "sys.boot_completed") == "1":
                return
            time.sleep(3)
        raise RuntimeError("device did not finish booting")

    def dump(self, name: str = "screen") -> list[Node]:
        remote = f"/sdcard/window_{name}.xml"
        # uiautomator 偶尔会返回 stale 结果或不落盘，重试几次
        raw = ""
        for _ in range(4):
            try:
                adb("shell", "uiautomator", "dump", remote, timeout=60)
                adb("shell", "rm", "-f", remote + ".tmp", timeout=20)
                raw = adb("shell", "cat", remote, timeout=60)
            except RuntimeError:
                raw = ""
            if "<hierarchy" in raw:
                break
            time.sleep(1.5)
        (self.out / f"{name}.xml").write_text(raw, encoding="utf-8", errors="ignore")

        nodes: list[Node] = []
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            return nodes
        for el in root.iter("node"):
            text = el.get("text") or ""
            rid = el.get("resource-id") or ""
            cls = el.get("class") or ""
            b = el.get("bounds") or ""
            try:
                nums = [int(v) for v in b.replace("[", ",").replace("]", "").split(",") if v]
                bounds = (nums[0], nums[1], nums[2], nums[3])
            except (ValueError, IndexError):
                continue
            if text or rid:
                nodes.append(Node(text=text, rid=rid, cls=cls, bounds=bounds))
        return nodes

    def shot(self, name: str) -> Path:
        path = self.out / f"{name}.png"
        data = subprocess.run(
            ["adb", "-s", SERIAL, "exec-out", "screencap", "-p"],
            capture_output=True, timeout=60,
        ).stdout
        # 登录风控弹窗带 FLAG_SECURE，adb screencap 会得到空文件；
        # 直接在 container 里抓 framebuffer 通常可以绕过。
        if len(data) < 1000:
            try:
                data = subprocess.run(
                    ["docker", "exec", "redroid", "/system/bin/screencap", "-p"],
                    capture_output=True, timeout=60,
                ).stdout
            except Exception:
                pass
        path.write_bytes(data)
        return path

    def tap(self, x: int, y: int) -> None:
        adb("shell", "input", "tap", str(x), str(y))

    def tap_text(self, nodes: list[Node], text: str, exact: bool = False) -> bool:
        for n in nodes:
            hit = n.text == text if exact else text in n.text
            if hit and n.bounds[2] > n.bounds[0]:
                self.tap(*n.center)
                return True
        return False

    def tap_rid(self, nodes: list[Node], rid: str) -> bool:
        for n in nodes:
            if rid in n.rid and n.bounds[2] > n.bounds[0]:
                self.tap(*n.center)
                return True
        return False

    def type_text(self, text: str) -> None:
        # adb input text 对中文不行，数字验证码/手机号没问题
        adb("shell", "input", "text", text)

    def launch(self, activity: str) -> None:
        adb("shell", "am", "start", "-W", "-n", activity, timeout=60)

    def install(self, apk: Path) -> None:
        adb("install", "-r", str(apk), timeout=300)


def fmt_nodes(nodes: list[Node], limit: int = 120) -> str:
    lines = []
    for n in nodes[:limit]:
        lines.append(f"{n.text!r:42} {n.rid:52} {n.cls.split('.')[-1]:18} {n.bounds}")
    return "\n".join(lines)
