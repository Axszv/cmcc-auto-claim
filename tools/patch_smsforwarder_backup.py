#!/usr/bin/env python3
"""把 CMCC 验证码转发配置注入 SmsForwarder 的导出备份。

用法：
    python tools/patch_smsforwarder_backup.py <导出的SmsForwarder.json> [输出json]

输入的 JSON 必须从 SmsForwarder 的「设置 → 一键换新机 → 离线模式 → 导出」得到，
这样 version_code / settings 才能与手机一致。脚本会保留原有发送通道和规则，
只追加（或替换同名）我们的一条 Webhook 通道和一条短信转发规则。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

TOKEN = "M77_wsH-Q9CpJPBDWmPIa4MdcHJ4nKfN"
WEBHOOK_URL = "https://sms.axs.dpdns.org/ingest"
SENDER_NAME = "CMCC验证码"
RULE_TITLE = "移动验证码"


def now_str() -> str:
    return datetime.now(timezone.utc).strftime("%b %d, %Y, %I:%M:%S %p")


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2

    src = Path(sys.argv[1])
    dst = Path(sys.argv[2]) if len(sys.argv) > 2 else src.with_name("SmsForwarder-patched.json")
    data = json.loads(src.read_text(encoding="utf-8-sig"))

    if not data.get("version_code"):
        raise SystemExit("备份缺少 version_code，请确认是 SmsForwarder 导出的文件")

    senders = data.get("sender_list") or []
    rules = data.get("rule_list") or []

    # 去掉旧的同名配置，避免重复转发
    senders = [s for s in senders if s.get("name") != SENDER_NAME]
    rules = [r for r in rules if r.get("title") != RULE_TITLE]

    sender_id = max([int(s.get("id", 0)) for s in senders] + [0]) + 1
    rule_id = max([int(r.get("id", 0)) for r in rules] + [0]) + 1

    webhook_setting = {
        "method": "POST",
        "webServer": WEBHOOK_URL,
        "secret": "",
        "response": "",
        "webParams": json.dumps(
            {"token": TOKEN, "from": "[from]", "text": "[content]"},
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        "headers": {"Content-Type": "application/json"},
        "proxyType": "DIRECT",
        "proxyHost": "",
        "proxyPort": "",
        "proxyAuthenticator": False,
        "proxyUsername": "",
        "proxyPassword": "",
    }

    sender = {
        "id": sender_id,
        "type": 3,  # TYPE_WEBHOOK
        "name": SENDER_NAME,
        "json_setting": json.dumps(webhook_setting, ensure_ascii=False, separators=(",", ":")),
        "status": 1,
        "time": now_str(),
    }

    # 精确规则：含「中国移动」且含「验证码」或「验证密码」之一，不依赖发件号码。
    # 语法来自 SmsForwarder 源码 RuleLine.kt / RuleLineUtils.kt：
    #   <并且|或者> <是|不是> <手机号|短信内容> <相等|包含|正则匹配> <value>
    # 三行同级（都不缩进）。同级节点用「下一行的连接词」与前面的结果组合：
    #   第 2 行「或者」 -> 验证码 OR 验证密码
    #   第 3 行「并且」 -> (验证码 OR 验证密码) AND 中国移动
    match_value = "\n".join(
        [
            "并且 是 短信内容 包含 验证码",
            "或者 是 短信内容 包含 验证密码",
            "并且 是 短信内容 包含 中国移动",
        ]
    )

    rule = {
        "id": rule_id,
        "type": "sms",
        "filed": "multi_match",  # 匹配字段 = 多重匹配
        "check": "is",
        "value": match_value,
        "sender_id": sender_id,
        "sms_template": "",
        "regex_replace": "",
        "sim_slot": "ALL",
        "status": 1,
        "time": now_str(),
        "sender_list": [sender],
        "sender_logic": "ALL",
        "silent_period_start": 0,
        "silent_period_end": 0,
        "silent_day_of_week": "",
        "title": RULE_TITLE,
    }

    data["sender_list"] = senders + [sender]
    data["rule_list"] = rules + [rule]
    dst.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    print(f"OK -> {dst}")
    print(f"  version_code = {data['version_code']}")
    print(f"  sender id = {sender_id} ({SENDER_NAME})")
    print(f"  rule id   = {rule_id} ({RULE_TITLE})")
    print(f"  existing senders kept: {len(senders)}, rules kept: {len(rules)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
