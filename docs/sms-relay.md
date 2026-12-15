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

## 第二步：转发规则

进入「转发规则」→ 新建：

| 字段 | 值 |
| --- | --- |
| 规则别名 | `10086验证码` |
| 触发条件 | **短信广播** |
| 来源号码 / 发送方 | 包含 `10086` |
| 短信内容 | 留空（不按内容过滤） |

填完保存。用「规则匹配测试」塞一条模拟短信验证能命中。

> 10086 的下发号码有时是 `10086`、有时是 `1008611` 或带 `+86`，所以匹配条件填 `10086` 用「包含」最稳。

---

## 第三步：转发到（Webhook）

在规则里「转发到」新增一个 **Webhook** 通道：

| 字段 | 值 |
| --- | --- |
| Webhook Server | `https://sms.axs.dpdns.org/ingest` |
| 请求方式 | `POST` |
| Headers | 一行一个：`Content-Type: application/json` |
| Secret | **留空** |
| 成功应答关键字 | **留空**（HTTP 200 即成功） |
| 消息模板 | 见下方 JSON |

**消息模板**（填在「消息模板 / webParams」框里）：

```json
{"token":"M77_wsH-Q9CpJPBDWmPIa4MdcHJ4nKfN","from":"[from]","text":"[content]"}
```

变量说明（来自 SmsForwarder 源码 `WebhookUtils.kt`）：

- `[from]` → 来源号码，这里就是 `10086`
- `[content]` → 短信正文，会自动做 JSON 转义
- `[msg]` → 同 `[content]`
- `[org_content]` → 原始未过滤正文
- `[card_slot]` → 卡槽信息

⚠️ 必须用 `[from]` / `[content]` 这种方括号写法。`{{MSG_FROM}}` 那种双大括号是飞书/钉钉通道的变量，Webhook 通道不认。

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
