# cmcc-auto-claim

中国移动活动的自动领取，跑在 GitHub Actions 上，支持多账号，领取后自动兑换流量券。

## ✅ 三项需求最终方案（2026-12-21）

| 需求 | 方案 | 脚本 / 工作流 | 线上状态 |
| --- | --- | --- | --- |
| 体验官 3GB 领取 | **camoufox（Firefox 159 Linux）+ xvfb** | `claim_bj.py` / `bj-claim.yml` | ✅ 两次真实领取成功（6912、8743） |
| 网龄 2GB 领取 | **ARM runner + root Redroid + Frida + ADB 坐标点击** | `scripts/frida_webview_hook.py` / `dex-dump.yml` | ✅ 线上跑通（8743） |
| 流量券兑换 | **直调卡券中心 API（AES）+ 天爱滑块自动重登** | `tools/coupon_api.py` + `tools/ensure_login.py` / `coupon-direct-api.yml` | ✅ 线上跑通（1203、6912、8743） |

### 要点（改代码前先看）

**体验官 3GB（北京移动）**
- 引擎必须用 **camoufox（Firefox）**，不能用 patchright/Playwright：瑞数检测 CDP 连接本身——`launch_persistent_context`、`connect_over_cdp`、甚至真实 `mouse_event` 点击（`isTrusted=true`）都 400；camoufox 非 CDP 协议能过。
- Firefox 下 `force click` 对 `.ik.ik4`（开心收下）不生效（弹窗不关），必须有 **JS click fallback**。
- 图形验证码 OCR 去噪：`=?` 常被识别成 `-7`（`10-5=?` → `10-5-7`），`cmcc/captcha.py` 的 `strip_question_mark_noise()` 去掉末尾 `-7`/`7`。
- 办理成功判据：`showBLJG` 接口 200（Firefox 下 `proResultPage` 白屏，body 读不到“办理成功”）。
- 两段短信：登录随机密码（短信①，10086910）+ 办理验证码（短信②，10086），relay + `ts` 基线跳过旧码。
- 线上装 camoufox 要传 `GITHUB_TOKEN`，否则 `camoufox fetch` 触发 GitHub API 403 限流。
- 本机 Windows camoufox 白屏（Vue 不渲染），线上 Linux 正常。
- **登录态持久化（2026-12-27 实测）**：按手机号存 GitHub Secret `TYFREE_STATE_1203` / `TYFREE_STATE_6912` / `TYFREE_STATE_8743` / `TYFREE_STATE_18310992051`（storage_state，含持久 cookie）。登录成功时 `claim_bj.py` 写 `.state_refreshed`，workflow 调 `tools/sync_state_secret.py` 用 `GH_PAT` 加密写回；下次运行前还原 `.bj_state.json`，有效则「已有登录态，跳过登录」（省掉图形验证码 + 短信①），失效自动回退重新登录。实测 1203：首次登录保存 7851 字节，4 分钟后重跑直接跳过登录。

**网龄 2GB（中国移动网龄成长计划）**
- H5 依赖 App 原生 JS Bridge（`leadeon.*`）和 App 登录态，PC 浏览器（含 camoufox）无法完成。
- 方案：`ubuntu-24.04-arm` + root Redroid + Frida 17 hook + 系统 WebView JS RPC + ADB 坐标点击。
- 坐标按 1080×2280 标定，换设备/版本需重新标定；两段短信（登录码 + 领取安全码）。
- **登录态不能跨 run 复用（2026-12-27 实测）**：H5 的 `User-Token` 约 30 分钟过期，且与登录会话/设备/IP 绑定；把上次登录的 Cookie + localStorage 注入全新 Redroid（GitHub runner 每次 IP 不同）仍判 NOLOGIN，只能回退短信登录。所以网龄每月仍需要登录码 + 领取安全码两条短信。
- 详见 `docs/claim-2gb-runbook.md`。

**流量券兑换**
- 直调卡券中心 API（AES-CBC/GCM + 双层 base64），不依赖 Redroid / 真机 ADB。
- 券类型：`ll01/001`（流量券，channel 11）与 `qy01/004`（权益券，`rightsCouponsUse`，channelId 必须 12）。
- 发码用页面原生 `newCoupon.sendSms`（msgType=05），relay 收码。
- 登录态会过期：`tools/ensure_login.py` 用天爱滑块 + relay 自动重登，新 state 通过 GitHub API 写回同名 Secret。
- 查询 `status="1,8,9,21"`（对应 App「可使用」tab）。

## 🆕 App 自动化通道（Redroid，免费）

参考 `Axszv/etalien-online-runner` 的方案：GitHub 提供**原生 ARM runner** `ubuntu-24.04-arm`，
用 `binder_linux` + Redroid ARM64 容器即可运行只有 `arm64-v8a` 的中国移动 App，完全免费。

- 工作流：`.github/workflows/app-probe.yml`
- 启动等待：`scripts/redroid-boot.sh`
- adb UI 工具：`app/ui.py`（uiautomator dump + input tap，不用 Appium）
- 探测入口：`app/probe.py`（dump 首页 / 网龄页的 XML + 截图到 artifact）
- APK：线上 `app-probe.yml` 直接 curl 官方地址下载（`apk_url` 可覆盖）

包名 / 入口：

```
com.greenpoint.android.mc10086.activity
com.mc10086.cmcc.base.StartPageActivity
```

第一次跑 `app-probe.yml`，从 artifact 里拿真实 resource-id 和坐标，再写领取脚本。

### 已实测到达的节点（2026-12-14）

Actions 探测已跑通：Redroid 启动 → 装包 → 隐私协议 → 版本弹窗 → 语言弹窗 → 首页 → 网龄标签 → **App 登录页**。

关键发现：

- **root 检测**：App 原本会因 `test-keys` 弹「Device is rooted」并 3 秒后退出。只要 docker 启动参数带 `ro.build.tags=release-keys` 就能过。
  ⚠️ 不要加 `ro.build.type=user` / `ro.debuggable=0`，会让 Redroid 的 adbd 失联。
  ⚠️ 不要改 build.prop 或动 su，容器内 reboot 会让 adb 永久 offline。
- 首页未登录也能浏览，顶部就有「网龄」标签。
- **App 登录页选择器**：

| 用途 | resource-id |
| --- | --- |
| 手机号 | `user_phoneno_edt` |
| 短信验证码 | `user_login_smspassword_edt` |
| 获取验证码 | `login_checksms_btn` |
| 协议勾选 | `iv_service_protocol_check` |
| 登录 | `one_key_login_btn` |

- 弹窗有时不在 uiautomator dump 里（版本更新、语言切换），用坐标兜底。

### 收验证码（Cloudflare Worker，免费）

见 `docs/sms-relay.md`：SmsForwarder → `https://sms.axs.dpdns.org/ingest` → KV → Actions 轮询 `/latest`。自定义域名国内直连。

仓库 Secrets：`CMCC_PHONE`、`CMCC_SMS_URL`、`CMCC_SMS_TOKEN`（已配置）。

### 旧版 x86 调研结论

没有找到 x86/x86_64 版本：当前 12.5.9 只有 `lib/arm64-v8a`；豌豆荚 2023 年 v9.5.0 只有 `armeabi-v7a`；2022 年 v8.1.6 只有 `armeabi-v7a`；APKMirror 搜不到 x86 变体。所以必须走 ARM 容器（Redroid），不是 ABI 转译的路子。

## ⚠️ 2026-12-14 真机实测结论（先看这个）

用真实账号跑了一遍，原方案的几个核心假设都不成立：

1. **领取按钮全是图片**。网龄页 DOM 里「领取 / 兑换 / 立即」出现 **0 次**，63 个 `<img>`。按文字定位完全失效，必须改用 CSS 选择器（`.btn1.btn1-only`、`.ai-btn`、`.btn`、`.confirm` 等）。
2. **反调试脚本会掐页面**。`devtoolGuard.auto.js` 检测到 CDP 后报 `You don't have permission to use DEVTOOL!【type = 6】`，页面直接白屏。必须拦截该脚本。
3. **移动端 UA 触发 WAP 网关校验**。`verify.cmpassport.com/h5/getPreMobile` 返回 `103111 WAP网关IP错误`。必须改**桌面 UA** 走短信登录。
4. **登录要先勾协议**。底部 `.protocol img.circle` 不点成 `choose.png`，点「获取验证码」毫无反应。
5. **领取需要二次短信验证**。点 2GB 券后弹 `.shareBirthdayNote`，要再收一条短信填 `.code_content` 再点 `.confirm`。**GitHub Actions 收不到短信，这一步无法无人值守。**
6. **接口体是 WASM 加密的**。`templatePrize/new` 的 `cocEnContent` 由 `wheel_bg.wasm` 生成，不能直接重放接口。本次实测返回 `code:10 领取失败！`，无详细原因。
7. ~~北京移动活动被瑞数 WAF 拦死~~ → **已解决**。原生 Playwright 下所有 JS/CSS/API 返回 400 白屏；改用 **patchright + 本机 Edge** 后 48 个请求全部 200，页面正常渲染。关键在于不能用 `page.route()`（会启用 CDP 的 Fetch 域，被瑞数抓到）。

**结论：体验官活动已全流程跑通（2026-12-14 实测办理成功）；网龄卡在二次短信 + 兑换。** 真机调试脚本在 `tools/drive.py`，成品脚本是 `claim_bj.py`。

## ✅ 体验官完整流程（2026-12-14 实测通过）

实测账号 136\*\*\*\*1203，结果页显示「办理成功！业务名称：领取体验官服务包 业务资费：0元/月」。

```
tyFreeProPage ──302──> login.10086.cn/html/bj/touch.html
  ① #mloginName 手机号 → #loginCheckBox2 勾协议 → #inputCode2 图形算术验证码
     → .gain 获取随机密码（短信①「随机密码」）
  ② #smsNum 填随机密码 → #smsSubmit 登录 → 回跳 tyFreeProPage
  ③ .prize-item[0] 点「体验官服务包」→ .twoPop .ik.ik4 开心收下
     → mtSMSValidationV1
  ④ #time 取码（短信②「验证码」）→ #inp 填码 → .gbbtn 确认订购
     → proResultPage「办理成功！」
```

| 环节 | 选择器 |
| --- | --- |
| 手机号 / 协议 | `#mloginName` / `#loginCheckBox2` |
| 图形算术验证码 | 图 `#captchaImg2`，输入框 `#inputCode2` |
| 获取随机密码 | `.gain` |
| 随机密码 / 提交 | `#smsNum` / `#smsSubmit` |
| 产品卡片 | `.prize-item`（第一个是体验官服务包） |
| 恭喜弹窗按钮 | `.twoPop .ik.ik4` |
| 二次验证取码 / 输入 | `#time` / `#inp` |
| 确认订购 | `.gbbtn` |
| 成功判定 | URL 含 `proResultPage` 且正文含「办理成功」 |

两个坑：
- **图形验证码是算术题**（如 `42+12=?`），且带干扰线，OCR 不稳，建议人工或接打码平台。
- **验证码有效期约 5 分钟**。第一次失败就是因为找按钮花了 3 分多钟，超时了。填码到提交必须一气呵成。

### 可行路线

| 路线 | 做法 | 代价 |
| --- | --- | --- |
| 半自动（推荐） | Actions 跑到二次验证时推送，你把验证码回给机器人，脚本继续 | 每月需你发一条短信，其余全自动 |
| 短信自动转发 | 旧安卓机 + Tasker 把验证码推到 webhook，Actions 自动取 | 要一台常开安卓机，改动较大 |
| 换 leadeon UA | 用中国移动 App UA，看能否跳过二次验证 | 未验证，可能仍要 App token |
| 放弃自动化 | 只做月初提醒 | 零成本，全手动 |

- 北京移动 · 体验官活动 — <https://service.bj.10086.cn/nwt/portal/tyFreeProPage>
- 中国移动 · 网龄成长计划 — <https://dev.coc.10086.cn/coc/web6/ageFeedbackV2/?pageId=1879720710683729920>

---

## 一、先说调研结论：没有现成的

翻了 GitHub 和几个薅羊毛论坛，**这两个活动都没人写过脚本**。

最接近的是 [`zhpphz/cmcc-auto-checkin`](https://github.com/zhpphz/cmcc-auto-checkin)（`yang-34`、`muyicn` 是同项目镜像），覆盖每日签到、周三充值日、**评价有礼**、AI豆苗、AI豆兑换话费券、辽宁移动专属。但它全文没有 `service.bj.10086.cn`，也没有 `ageFeedbackV2` / 「网龄」，按省份只做了辽宁。

工程思路可以抄：抓一次包拿凭证 → 长期复用 → 定时跑 → 失败推送。本项目就是这个路子，执行环境换成 Actions。

## 二、两个页面的技术画像

| | 北京移动体验官 | 网龄成长计划 |
| --- | --- | --- |
| 框架 | 传统页面 + 混淆脚本 | Vue SPA |
| 防护 | **瑞数动态防护**（`$_ts.nsd` / `$_ts.cd`） | `devtoolGuard.auto.js`，配置为 `pcOnly: true` |
| 登录 | 北京移动手机号登录 | cmpassport 一键登录 + 短信登录，请求带 `User-Token` |
| 性质 | 资格制，有资格每月可领 | 按成长值 V1–V5 分档，每月可领 |

两个直接后果：**纯 `requests` 重放接口走不通**（瑞数要靠 JS 算动态 cookie），**必须用移动端 UA**（反调试脚本只在 PC 生效）。

方案：Playwright + Chromium，移动端伪装，注入登录态，**按按钮可见文字点击**，配置驱动。

## 三、Cookie 能活多久

没有官方说法，按两个站的技术栈拆开看：

| | `service.bj.10086.cn`（北京移动） | `dev.coc.10086.cn`（COC 活动平台） |
| --- | --- | --- |
| 主要凭证 | `JSESSIONID` + 持久化登录 cookie | `User-Token` |
| 机制 | `JSESSIONID` 是**会话 cookie**，服务端默认 30 分钟不活跃就回收；真正撑时间的是登录后下发的持久化 cookie | 服务端 token，带自己的过期时间 |
| 经验有效期 | 几天到两周 | 7~30 天，活动类 H5 常见 3~7 天 |

**但真正决定能不能用的是 IP，不是 token 本身的过期时间。**

GitHub 托管 runner 每次的出口 IP 都不一样（Azure 不同机房）。运营商风控很容易把「同一个 token 突然从另一个城市的机房 IP 访问」判成异常，直接踢下线甚至冻结。所以实际可用时间经常**明显短于** token 的理论有效期——这也是很多人反馈「昨天还好好的今天就失效」的主因。

缓解手段，按性价比排序：

1. **每周保活**（旧版方案，已停用定时）。`.github/workflows/keepalive.yml` 依赖旧 secrets `CMCC_ACCOUNTS_JSON` 等，当前三项月度流程不使用它；2026-12-28 已移除 schedule，仅保留手动触发。
2. **固定出口 IP**。上 self-hosted runner（家里的小主机 / NAS / 树莓派都行），IP 稳定，有效期能接近理论值，瑞数风控也宽松很多。
3. **失败即告警**。失效时任务以非 0 退出，GitHub 发失败邮件，配了 Webhook 还会推一条，不用你天天惦记。

保守预期：**托管 runner 上大概 1~3 周需要重抓一次；固定 IP 上通常能撑满一个月。**

## 四、目录结构

```
cmcc-auto-claim/
├── claim.py                      # 入口：账号 × 活动矩阵，先领取后兑换
├── cmcc/
│   ├── accounts.py               # 多账号解析
│   ├── browser.py                # 移动端上下文 + 三种格式凭证注入
│   ├── claimer.py                # 滚动加载 → 扫描按钮 → 点击 → 关弹窗
│   └── notify.py                 # 可选推送（企微 / Server酱）
├── config/activities.json        # 活动配置，改词不改代码
├── docs/capture-cookie.md        # 凭证怎么抓
└── .github/workflows/
    ├── monthly-claim.yml         # 每月 1/2/3 日
    └── keepalive.yml             # 旧版只读体检（已停用定时，手动触发）
```

## 五、多账号

所有账号塞进一个 Secret `CMCC_ACCOUNTS_JSON`（裸 JSON 或 base64 都行）：

```json
[
  { "name": "主号", "phone_tail": "8888", "cookie_bj": "JSESSIONID=...", "cookie_coc": "User-Token=..." },
  { "name": "副卡", "phone_tail": "6666", "cookie_bj": "...", "cookie_coc": "..." },
  { "name": "备用", "storage_state": { "cookies": [...], "origins": [...] } }
]
```

- `name` 只用于报表和 `--account` 过滤，随便起。
- `cookie_bj` / `cookie_coc` 支持 Cookie 原串、Cookie-Editor 导出的 JSON 数组、storage_state 三种格式。
- 某个号有 `storage_state` 时优先级最高（能带上 localStorage 里的 token）。
- 单账号老配置（`CMCC_COOKIE_BJ` / `CMCC_COOKIE_COC`）仍然兼容，不用改。

三个防风控的细节已经内置：

- 账号之间默认随机间隔 45~67 秒（`--account-gap` 可调）
- 每个账号独立 browser context，cookie 完全隔离，不会串号
- 某个号登录态失效后，该号剩余活动直接标记 `skipped`，不再白跑一遍浪费配额

## 六、领取后自动兑换

`config/activities.json` 里用 `phase` 分两段：`claim` 先跑，`redeem` 后跑。

兑换和领取在交互上是同一类操作（找到按钮 → 点 → 关弹窗），所以复用同一套引擎，只是多了个 `scope_texts`：

```json
{
  "id": "age_feedback_redeem",
  "phase": "redeem",
  "claim_texts": ["去使用", "立即使用", "立即兑换"],
  "scope_texts": ["流量"]
}
```

`scope_texts` 的作用是**只在包含「流量」的卡片里找按钮**——否则卡券中心那一屏的「去使用」会被无差别点掉，把话费券、会员券一起兑了。

内置了两条兑换配置：

| id | 状态 | 说明 |
| --- | --- | --- |
| `age_feedback_redeem` | 启用 | 在网龄活动页内找「去使用」，适用于券在活动页内就能兑的情况 |
| `coupon_center` | **默认关闭** | 全网卡券中心 `touch.10086.cn/i/mobile/mycoupons.html`，需要你先手动确认登录态和文案 |

`coupon_center` 之所以默认关，是因为它跨了域名（`touch.10086.cn`），登录态和 COC 不是一套。你手动打开确认过文案、确认 `cookie_coc` 能覆盖之后，把 `enabled` 改成 `true` 即可。

## 七、部署

```bash
cd cmcc-auto-claim
git init && git add -A
git commit -m "feat: 移动活动自动领取"
gh repo create cmcc-auto-claim --private --source=. --push
```

`Settings → Secrets and variables → Actions`：

| Secret | 必填 | 说明 |
| --- | --- | --- |
| `CMCC_ACCOUNTS_JSON` | 推荐 | 多账号数组，见上一节 |
| `CMCC_COOKIE_BJ` | 二选一 | 单账号老配置 |
| `CMCC_COOKIE_COC` | 二选一 | 单账号老配置 |
| `CMCC_STORAGE_STATE_B64` | 否 | 完整 storage_state，优先级最高 |
| `CMCC_NOTIFY_WEBHOOK` | 否 | 企微机器人 / Server酱 |

`Variables` 标签：

| Variable | 说明 |
| --- | --- |
| `CMCC_HEADED` | 设为 `1` 用 `xvfb-run` 有头模式跑。被瑞数拦、截图是验证页或白屏时先试这个 |

Secret 上限 48KB，base64 会膨胀 33%。5 个号 × 2 个 cookie 大约 20KB，够用；号再多就拆成多个仓库，或者只存 `storage_state` 精简版。

验证顺序：

1. Actions → 移动活动月度领取 → Run workflow → `dry_run` 勾上
2. 看 Step Summary 的表格和 artifacts 里的截图
3. 提示「没找到按钮」→ 打开 `artifacts/<账号>_<活动>.txt` 看真实文案，补进 `claim_texts`
4. 都对了再取消 `dry_run` 跑一次真实领取

## 八、定时策略

既然不是真限量，就不需要卡零点了。现在是：

```yaml
- cron: "0 2 1,2,3 * *"   # 北京时间每月 1/2/3 日 10:00
```

连跑三天，因为**脚本是幂等的**——已领取会识别成 `already_claimed` 直接跳过，多跑不会重复领。这样即使某天 GitHub cron 抽风延迟几十分钟、或者当天页面抽风，后面两天还能兜住。

`--at HH:MM:SS` 和 `--on-day N` 还留着，万一以后要抢点东西可以直接用。

## 九、已知限制

- **登录态会过期**，托管 runner 上尤其快（IP 漂移）。这是这套方案最大的不稳定源，靠保活 + 告警缓解，彻底解决要固定 IP。
- **机房 IP 有风控风险**。瑞数可能直接拦，截图会显示验证页或空白。先试 `CMCC_HEADED=1`，不行就上 self-hosted。
- **页面改版要维护**。`claim_texts` / `scope_texts` 是唯一需要跟着改的东西。
- **兑换链路不确定**。流量券到底在活动页内兑还是要去卡券中心，各活动不一样，需要你用 dry-run 的 artifacts 确认一次。
- 自动化操作可能违反运营商用户协议，账号风控风险自负，建议只在自己的号上用。
