# SmsForwarder 配置（Cloudflare Worker 收码，免费）

链路：

```
安卓机(SmsForwarder) --HTTPS POST--> https://sms.axs.dpdns.org/ingest --KV--> GitHub Actions 轮询
```

## 你需要的两个值

```
Webhook Server: https://sms.axs.dpdns.org/ingest
TOKEN:          M77_wsH-Q9CpJPBDWmPIa4MdcHJ4nKfN
```

（token 也在 `tools/relay-token.txt` 和 GitHub Secret `CMCC_SMS_TOKEN`）

---

## 第一步：基础权限

装 `pppscn/SmsForwarder`（GitHub releases / Gitee 镜像均可），首次启动按提示授权：

- **短信读取权限**（必需）
- 通知读取权限（可选，这里用不到）
- 电池优化白名单 / 自启动 / 后台运行（必需，否则收不到）
- 双卡的话选对卡槽

---

## 一键导入（推荐）

SmsForwarder 有配置备份/导入：**设置 → 一键换新机 → 离线模式 → 导出/导入**，备份文件是 `Download/SmsForwarder.json`。

⚠️ 导入会**整体覆盖**所有通用设置、发送通道、转发规则，并且校验 `version_code` 必须与你手机上的版本一致。所以不要凭空造文件：

1. 手机上先点「**导出**」，把生成的 `Download/SmsForwarder.json` 发给我
2. 我运行 `tools/patch_smsforwarder_backup.py` 把通道+规则注入你的备份（保留原有配置和版本号），把补丁后的文件发回
3. 把补丁文件放回手机 `Download/SmsForwarder.json`，在「一键换新机 → 离线模式」点「**导入**」
4. 导入成功后 APP 会自动重启，重启后核对一次规则和通道

想自己手填的话，按下面两步。

---

## 手动配置一：Webhook 发送通道

「发送通道」→ 添加 → Webhook，按截图里的字段填：

| 字段（截图原文） | 值 |
| --- | --- |
| 通道名称/状态 | 名称填 `CMCC验证码`，开关打开 |
| 请求方式 | `POST` |
| Webhook Server | `https://sms.axs.dpdns.org/ingest` |
| 消息模板 | 见下方 JSON |
| Secret | 留空 |
| 成功应答关键字 | 留空（HTTP 200 即成功） |
| Headers | 点 `+` 加一行：`Key=Content-Type`，`Value=application/json` |
| 代理设置 | `无代理` |

**消息模板**：

```json
{"token":"M77_wsH-Q9CpJPBDWmPIa4MdcHJ4nKfN","from":"[from]","text":"[content]"}
```

变量说明（来自 SmsForwarder 源码 `WebhookUtils.kt`）：

- `[from]` → 来源号码（如 `10086` / `106589666300`）
- `[content]` → 短信正文，会自动做 JSON 转义
- `[msg]` → 同 `[content]`
- `[org_content]` → 原始未过滤正文
- `[card_slot]` → 卡槽信息

⚠️ 必须用 `[from]` / `[content]` 这种方括号写法。`{{MSG_FROM}}` 那种双大括号是飞书/钉钉通道的变量，Webhook 通道不认。

---

## 手动配置二：短信转发规则

「转发规则」→ 添加，按截图字段填：

| 字段（截图原文） | 值 |
| --- | --- |
| 规则别名 | `移动验证码` |
| 发送通道 | 下拉选刚才建的 `CMCC验证码` |
| 匹配卡槽 | `不限卡槽` |
| 匹配字段 | **`短信内容`**（选中后下方填 `验证码`） |
| 启用自定义模版 | 关 |
| 启用正则替换内容 | 关 |
| 启用该条转发规则 | 开 |
| 免打扰时间段 | 默认 `00:00~00:00`（不启用） |

> 实测中国移动验证码短信号段有 `10086`、`10658102`、`106589666300`、`10086910` 等多个，按号码匹配会漏，所以按**短信内容包含「验证码」**匹配。
> 上面三类短信（移动认证、网龄 2GB 领取、体验官福利）正文都含「验证码」三个字，都能命中。

---

## 第四步：验证

1. 保存规则，开启转发总开关
2. 让手机发一条测试短信，或触发一次 10086 短信（比如查话费指令）
3. 看「转发日志」里 Webhook 是否 200
4. 在电脑上验证：

```bash
curl "https://sms.axs.dpdns.org/latest?token=M77_wsH-Q9CpJPBDWmPIa4MdcHJ4nKfN"
```

正常返回：

```json
{"code":"654321","text":"【中国移动】您的验证码是 654321...","from":"10086","ts":1797303283554}
```

只要能看到 `code` 和较新的 `ts`，说明这条链路通了。

---

## Worker 接口与去重

- `GET /health` → 健康检查
- `POST /ingest` → 上报短信（token 在 body 或 `X-Relay-Token` 头；支持 JSON 和 form-urlencoded）
- `GET /latest?token=...` → 取最新一条；还没收到时 404

`app/sms.py` 的 `wait_for_code()` 会：

1. 调用前先读 `/latest` 拿到当前 `ts` 作为基线
2. 每 3 秒轮询
3. 只接受 `ts > 基线` 的 6 位数字，避免用旧验证码

---

## 部署信息（已在线）

| 资源 | 值 |
| --- | --- |
| Worker | `cmcc-sms-relay` |
| KV namespace | `SMS` / `68e5f1c27c3c4ee1baf8fdb663e3c21b` |
| 路由 | `sms.axs.dpdns.org/*` (zone `axs.dpdns.org`) |
| DNS | `sms` → `192.0.2.1`，Cloudflare 代理 |
| 源码 | `cloudflare-sms-relay/` |

重部署：

```bash
cd cloudflare-sms-relay
export CLOUDFLARE_API_TOKEN=... CLOUDFLARE_ACCOUNT_ID=...
wrangler deploy
cat ../tools/relay-token.txt | wrangler secret put RELAY_TOKEN
```

## Cloudflare Agent 环境

按官方 `https://developers.cloudflare.com/agent-setup/prompt.md` 已配置：

- MCP：`~/.workbuddy-ai/mcp.json` → `cloudflare` @ `https://mcp.cloudflare.com/mcp`（需在 WorkBuddy 点信任并重启）
- Skills：`~/.agents/skills/`
- CLI：`cf` / `wrangler` @ `I:/Codex/CM Data/.npm-global/`
