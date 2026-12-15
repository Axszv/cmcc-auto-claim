# Actions 收短信验证码（Cloudflare Worker 方案，免费）

Redroid 没有真实 SIM，收不到 10086 短信。链路：

```
安卓机(SmsForwarder) --HTTPS POST--> Cloudflare Worker --KV--> GitHub Actions(轮询)
```

自定义域名 `https://sms.axs.dpdns.org` 国内直连，`workers.dev` 不作为主入口。全程免费。

## 已部署的资源

| 资源 | 值 |
| --- | --- |
| Worker | `cmcc-sms-relay` |
| KV namespace | `SMS` / `68e5f1c27c3c4ee1baf8fdb663e3c21b` |
| 路由 | `sms.axs.dpdns.org/*` (zone `axs.dpdns.org`) |
| Worker secret | `RELAY_TOKEN` |
| 源码 | `cloudflare-sms-relay/` |

仓库 Secrets：`CMCC_PHONE`、`CMCC_SMS_URL=https://sms.axs.dpdns.org`、`CMCC_SMS_TOKEN=RELAY_TOKEN 的值`。

## SmsForwarder 配置（一次性）

安卓机装 `pppscn/SmsForwarder`：

1. 转发规则 → 发件人包含 `10086`
2. 转发方式：**Webhook / HTTP POST**
3. URL：`https://sms.axs.dpdns.org/ingest`
4. 请求头：`Content-Type: application/json`
5. Body（模板）：

```json
{
  "token": "<CMCC_SMS_TOKEN 的值>",
  "from": "#SMS_SENDER#",
  "text": "#SMS_CONTENT#"
}
```

SmsForwarder 的变量名按你实际版本调整；也可以用 form-urlencoded，Worker 两种都解析。

发一条测试短信后验证：

```bash
curl "https://sms.axs.dpdns.org/latest?token=<TOKEN>"
# {"code":"654321","text":"...","from":"10086","ts":...}
```

## Worker 接口

- `GET /health` → 健康检查
- `POST /ingest` → 上报短信（`token` 在 body 或 `X-Relay-Token` 头）
- `GET /latest?token=...` → 取最新一条（404 表示还没有）

`app/sms.py` 的 `ImapSmsProvider.wait_for_code()` 会：

1. 记录调用前的最新 `ts` 作为基线
2. 每 3 秒轮询 `/latest`
3. 只接受 `ts > 基线` 的 6 位数字，避免复用旧验证码

## 重新部署

```bash
cd cloudflare-sms-relay
export CLOUDFLARE_API_TOKEN=...
export CLOUDFLARE_ACCOUNT_ID=...
wrangler deploy
cat ../tools/relay-token.txt | wrangler secret put RELAY_TOKEN
```

## Cloudflare 环境配置

已按官方 `https://developers.cloudflare.com/agent-setup/prompt.md` 配置：

- MCP：`~/.workbuddy-ai/mcp.json` 新增 `cloudflare` → `https://mcp.cloudflare.com/mcp`（需在 WorkBuddy 里点信任后重启生效）
- Skills：`~/.agents/skills/`（含 `cloudflare/*`、`workers-*` 等）
- CLI：`cf` 与 `wrangler` 安装在 `I:/Codex/CM Data/.npm-global/`
