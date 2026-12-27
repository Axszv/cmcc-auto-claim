# 网龄成长计划 2GB 领取 Runbook

记录 2026-12-19 09:34 成功领取 136****8743 的 2GB 流量月包券的完整方案、失败原因与复现步骤。

## 1. 最终成功方案

**GitHub Actions（ARM runner）+ root Redroid 模拟器 + Frida 17 attach 中国移动 App + 系统 WebView JS RPC + ADB 坐标点击 + SmsForwarder 短信转发。**

一句话：不在 PC 浏览器里模拟 App，而是把真实 App 跑在 Root 模拟器里，用 Frida 让 H5 认为 App 已登录，再在 App 的 WebView 环境里完成两段短信验证，并用截图坐标点击领取按钮。

关键实参：

| 项 | 值 |
| --- | --- |
| H5 URL | `https://dev.coc.10086.cn/coc/web6/ageFeedbackV2Yk/?pageId=1942831183737307136&channelId=P00000128720` |
| 手机号 | `13681128743`（家人号） |
| 工作流 | `.github/workflows/dex-dump.yml` |
| Frida 脚本 | `scripts/hook_webview.js` |
| Runner 脚本 | `scripts/frida_webview_hook.py` |
| 短信转发 | SmsForwarder → `https://sms.axs.dpdns.org/latest?token=TOKEN` |
| 坐标基准 | 1080×2280 |

## 2. 触发方式

```bash
TOKEN=$(printf 'protocol=https\nhost=github.com\n\n' | git credential fill 2>/dev/null | sed -n 's/^password=//p')
RELAY=$(cat tools/relay-token.txt)
PAYLOAD=$(python -c "import json,sys;print(json.dumps({'ref':'main','inputs':{'relay_token':sys.argv[1]}}))" "$RELAY")
curl --ssl-no-revoke -sS -X POST \
  -H "Authorization: Bearer $TOKEN" \
  -H "Accept: application/vnd.github+json" \
  https://api.github.com/repos/Axszv/cmcc-auto-claim/actions/workflows/dex-dump.yml/dispatches \
  -d "$PAYLOAD"
```

- `relay_token` 通过 `workflow_dispatch` 输入传入，**不提交进仓库**。
- Windows 本地 curl 需加 `--ssl-no-revoke`，否则可能报 `CRYPT_E_NO_REVOCATION_CHECK`。
- 等待完成后下载 workflow artifact，重点看 `diagnostics/frida-webview-hook.log`、`diagnostics/h5-final.png`。

## 3. 端到端步骤

1. **ARM runner 启动 root Redroid**，adb connect，关闭 richpush / CMIoT / 小米推送等会 native crash 的组件。
2. **安装最新中国移动 APK**，启动 `StartPageActivity`。
3. Frida server 17 启动，attatch 到主进程：
   - hook `LoginDataBridge` / `LoginDataImp` 的 `isLoginState`、`getCookie`、`getPhoneNumber` 等 getter，让 H5 认为 App 已登录；
   - hook `CookieManager` 记录 cookie 行为；
   - 通过 `StartPageActivity.startHomeActivity()` 和显式 Intent 打开 `CommonHtml5Activity`，URL 为上面的 `ageFeedbackV2Yk`。
4. **捕获 WebView**：`Java.choose('android.webkit.WebView')` 保存实例；JS 通过 `Handler(Looper.getMainLooper()).post()` 在 UI 线程执行，`ValueCallback` 回传结果。
5. **H5 登录**：
   - 页面显示 `noLogin.png` → JS click 打开发短信登录弹窗；
   - 用原生 `HTMLInputElement.prototype.value.setter` + `input/change` 事件写入手机号，触发 Vue `v-model`；
   - 点击 `.sfx` 获取验证码；
   - runner 从 SmsForwarder relay 用 `ts > baseline` 取新验证码；
   - 写入 `.c-input`，点击 `.login-btn`；
   - 成功后 cookie 里出现 `User-Token=...`，页面显示 `136****8743`。
6. **领取 2GB**：
   - 截图确认成长礼第一项是「2GB 流量月包券 / 立即领取」；
   - ADB 点击 `(849,1630)`；
   - 弹出「安全验证」 dialog，点「获取验证码」 `(719,1372)`；
   - 从 relay 取第二段验证码；
   - 点输入框 `(389,1372)` → `input text CODE` → `keyevent 4` 收键盘 → 点「确认领取」 `(540,1577)`。
7. **验证**：最终截图出现「恭喜获得 2GB 流量月包券」，提示 24 小时内到账，去中国移动 APP 卡券中心兑换。

成功日志标志：

```
[login] sms <第一段验证码>
[claim2] sms <第二段验证码>
[claim2] tapped 确认领取
[page final] ... 2 GB ...
```

## 4. 为什么 PC 浏览器方案都不成功

| 方案 | 失败原因 |
| --- | --- |
| Playwright / python 直接打开 `ageFeedbackV2` | 页面本身不是带 2GB 的成长礼版本；该 URL 只有成长礼抽奖、生日礼、惊喜礼、福利日，无直接领取按钮 |
| Playwright/Camoufox 打开 `ageFeedbackV2Yk` | H5 依赖 App 原生 JS Bridge（`leadeon.getYDRZToken`、`checkUID`、`getUserInfo`）和 App 登录态；PC 浏览器没有这些接口，拿不到有效 `User-Token` |
| 反检测 Camoufox | 只解决浏览器指纹，不解决**原生 bridge 缺失**和 App 会话缺失；H5 风控要的是 App 环境，不只是 UA/canvas 指纹 |
| 复用旧 `User-Token` / 手动塞 cookie | token 与登录会话/设备上下文绑定，过期或被风控后返回业务错误码（此前 code 10） |
| 只 hook `getCookie` 注入 JSESSIONID | 页面实际需要的是 `User-Token`（登录结果）和原生 bridge；单纯伪造 cookie 不能完成领取 |
| JS 直接点「领取」 | 按钮文案是「立即领取」，且当时读到的是错误的隐藏 WebView DOM；JS 选择器全部 miss |

核心结论：**这是 App WebView 内的活动，不是普通 H5 页面**。必须在 App 环境里跑，浏览器指纹再像也没用。

## 5. 试错与排查路径

1. 先怀疑验证码/登录：打通 SmsForwarder relay、修 403、修 token 传递；确认登录码能收到。
2. 再怀疑页面 URL：对比 `ageFeedbackV2`（pageId `1879720710683729920`）与本地脚本里的 `ageFeedbackV2Yk`（pageId `1942831183737307136`），换成后者才看到 2GB 卡片。
3. 再怀疑 DOM 选择：`innerText` 看不到图片 alt、`img[alt=2GB]` 不存在、按钮文案是「立即领取」；导出截图后才发现真实控件和坐标。
4. 再怀疑 WebView：Frida 捕获到的系统 WebView 是隐藏实例，截图里的页面在 X5 WebView；JS 读到的 DOM 与屏幕不一致，最终改为 ADB 坐标点击。
5. 再怀疑稳定性：Frida 16 hook `WebView.loadUrl` 导致 native crash；pushservice 反复崩溃；禁用推送组件、升级 Frida 17、改用 `Java.choose` 后才稳定。
6. 再怀疑线程：WebView 方法只能在主线程调用，RPC 线程直接调会抛 `RuntimeException`；改 `Handler(mainLooper).post()`。
7. 最后怀疑外部限流：服务端明确返回「获取短信验证码失败，请稍后再试！」，确认是 10086 日限，隔天恢复。

## 6. 注意事项

- **短信限流**：同一号码短时间多次发码会被 10086 拒绝，表现为 relay 无新短信 + H5 弹「获取短信验证码失败」。不要连续重试，等次日。
- **SmsForwarder 自启动**：小米安全中心省电优化会禁掉自启动；不发码时先确认 relay 里有没有新短信，别先改脚本。
- **relay token**：只能走 `workflow_dispatch` 输入或环境变量，不能进 git；GitHub runner 访问 relay 需浏览器 UA，否则 403。
- **坐标会随分辨率/版本变化**：`CLAIM_TAP` 等坐标按 1080×2280 标定；换设备或 App 版本后必须重新截图标定。
- **键盘遮挡**：输入验证码后必须 `keyevent 4` 收键盘，否则「确认领取」被键盘挡住。
- **两段短信**：登录码和领取安全码是两次独立请求，baseline 要在各自点「获取验证码」前重新取。
- **不要把 debug 日志里的手机号/token/cookie 外传**；日志只用于本地排障。
- **验证标准必须是截图**：不能只看 HTTP 200 或日志 posted；必须看到「恭喜获得 2GB 流量月包券」。

## 7. 失败处理速查

| 现象 | 先看哪里 | 处理 |
| --- | --- | --- |
| relay 403 | runner 请求头 / token | 加浏览器 UA/Accept/Referer；确认 token 通过 dispatch 输入传入 |
| relay 无新短信 | H5 弹窗文本 | 若显示「获取短信验证码失败」= 10086 限流，等次日 |
| `[claim] adb tap` 后无反应 | `h5-after2GB.png` | 重新截图标定按钮坐标 |
| JS `not-found` | 是否读错 WebView | 不要用 JS 点领取，直接用 ADB 坐标 |
| 最终无「恭喜获得」 | `h5-final.png` | 检查是否收键盘、第二段码是否输入、确认按钮是否点到 |
| App 启动即崩 | pushservice / Frida 版本 | 禁用推送组件；用 Frida 17；不要 hook `WebView.loadUrl` |

## 8. 换号复用与坐标风险

- 当前方案**不依赖真机 ADB 抓 `JSESSIONID` / `refreshSession`**。真机只负责通过 SmsForwarder 转发短信；`hook_webview.js` 里的 `COOKIE` 常量只是伪造给原生 bridge 的旧值，不是登录凭证。真正生效的是 H5 登录后下发的 `User-Token`。
- 换号要做的事：
  1. 改 `scripts/hook_webview.js` 和 `scripts/frida_webview_hook.py` 里的 `PHONE`；
  2. 确认该号活动页的 `pageId` / `channelId`，必要时改 `CommonHtml5Activity` 的 URL；
  3. 该号手机上的 SmsForwarder 要转发到同一 relay（或换对应 token）；
  4. 确认该号未领取、网龄符合、没有被 10086 发码限流；
  5. 跑完后看 `h5-final.png` 是否出现「恭喜获得」。
- 坐标点击是当前的稳定方案，但不是唯一方案。之所以没用 JS 点击：可见页面在 X5 WebView，Frida 捕获的是另一个系统 WebView；X5 的 `evaluateJavascript` 回调接口类型不同，UI dump 又读不到 WebView 文本。
- 后续页面若改版导致坐标变化， hardening 路径：
  1. 给 X5 WebView 注册 `com.tencent.smtt.sdk.ValueCallback` 并 hook `evaluateJavascript`，用 DOM 选择器点击；
  2. 或对截图做 OCR/模板匹配，动态定位「立即领取」和「确认领取」按钮中心；
  3. 或逆向 H5 领取接口，直接用 `User-Token` 调接口（工作量最大）。

## 9. 登录态保留与 refresh

当前方案**不保留登录态，也没有 refresh 机制**：每次 workflow 都是全新 Redroid 容器 + 全新安装 APK，必须从登录短信码开始跑。领取安全验证码无法避免；登录码理论上可以省掉，但要额外做状态持久化。

### 2026-12-27 持久化实测结论

- **网龄（Redroid/H5）不可跨 run 复用**：在分支 `feat/state-persistence` 用 1203 实测：登录后导出 `CookieManager`（含 `User-Token`）和 `localStorage`（含 `loginExpireTime` 等 26 个 key），下次运行注入全新 Redroid 后页面仍判 NOLOGIN。原因：`User-Token` 约 30 分钟过期，且会话与登录时的设备/IP 绑定；GitHub 托管 runner 每次出口 IP 不同，跨 run 直接被判失效。注入同时覆盖系统 WebView 与 X5 `CookieManager` 也一样。**结论：网龄维持每次短信登录 + 领取安全码，不做持久化。**
- **体验官（camoufox）已持久化**：`service.bj.10086.cn` 的 storage_state 可跨 runner 复用。按手机号存 Secret `TYFREE_STATE_*`：登录成功写回，下次运行前还原；有效则跳过图形验证码和短信①，失效自动回退重新登录。实测 1203：首次登录保存 7851 字节，4 分钟后重跑「已有登录态，跳过登录」。
- **流量券（coupon）已持久化**：`COUPON_STATE_*` + `ensure_login.py` 自动滑块重登，见第 17 节。

可选 hardening（按工作量）：

1. **按号码持久化 H5 cookie**：登录成功后把 `CookieManager` 的 `User-Token`、相关 `dev.coc` cookie 导出；下次运行前通过 Frida `CookieManager.setCookie` 注入。用 `phone` 作为 cache key / secret 名做多号隔离。
2. **持久化 App 数据**：保存 Redroid 里的 app data（MMKV / SharedPreferences / WebView cookie），下次启动前恢复。更完整但更重，且 token 放进 Actions cache 需注意权限。
3. **refresh 接口**：逆向 H5 的 token 续期逻辑（如 `user/loginCheck` / `getToken`），在 token 失效时无短信刷新。工作量最大。

注意：GitHub Actions cache 不是 secret；若要保存 `User-Token`，优先放 repo secrets 或加密后再存，按手机号分 key，避免串号。当前为稳定优先，不做持久化，接受每次两段验证码。

## 10. 2GB 券自动兑换（claim_redeem）

- 默认模式 `claim_redeem`：领取成功后点成功弹窗「去查看」`(540,1495)`，进入总卡券中心，再选网龄成长计划的 2GB 券兑换。
- 已领过券时可用 `redeem` 模式：从网龄页「2GB 流量月包券 / 本月已领取 / 去使用」`(849,1630)` 直接进入卡券中心。
- 卡券中心加载慢，等待 60 秒；随后点 2GB 券「去使用」`(886,1193)` → 卡券详情底部「去使用」`(540,2121)` → 第三段短信验证。
- 验证弹窗：获取验证码 `(842,1948)` → 输入 `(475,1948)` → `keyevent 4` 收键盘 → 确定 `(540,2105)`。
- 来源校验：卡券中心文本须含「2GB」「网龄」，详情页须含「网龄成长计划」；空文本只告警，明确不匹配则中止，避免误领其他券。
- `probe` 模式只走到验证弹窗前，不输入验证码、不消耗券。

## 11. 卡券中心抓包进展

- `capture` 模式：Redroid 装系统 CA + mitmdump，产物 `coupon_capture.mitm`（8.1MB）已能解密 App WebView 流量。
- 卡券中心页面 `mycoupons.html` 加载了，但停在骨架屏：`appsso2.js` 调 `leadeon.getUserInfo` / `checkSessionIsvalid`，Redroid 里没有真实 App 登录态，SSO 初始化失败。
- 从 `requiretool_8ffd4c2.js` 找到接口名录：`v1/cust/couponQry/`、`v1/cust/couponTypeQry/`、`v1/cust/couponRedeem/`、`v1/cust/couponReceive/`、`v1/cust/rightsCouponsUse/` 等。
- `appsso2.js` 中有 `/i/v1/cust/initMessage` 初始化接口，AES key/iv 由常量数组拼接得到：`043AOQGK6ykklyZA`，请求体 `{data, channel:"12"}`，`data=AES(JSON.stringify({UID, sign, deviceInfo}), key, iv)`。
- 下一步：hook `com.mc10086.cmcc.core.jssdk.privacy.user.YinSiUserInfo.getUserInfo()` 伪造 token，让 `appsso2` 初始化成功，再抓 `couponQry` / `couponRedeem` 的真实请求参数。

## 12. 真机实际兑换记录（2026-12-19 16:05，136****1203）

- 入口：`https://dx.10086.cn/A/aIU7Gw`，App 内 `CommonHtml5Activity`。
- 卡券列表先上滑，把「2GB流量兑换券」滑到屏幕中上部，避开底部悬浮广告，否则「去使用」会被广告接管。
- 真机 1080x2340 坐标：
  - 2GB 券「去使用」：`(907, 995)`
  - 弹窗「获取验证码」：键盘弹起后约 `(864, 1058)`
  - 验证码输入框：`(432, 1923)`
  - 弹窗「确定」：`(540, 2167)`
- 流程：点 2GB 券「去使用」→ 弹窗「是否立即使用该优惠券？」→ 点「获取验证码」→ 短信 `106589666300` 下发 6 位码 → 填码 → 点「确定」。
- 成功提示：「兑换中，卡券兑换中，预计24小时内到账」，随即 10086 到账短信确认「统一营销流量月包-2GB」立即生效。
- 说明：真机只用于对照真实流程和取真实登录态，线上仍走 Actions；Redroid 已把卡券中心固定等 60s 改成轮询最多 300s，验证美国 IP 是否只是加载慢。

## 13. 当前代码固化点

- `scripts/hook_webview.js`：getter fake、CookieManager hook、UI 线程 JS RPC、WebView 实例收集。
- `scripts/frida_webview_hook.py`：
  - `CLAIM_TAP`、`VERIFY_GET_CODE_TAP`、`VERIFY_INPUT_TAP`、`VERIFY_CONFIRM_TAP` 为标定常量；
  - `relay_latest()` 用浏览器 UA 取短信；
  - `drive_login()` 完成登录 + 两段验证码领取；
  - 自动导出 `h5-loggedin.png`、`h5-after2GB.png`、`h5-final.png`。
- `.github/workflows/dex-dump.yml`：ARM runner、Redroid、Frida 17、禁用推送服务、`relay_token` 输入、280s 超时。

## 14. 线上直调 API 方案（2026-12-19，不依赖 Redroid / 真机 ADB）

真机实际兑换后，从卡券中心页面 JS 与原生调用中还原出完整 HTTP 链路，已在本地用浏览器登录态验证查询接口，并把兑换链路固化为线上脚本。

- 登录态：`tools/coupon_center_state.json` 中的 `touch.10086.cn` Cookie。线上通过 repo secret `COUPON_STATE_JSON` 注入，不进代码仓库。
- 查询：`POST /i/v1/cust/pcardAndGiftQry/<user_id>`，请求/响应均为 AES-GCM + 双层 base64；`user_id` 是手机号 AES-CBC(key=iv=`043AOQGK6ykklyZA`) + 双层 base64。
- 发码：`POST /i/v1/cust/commonSms/<user_id>`，AES-CBC + 双层 base64。2GB 流量券对应 `msgType="03"`、`busiActId=activityId`、`pcardNo`、`pCardName=couponValue+unitFormat+pCardTypeName`。
- 兑换：`POST /i/v1/cust/flow/coupongive/<user_id>`，AES-CBC + 双层 base64。参数 `cardVersion/channel/payPhoneNo/pCardNo/phoneNo/smsCode/wtAc/wtAcId/smsCheck`。
- 风控预热：页面在发码后、兑换前调用 `GET /i/v1/pay/getRiskToken/<user_id>`；失败不阻断直调流程，仅记录日志。
- 短信：SmsForwarder → `https://sms.axs.dpdns.org/latest`，按 baseline `ts` 取新码；线上 token 存 repo secret `RELAY_TOKEN`。
- 脚本：`tools/coupon_api.py` 支持 `query` / `redeem`，`DRY_RUN=1` 只打印参数不实际发码或兑换；`tools/capture_redeem_requests.py` 用同源页面原生模块拦截请求，不产生真实短信。
- 工作流：`.github/workflows/coupon-direct-api.yml`，手动触发，参数 `phone/target_name/relay_account/sms_codes/channel/dry_run`，运行 `python tools/coupon_api.py redeem` 并上传日志。2GB 券标注「限客户端内兑换」，所以 `channel` 默认用 `11`（中国移动 App 渠道），与真机成功流程一致。
- 查询必须带 `status="1,8,9,21"`，与 APP「可使用」tab 的 `choseStatus` 默认值一致。早期脚本传空 `status`，把 6 张 `couponStatus=4/10` 的过期历史券也算进去，才出现「API 14 张 / APP 8 张」的差异；修正后本地查询也返回 8 张，与 APP 一致。
- 当前账号的 2GB 券已在真机兑换成功：真机当时显示「可使用(9)」= 现有 8 张 + 那张 2GB 券。再次运行前需要有未兑换的 2GB 券。脚本按 `busiType=ll01 && pCardType=001` 或名称关键字定位，找不到时直接退出并列出当前券名，避免误兑换其他券。
- 调试时可设 `INCLUDE_ALL_STATUS=1` 看全部历史券，但正常 `redeem` 流程不要用。

## 15. 6912 号线上自动兑换验证（2026-12-19 17:57，136****6912）

这条链路完整跑通，证明 Actions 上不依赖真机 ADB 也能完成兑换。

- 结果：`retCode=000000 retMsg=成功`，券数从 36 降到 35，「2GB流量兑换券」从可用列表消失；短信确认「订购成功后立即生效，有效期至本月底」。
- 关键差异：6912 的 2GB 券是**权益券** `busiType=qy01 / pCardType=004`，跟 1203 的 `ll01/001` 流量券不是一条路径：
  - 查询列表里 `smsCheck=null`，但 `pcardInfoQry` 详情里是 `smsCheck=1`，必须先查详情才知道要发码；
  - 兑换接口是 `POST /i/v1/cust/rightsCouponsUse/<user_id>`，参数 `customerId/loginType/activityId/pcardPassword/busiType/pcardType/channelId/goodsId/smsCode`；
  - `channelId` 必须用 `12`（H5），传 `11` 会返回 `400010 渠道参数非法`；`goodsId` 用详情里的 `stallId=58814`。
- 发码坑：`commonSms` 在有 `aqjg_cmcc_month` 时走带 `msgId` 的 W 加密，本地 CBC 直接调会返回 `999999 省份短信下发接口返回下发失败`。最终方案是用 Playwright 在同源页面调用原生 `newCoupon.sendSms`（`msgType=05`），页面自己加密发码，relay 正常收到 `106589666300` 的兑换码。
- 登录态：6912 用 `pw_coupon_center_probe.py` 重新登录（relay 收 `10086910` 验证码），存 `tools/states/13611136912_coupon.json`，并写入 GitHub Secret `COUPON_STATE_6912`；workflow 用 `state_secret` 输入选择。
- 踩坑：workflow 的 `dry_run` 传字符串 `"false"`，Python 用 `if env("DRY_RUN")` 会被当真；已改为 `flag()` 函数把 `false/0/no/off` 视为假。
- 线上 run：演练 `50472987349`（DRY_RUN）、真实兑换 `50473191704`（当时被 dry-run bug 挡住）、最终成功在本地直调验证；券已核销。

## 16. 8743 线上真实兑换 + 滑块方案（2026-12-20 10:21）

**最后一步线上验证完成**：run `50569655407`（`https://github.com/Axszv/cmcc-auto-claim/actions/runs/50569655407`），全程在 Actions 上，`retCode=000000 retMsg=成功`，券数 26→25，「2GB流量兑换券」消失。日志完整链路：查券 → 详情（`smsCheck=1`, `stallId=58814`）→ 页面原生发码（`msgType=05`）→ relay 收码 `486758` → 直调 `rightsCouponsUse` 成功。

### 滑块验证码方案（天爱 tianai-captcha）

- 登录页用 `login.10086.cn/platform/js/tac.min.js`，滑块元素 id 前缀 `tianai-captcha-slider-*`，背景图 600x360、拼图 110x360，确认是 dromara/tianai-captcha。
- **因果确认**：`new_touch.js` 里 `sendsms(id)` 只在 TAC 的 `validSuccess` 回调里调用。滑块不过 → 不发短信。之前 6912 能收到码，是滑块实际通过了（`codeResult` DOM 值不可信，要看 `/check` 响应）。
- `/check` 请求体：`{"id":"SLIDER_xxx","data":{"bgImageWidth":300,"bgImageHeight":180,"startTime":...,"stopTime":...,"trackList":[{x,y,type:down|move|up,t(ms)}...]}}`。通过返回 `{"code":200,"msg":"OK","success":true}`，失败 `4001 基础校验失败`。
- **缺口识别算法**（`tools/solve_slider.py`）：缺口是原图被挖空后叠半透明层，拼图图案与背景该位置最不匹配。用拼图块带 alpha mask 做 `TM_CCORR_NORMED`，取**最低分**位置为缺口；缺口 y 与拼图内容 y0 同带，限定 `y0±12` 搜索提升稳定性。拖动距离 = `(缺口x - 拼图内容x0) * (显示宽/原图宽)`。
- **人类轨迹**：40 步 ease-out（快起慢停）+ 每 7 步 y 抖动 1px + 18~26ms 随机间隔，末段停 400ms 再松手。实测多次一次通过。
- **完整登录脚本** `tools/login_with_slider.py`：单浏览器会话内过滑块 → 收码 → 填码提交 → 保存 state。关键坑：baseline 必须取**脚本启动时刻**的墙钟时间戳，不能用滑块通过时刻（短信在滑块校验成功时就异步下发了，可能早于通过时刻）；也不能用 relay 当前 ts（会把刚到的码当旧码）。
- 用 CODE 喂码的 `pw_coupon_center_probe.py` 单独跑会 `authFail=loginfail`，因为新会话没有滑块校验凭证——必须与过滑块在同一会话。

### 账号登录态

- 8743 登录态存 `tools/states/13681128743_coupon.json`，写入 Secret `COUPON_STATE_8743`；6912 是 `COUPON_STATE_6912`；1203 用默认 `COUPON_STATE_JSON`。workflow 的 `state_secret` 输入选择。

## 17. 线上全自动闭环：登录态过期自动重登（2026-12-20）

针对「登录态能否长期不过期」的实测与修复：

- **实测**：6912 昨天 17:49 的 state，今天 10:47 查询返回 `retCode=500003 not login.but must login.sso flag`——**登录态会过期**，Secret 不能一劳永逸。App 内 `AutoRefreshCookieManager` 每 28 分钟刷新（`1680000ms`，`URL_CODE=90000`），但那是 App 机制，H5 直调拿不到。
- **修复**：新增 `tools/ensure_login.py`，workflow 在兑换前先跑它：
  1. 用当前 state 查询一次，`000000` 则直接复用；
  2. `500003` 则自动过天爱滑块 → relay 收码 → 填码登录 → 保存新 state；
  3. 发生重登时 workflow 用 GitHub API 把新 state 写回同名 Secret，供下次复用。
- 实测：用已过期的 6912 state 跑 `ensure_login.py`，attempt 1 过滑块、收码 `051504`、`has_sso=True`，新 state 查询 `000000`。**线上全自动闭环成立**。
- 滑块脚本**必须**进 workflow——之前说「滑块只影响本地登录、线上兑换不依赖」是错的：登录态一过期，线上就卡在登录，滑块是必经环节。

### 滑块算法通用性（通解性实测）

- `tools/benchmark_slider.py` 用 12 张独立 captcha（缺口 x 从 132 到 488、y 从 9 到 198）测试：**8/12 通过，单次通过率 67%**。
- 算法是通解（对任意缺口位置计算，不绑定特定图片）：拼图带 mask 模板匹配取最低分定缺口 + ease-out 人类轨迹。失败集中在缺口识别偏移或距离接近轨道上限（>242px）。
- `login_with_slider.py` 有 10 次 attempt 循环，67% 单次通过率下 10 次内成功率 ≈ 99.98%，实战足够。
- 必须每次 reload 页面取独立 captcha 重算，不能复用同一张图。

### 代理

- 本机 git push 直连 github.com:443 不稳定；代理 `127.0.0.1:10808` 可用，`127.0.0.1:7897` 不通。推送用 `HTTPS_PROXY=http://127.0.0.1:10808 git push`。

## 18. 体验官 3GB 接入 Actions 全流程打通（2026-12-20）

**线上 run `50595088601` 证明整条链路在 Linux runner 上跑通**。日志完整链路：
patchright+chromium+xvfb 过瑞数 → OCR 图形验证码（第7次过）→ 发码 → relay 收 `762485` → 登录 → 点产品 → 识别到「本月已领取」弹窗。

最终结果是 `already_claimed`（1203 在 12-14 已领），但这是账号客观状态，非技术问题。已把 `already_claimed` 改成返回码 0（跳过而非失败），下月自然真正领取。

### 关键纠正（走了弯路）

- **CDP 坑 12-14 就踩过**：README 第7条写明——原生 Playwright 400 白屏，patchright 抹掉 `Runtime.enable` 等 CDP 特征后 48 个 200；关键是 `launch_persistent_context` + **不能用 `page.route()`**（启用 CDP Fetch 域被瑞数抓到）。我之前误以为瑞数升级、改用 camoufox，是没仔细看 12-14 上下文。
- **不是短信限流**：relay 历史里 14:43 有码 `842783`（用户手动那次），SmsForwarder 正常；线上那次收不到是偶发单次未下发。
- **F12 白屏根因**：用户 HAR 显示 F12 打开时 `service.bj.10086.cn/nwt/portal/assets/js/*` 全 status=0，关掉 F12 立刻正常——瑞数检测开发者工具，印证 patchright（非 CDP）方向对。

### 线上配置（bj-claim.yml）

- `runs-on: ubuntu-latest` + `xvfb-run -a`（瑞数检测 headless，必须跑有头）
- `--engine patchright --channel chromium`（本地 msedge、线上 chromium，两者都能过瑞数，实测 48 个 200）
- 不注入 state：12-14 成功就是全新会话从头登录，复用 state 反而 body 空
- 图形验证码：`cmcc/captcha.py` ddddocr 多尺度投票（1-5x）+ 安全求值，实测 `42+12`→54、`46-21`→25
- 两段短信：relay + ts 基线跳过旧码，http_provider 带浏览器 UA

### OCR 识别率

实测单次约 30-50%（干扰线+字符粘连），靠 `claim_bj.py` 的 10 次重试兜底，线上第7次才过。识别错时多为读出多余字符（如 `28-197` 实为 `28-19`）。若后续要提升，可考虑 AntiCAP（YOLO+CRNN，但 Python ≤3.13 限制）或训练专用模型。

### 最初目标最终状态

- 网龄 2GB：领取 ✅ / 兑换 ✅ / 自动重登 ✅（全线上）
- 体验官 3GB：领取链路 ✅（线上跑到结果弹窗），因 1203 本月已领返回跳过；下月自然月重置后应真正办理成功

## 19. 体验官接码链路排错（2026-12-20，仍未拿到真实领取成功 run）

线上多次跑到不同环节失败，逐个修复了真 bug，但**始终没走到二次接码**（无体验官办理验证码短信）：

- **短信时效**：收码花 55 秒 + 处理，登录随机密码超 5 分钟有效期 → "登录后没有回跳活动页"。需在收码后立即提交，减少中间等待。
- **多号隔离**：`.edge-profile` 硬编码导致多号共用登录态；已改成 `.edge-profile-{phone}`（commit `30f85db`）。
- **弹窗误判（关键）**：`popup_state()` 用 body 全文匹配「已领取任意」等词，而页面顶部**常驻规则说明**里就有「如您已领取任意一款产品，请间隔30天」——导致可领状态被误判成"已领"。截图佐证：6912 实际弹的是「恭喜您/开心收下」（家人手机 + 自动化截图都证实）。已改为：先检查"开心收下"按钮可见性，失败弹窗必须同时含"领取失败"+"请下月再来"（commit `68f065c`）。
- **点击按钮**：`.twoPop .ik.ik4` 可能命中弹窗关闭 X 而非"开心收下"；改为优先按文本 `text=开心收下` 点击（commit `dfabcac`）。
- **前导零**：OCR 读 `16+07`，Python `ast.parse` 报语法错；归一化去前导零（commit `678c78e`）。
- **success 判定**：`already_claimed` 不能再返回 0（会误报成功），改为退出码 3，workflow 标 warning（commit `690c472`）。

**当前状态**：判断成功标准是"实际领取（二次接码、结果页办理成功）"，目前所有 run 都没走到二次接码页。代码已修好上述 bug，但还差一次成功的线上验证。待收码时效问题优化后重跑。

## 20. 体验官二次发码 sendDXSMS 400 根因（2026-12-20，仍未解决）

链路已能稳定走到二次验证页（reload 改为 about:blank 中转导航后），但点"获取验证码"时：

```
GET https://service.bj.10086.cn/nwt/portal-bff/api/mtsms/v1.0/sendDXSMS?XEbtxIBt=<动态token>
→ 400，响应体为空（瑞数拦截特征）
页面提示：很遗憾 Request failed with status code 400
```

对比 12-14 本机成功记录（tools/out/271_net.json）：**完全相同的 GET sendDXSMS?XEbtxIBt=...，返回 200**。差异：

| 维度 | 12-14 本机成功 | 线上失败 |
|---|---|---|
| 浏览器 | patchright + 本机 Edge | patchright + msedge（已在线装 Edge） |
| token | `amVUTsAAqWcuKLLwA2UmIEvzrSX...` | `a5eHC8GAqWhTSccVw-r4Z6GRDhb6tWHj...` |
| 响应 | 200 | 400 空 body |
| IP | 家庭宽带 | GitHub Actions 数据中心 |

已排除：浏览器指纹（装 Edge 后仍 400）、导航方式（reload/新标签都 400）、按钮点击（JS click 已生效，请求确实发出）、relay/短信转发（请求根本没到发短信那步）。

**最可能根因**：瑞数对 sendDXSMS 这个特定 API 的动态 cookie（$_ts）校验，自动化环境/数据中心 IP 下生成的 token 不被接受。这是瑞数 WAF 层面，非业务逻辑。

**下一步可选**：① 代理到家宽出口 IP 再试；② 用真实浏览器手动完成二次接码（半自动，README 里的推荐路线）；③ 抓 12-14 成功的完整请求头对比 cookie 差异。

### 补充：token 长度证据（2026-12-20 续）

- 12-14 本机成功 sendDXSMS 的 `XEbtxIBt` 参数约 400 字符（多段加密数据，含 crypto 初始化产物）。
- 线上失败的 token 短得多（日志截断显示 ~90 字符）。
- 12-14 从点确认到点发码间隔 8 秒（271_net 时间戳），脚本已加 9 秒等待，但线上仍 400。
- 判断：二次验证页的 WASM/crypto 在自动化环境（CDP 残留 / 数据中心 IP）下未完整初始化，
  生成的 token 不完整 → 瑞数拒绝。这是 WAF 层，HTTP 层面无法伪造。

**结论与建议**：体验官二次接码这一步，本机真人浏览器可成功、线上自动化被瑞数卡。
可选路线：
1. 半自动（README 推荐）：Actions 跑到二次验证页时推送通知，人工在自己的手机/浏览器完成发码+确认；
2. 家宽出口代理：给 Actions 配住宅代理 IP 再试 sendDXSMS；
3. 反向工程 token 生成算法（WASM），成本高。
网龄 2GB 全链路已线上跑通，不受此影响。

## 21. 换号 + 本机复现实验结论（2026-12-20 晚）

用户要求本机用同环境同操作复现、换号再试。结果：

| 实验 | 环境 | sendDXSMS |
|---|---|---|
| 6912 线上 | Linux+Edge+patchright | 400 |
| 8743 线上 probe | Linux+Edge+patchright | 400 |
| 8743 本机 probe | Windows+Edge+patchright（家宽） | 400 |

**排除**：号码限流、数据中心 IP、浏览器类型、Edge/chromium、页面导航方式、按钮点击、relay。三个号 + 本机全 400。

**请求序列对比（12-14 成功 vs 现在失败）完全一致**：
```
keys/v1.0/get ×2 → needLoginPublic/getJtchannel → common/getChannelSource
→ bj_sdc_load.js → sendDXSMS
```
所有前置请求都正常调用，keys/get 也调用了 2 次。差异只在 sendDXSMS 的 `XEbtxIBt` token 加密内容：
- 12-14 成功：248 字符
- 现在失败：83 字符

**结论**：这是瑞数 WASM 加密层对自动化环境的对抗（token 由 WASM 基于浏览器运行时环境生成，自动化环境下生成残缺）。HTTP 请求序列层面无法区分/伪造。

新增 `--probe` 模式和 workflow probe 输入：走到二次验证页点发码后即停，绝不领取，用于安全诊断。

## 22. camoufox 线上成功 + 三项需求整合（2026-12-21）

### 体验官 3GB：camoufox 突破

12-20 晚实验确认：手动 Edge 200；patchright（`launch` / `connect_over_cdp` / 真实 `mouse_event`）均 400 → 瑞数检测 CDP 连接本身。

12-21 改 camoufox（Firefox 159 Linux）+ xvfb：
- 线上 probe（8743）：sendDXSMS **200**
- 线上真实领取：6912（run `50720412054`）、8743（run `50722174336`）均成功（`showBLJG` 200，重跑显示“您已领取其他权益 请下月再来哦～”）

关键修复（都已提交）：
- workflow 加 `engine` 输入（patchright/camoufox）+ `GITHUB_TOKEN`（camoufox fetch 避免 GitHub API 403）
- Firefox 下 force click 不生效 → **JS click fallback**（`.ik.ik4`）
- OCR `=?` 误识别为 `-7` → `strip_question_mark_noise()`（`cmcc/captcha.py`）
- 结果判定改用 **`showBLJG 200`**（Firefox 下 proResultPage 白屏）
- 本机 camoufox 白屏（Windows Firefox Vue 不渲染），线上 Linux 正常

### 三项需求最终方案

| 需求 | 方案 | 脚本 | 线上状态 |
| --- | --- | --- | --- |
| 体验官 3GB 领取 | camoufox + xvfb | `claim_bj.py` | ✅ 6912/8743 |
| 网龄 2GB 领取 | ARM Redroid + Frida + ADB | `scripts/frida_webview_hook.py` | ✅ 8743 |
| 流量券兑换 | 直调 API + 滑块重登 | `tools/coupon_api.py` | ✅ 1203/6912/8743 |

### 整合流水线

`monthly-claim.yml` 每月 1/2/3 日 10:00（北京时间）跑三个 job：
- `netage`（ubuntu-24.04-arm）：网龄 2GB 领取（Redroid + Frida，mode=claim）
- `tyfree`（ubuntu-latest）：体验官 3GB 领取（camoufox）
- `coupon`（ubuntu-latest）：流量券兑换（ensure_login + coupon_api）
