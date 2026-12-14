# 凭证获取

GitHub Actions 收不到短信、扫不了码，所以**登录这一步必须在你自己设备上完成一次**，然后把登录态交给 Actions 复用。

## 多账号：一个 Secret 搞定

推荐把所有账号塞进 `CMCC_ACCOUNTS_JSON`：

```json
[
  {
    "name": "主号",
    "phone_tail": "8888",
    "cookie_bj": "JSESSIONID=xxx; UID=xxx",
    "cookie_coc": "User-Token=xxx"
  },
  {
    "name": "副卡",
    "phone_tail": "6666",
    "cookie_bj": "JSESSIONID=yyy; UID=yyy",
    "cookie_coc": "User-Token=yyy"
  }
]
```

`cookie_bj` / `cookie_coc` 的值就是下面任一格式的原文。整个数组也可以再套一层 base64。

如果某个号要带 localStorage 里的 token，用 `storage_state` 字段代替：

```json
{ "name": "主号", "storage_state": { "cookies": [...], "origins": [...] } }
```

只跑单号的老配置也还支持（三个独立 Secret，见下表），优先级低于 `CMCC_ACCOUNTS_JSON`。

## 单账号 Secret（兼容用）

| Secret | 用途 |
| --- | --- |
| `CMCC_COOKIE_BJ` | 北京移动 `service.bj.10086.cn` 的登录态 |
| `CMCC_COOKIE_COC` | 中国移动 COC `dev.coc.10086.cn` 的登录态 |
| `CMCC_STORAGE_STATE_B64` | 完整 storage_state（含 localStorage 里的 token），优先级最高 |
| `CMCC_NOTIFY_WEBHOOK` | 可选，失败/结果推送到企微机器人或 Server酱 |

支持三种粘贴格式，随便哪种都能直接用：

1. **Cookie 请求头原串**：`JSESSIONID=xxx; UID=xxx; ...`
2. **Cookie-Editor 导出的 JSON 数组**
3. **Playwright storage_state JSON**：`{"cookies":[...],"origins":[...]}`
4. 以上任意一种再套一层 **base64**

---

## 方法 A：手机抓包（最稳，推荐）

1. 手机装 Stream / Proxyman / HttpCanary，开启 HTTPS 抓包并信任证书。
2. 用手机浏览器打开活动页，完成登录（短信验证码 / 一键登录）。
3. 在抓包记录里找目标域名的请求：
   - 北京移动：`service.bj.10086.cn`
   - 网龄：`dev.coc.10086.cn` 或 `obsp.coc.10086.cn`
4. 复制该请求的 **Cookie 请求头整串**，粘进对应的 Secret。

> 抓 `POST` 请求更保险，因为登录后首个请求会带上完整的 Set-Cookie 结果。

## 方法 B：电脑浏览器 DevTools

1. Chrome 打开 `chrome://settings/` 关掉「使用硬件加速」无所谓，关键是按 `F12` 打开开发者工具。
2. 切到手机模拟：`Ctrl+Shift+M`，选 iPhone。
3. 访问活动页并登录。
4. `Network` 面板 → 刷新 → 点任意一条该域名的请求 → `Headers` → 复制 `Cookie:` 后面那一整串。

## 方法 C：Cookie-Editor 扩展导出（要连 localStorage 时用这个）

1. 装 Cookie-Editor（Chrome/Edge 扩展商店）。
2. 登录活动页后点扩展 → `Export` → `Export as JSON`，复制整段数组。
3. 直接作为 Secret 值，或先 `base64 -w0` 再存。

如果页面把 token 放在 `localStorage`（网龄页面的 `User-Token` 有可能是这种），方法 C 拿不到。这时用方法 B 之外的方式：

- DevTools → `Application` → `Local Storage` → 手动抄键值；
- 或者干脆用 `storage_state` 格式自己拼：

```json
{
  "cookies": [ ...方法C的数组... ],
  "origins": [
    { "origin": "https://dev.coc.10086.cn", "localStorage": [{"name": "User-Token", "value": "xxx"}] }
  ]
}
```

再 `base64 -w0 storage.json` 存进 `CMCC_STORAGE_STATE_B64`。

---

## 有效期与失效判断

- 运营商 H5 登录态通常 **7~30 天**，但风控或改密会提前失效。
- 失效时 workflow 会以失败退出（`auth_required`），GitHub 会给你发失败邮件；配了 Webhook 也会推一条。
- 收到提醒后重抓一次、更新 Secret 即可，其余月份全自动。

## 安全提醒

- Cookie 等于账号登录态，只放 GitHub Secrets，**不要写进代码或提交历史**。
- 建议单独开一个仓库、设为 private。
- 用完可以在移动 App 里「退出所有设备」让旧凭证失效。
