# Actions 收短信验证码（免费方案）

Redroid 没有真实 SIM，收不到 10086 短信。用**安卓机 + SmsForwarder + 邮箱 IMAP** 把码送进 Actions，全程免费、无需服务器。

## 一次性配置

### 1. 邮箱（QQ 邮箱为例）

1. QQ 邮箱 → 设置 → 账户 → 开启 **IMAP/SMTP 服务**
2. 生成**授权码**（16 位，不是登录密码）

### 2. 安卓机装 SmsForwarder

开源项目 `pppscn/SmsForwarder`（GitHub/F-Droid 均可）。

- 发件人规则：`10086`（或 `10086|1008611`）
- 转发方式：邮件
- SMTP：`smtp.qq.com`，端口 `465`，SSL，账号=QQ 邮箱，密码=授权码
- 建议邮件主题加标签，例如 `[CMCC] 短信转发`，便于 Actions 过滤

测试发一条，确认邮箱能收到 10086 的短信正文。

### 3. GitHub Secrets

仓库 `Axszv/cmcc-auto-claim` → Settings → Secrets and variables → Actions：

| Secret | 值 |
|---|---|
| `CMCC_MAIL_HOST` | `imap.qq.com` |
| `CMCC_MAIL_PORT` | `993` |
| `CMCC_MAIL_USER` | QQ 邮箱地址 |
| `CMCC_MAIL_PASS` | 16 位授权码 |
| `CMCC_SMS_SENDER` | `10086` |
| `CMCC_SMS_TAG` | `[CMCC]`（与第 2 步主题标签一致，没设就留空） |

也可以用其它邮箱：`163` → `imap.163.com`，Gmail → `imap.gmail.com`。

## 脚本侧

`app/sms.py` 里的 `ImapSmsProvider.wait_for_code(label, timeout)`：

- 记录调用前的最大 UID，**只接受之后到达的新邮件**，不会重复用旧验证码
- 优先抓含「验证码 / 随机码 / 密码 / code」的那一行 6 位数字
- 每 4 秒轮询一次，`noop()` 保活，断线自动重连

工作流已把这些 secret 注入到 `Connect ADB and probe the app` 步骤；`app/probe.py` 检测到登录页就会点「获取验证码」→ 等邮件 → 填入 → 登录。

## 为什么不用付费云手机/短信平台

- 云手机：收费，且 App 仍需短信登录，问题没解决
- 短信平台：需要企业资质，且接收个人号码短信不合规
- 邮箱转发：免费、稳定、可审计，且验证码只在自己的邮箱里
