#!/usr/bin/env python3
"""中国移动活动自动领取入口（多账号）。

用法：
    python claim.py --all
    python claim.py --all --dry-run          # 只检查有没有可领的，不点
    python claim.py --only age_feedback      # 只跑某个活动
    python claim.py --account 主号           # 只跑某个账号
    python claim.py --all --at 00:00:03      # 等到北京时间 00:00:03 再执行
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

from cmcc.accounts import load_accounts
from cmcc.browser import build_context, load_credential
from cmcc.claimer import ActivityResult, run_activity, to_json
from cmcc.notify import notify

ROOT = Path(__file__).resolve().parent
CST = timezone(timedelta(hours=8))

STATUS_LABEL = {
    "claimed": "✅ 已领取",
    "redeemed": "🎁 已兑换",
    "already_claimed": "☑️ 已处理过",
    "dry_run": "🔍 仅检查",
    "auth_required": "🔑 需要重新登录",
    "no_target": "⚠️ 没找到按钮",
    "load_timeout": "⏱️ 加载超时",
    "skipped": "⏭️ 已跳过",
    "error": "❌ 异常",
}


def wait_until(hhmmss: str, max_wait: float = 3600.0, on_day: int | None = None) -> bool:
    """等到北京时间某个时刻，返回 False 表示日期不匹配、本次应跳过。"""
    try:
        hour, minute, second = (int(x) for x in hhmmss.split(":"))
    except ValueError:
        print(f"[warn] --at 格式应为 HH:MM:SS，收到 {hhmmss!r}，直接执行")
        return True

    now = datetime.now(CST)

    if on_day and now.day == on_day and now.hour < 2:
        print(f"[info] 当前 {now:%m-%d %H:%M:%S} 已在目标窗口内，立即执行")
        return True

    target = now.replace(hour=hour, minute=minute, second=second, microsecond=0)
    if target <= now:
        target += timedelta(days=1)

    if on_day and target.day != on_day:
        print(f"[skip] 下一次 {hhmmss} 是 {target:%m-%d}，不是 {on_day} 号，跳过")
        return False

    delta = (target - now).total_seconds()
    if delta > max_wait:
        print(f"[warn] 距目标时间还有 {delta / 60:.0f} 分钟，超过等待上限，立即执行")
        return True

    print(f"[info] 等待 {delta:.1f}s 到 {target:%Y-%m-%d %H:%M:%S} (UTC+8)")
    time.sleep(max(delta, 0))
    return True


def load_config(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    activities = [a for a in data.get("activities", []) if a.get("enabled", True)]
    # 先领取、后兑换
    activities.sort(key=lambda a: (0 if (a.get("phase") or "claim") == "claim" else 1, a["id"]))
    return activities


def resolve_credential(account: dict, cfg: dict) -> dict | None:
    """按「账号自己的字段 → storage_state → 活动指定的环境变量」顺序找凭证。"""
    default_domain = cfg.get("cookie_domain") or ".10086.cn"

    key = cfg.get("credential_key") or ""
    if key and account.get(key):
        cred = load_credential(account[key], default_domain)
        if cred:
            return cred

    if account.get("storage_state"):
        cred = load_credential(account["storage_state"], default_domain)
        if cred:
            return cred

    env_name = cfg.get("credential_env") or ""
    if env_name:
        cred = load_credential(os.environ.get(env_name), default_domain)
        if cred:
            return cred

    return None


def summary_table(results: list[ActivityResult]) -> str:
    lines = ["| 账号 | 活动 | 结果 | 说明 |", "| --- | --- | --- | --- |"]
    for r in results:
        label = STATUS_LABEL.get(r.status, r.status)
        note = (r.note or "").replace("|", "／")
        lines.append(f"| {r.account or '-'} | {r.name} | {label} | {note} |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="跑配置里所有启用的活动")
    parser.add_argument("--only", action="append", default=[], help="只跑指定活动 id，可重复")
    parser.add_argument("--account", action="append", default=[], help="只跑指定账号名，可重复")
    parser.add_argument("--dry-run", action="store_true", help="只扫描不点击")
    parser.add_argument(
        "--headed",
        action="store_true",
        default=os.environ.get("HEADED", "").lower() in ("1", "true", "yes"),
        help="有头模式（GH Actions 里配合 xvfb-run，用于绕过部分无头检测）",
    )
    parser.add_argument("--at", default=os.environ.get("WAIT_AT") or "", help="等到北京时间 HH:MM:SS")
    parser.add_argument("--on-day", type=int, default=int(os.environ.get("ON_DAY") or 0) or None,
                        help="只在目标日期是每月几号时执行")
    parser.add_argument("--max-wait", type=float, default=3600.0, help="最长等待秒数")
    parser.add_argument("--account-gap", type=float, default=45.0,
                        help="多账号之间的基础间隔秒数（实际会随机浮动，防风控）")
    parser.add_argument("--config", default=str(ROOT / "config" / "activities.json"))
    parser.add_argument("--out", default=str(ROOT / "artifacts"))
    args = parser.parse_args()

    dry_run = args.dry_run or os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes")

    accounts = load_accounts()
    if not accounts:
        print("[error] 没有找到任何账号，请配置 CMCC_ACCOUNTS_JSON 或 CMCC_COOKIE_BJ/CMCC_COOKIE_COC")
        return 1

    if args.account:
        wanted = set(args.account)
        accounts = [a for a in accounts if a["name"] in wanted or a["id"] in wanted]
        if not accounts:
            print(f"[error] 没有匹配到账号：{args.account}")
            return 1

    activities = load_config(Path(args.config))
    if args.only:
        wanted_ids = set(args.only)
        activities = [a for a in activities if a["id"] in wanted_ids]
    if not activities:
        print("[error] 没有匹配到任何活动")
        return 1

    if args.at and not wait_until(args.at, args.max_wait, args.on_day):
        return 0

    out_dir = Path(args.out)
    results: list[ActivityResult] = []
    dead: dict[str, str] = {}

    print(f"[info] 账号 {len(accounts)} 个 × 活动 {len(activities)} 个")

    with sync_playwright() as p:
        for acc_idx, account in enumerate(accounts):
            if acc_idx > 0:
                gap = args.account_gap + random.uniform(0, args.account_gap * 0.5)
                print(f"[info] 账号间隔 {gap:.0f}s，避免同 IP 连续请求触发风控")
                time.sleep(gap)

            acc_name = account["name"]
            print(f"\n[info] ===== {acc_name} =====")

            for cfg in activities:
                aid = cfg["id"]
                act_name = cfg.get("name", aid)

                if acc_name in dead:
                    results.append(
                        ActivityResult(
                            id=aid, name=act_name, account=acc_name,
                            status="skipped", note=f"同账号登录态已失效（{dead[acc_name]}）",
                        )
                    )
                    continue

                credential = resolve_credential(account, cfg)
                if not credential:
                    results.append(
                        ActivityResult(
                            id=aid, name=act_name, account=acc_name,
                            status="auth_required",
                            note=f"缺少凭证：账号字段 {cfg.get('credential_key') or 'storage_state'}",
                        )
                    )
                    dead[acc_name] = "缺少凭证"
                    continue

                context = build_context(p, credential, headless=not args.headed)
                try:
                    page = context.new_page()
                    page.set_default_timeout(15000)
                    result = run_activity(page, cfg, dry_run, out_dir, account=acc_name)
                except Exception as exc:
                    result = ActivityResult(
                        id=aid, name=act_name, account=acc_name,
                        status="error", note=f"{type(exc).__name__}: {exc}",
                    )
                finally:
                    browser = context.browser
                    if browser:
                        browser.close()

                if result.status == "auth_required":
                    dead[acc_name] = f"{act_name} 登录态失效"
                results.append(result)
                print(f"  - {act_name}: {STATUS_LABEL.get(result.status, result.status)} {result.note}")

    print("\n" + summary_table(results) + "\n")

    payload = to_json(results)
    print(payload)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "result.json").write_text(payload, encoding="utf-8")

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write("## 移动活动领取结果\n\n" + summary_table(results) + "\n")

    if os.environ.get("CMCC_NOTIFY_WEBHOOK"):
        body = "\n".join(
            f"{r.account} / {r.name}: {STATUS_LABEL.get(r.status, r.status)} {r.note}"
            for r in results
            if r.status != "skipped"
        )
        notify(os.environ["CMCC_NOTIFY_WEBHOOK"], "移动活动月度领取", body)

    return 1 if any(r.status in ("auth_required", "error") for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
