"""北京移动「体验官活动」领取流程（已实测跑通）。

实测时间 2026-12-14，账号 136****1203，结果：办理成功，3GB 服务包即刻到账。

链路：
    tyFreeProPage ──302──> login.10086.cn/html/bj/touch.html
      手机号 + 勾协议 + 图形算术验证码 + 获取随机密码（短信①）
      填随机密码 → 登录 → 回跳 tyFreeProPage
    点 .prize-item（体验官服务包）→ .twoPop .ik.ik4
      ──> mtSMSValidationV1
      #time 取码（短信②）→ #inp 填码 → .gbbtn 确认订购
      ──> proResultPage「办理成功！」
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

ACTIVITY_URL = "https://service.bj.10086.cn/nwt/portal/tyFreeProPage"
SMS_PAGE = "https://service.bj.10086.cn/nwt/portal/mtSMSValidationV1"
RESULT_PAGE_MARK = "proResultPage"

# 页面元素（2026-12 实测）
SEL_PHONE = "#mloginName"
SEL_AGREE = "#loginCheckBox2"
SEL_CAPTCHA_INPUT = "#inputCode2"
SEL_CAPTCHA_IMG = "#captchaImg2"
SEL_GET_PWD = "#getSMSPwd, .gain"
SEL_SMS_PWD = "#smsNum"
SEL_LOGIN_SUBMIT = "#smsSubmit"
SEL_PRIZE_ITEM = ".prize-item"
SEL_POPUP_OK = ".twoPop .ik.ik4"
SEL_SEND_CODE = "#time"
SEL_CODE_INPUT = "#inp"
SEL_CONFIRM = ".gbbtn"


@dataclass
class FlowResult:
    ok: bool = False
    stage: str = ""
    message: str = ""
    screenshot: str = ""
    steps: list[str] = field(default_factory=list)
    fresh_login: bool = False

    def log(self, text: str) -> None:
        self.steps.append(text)
        print(f"  · {text}", flush=True)


def _dump_captcha(page, out_dir: Path) -> Path:
    """把图形验证码取出来存盘，交给人工/OCR 识别。

    直接用 Playwright 的 element.screenshot() 截取 <img>，跨 Chromium/Firefox 通用。
    早期用 fetch+TypedArray 在 Firefox(camoufox) 下会触发 Xray 限制。
    """
    path = out_dir / "captcha.png"
    try:
        page.locator(SEL_CAPTCHA_IMG).screenshot(path=str(path), timeout=10000)
        return path
    except Exception:
        pass
    # 兜底：fetch 取图（Chromium 下可用）
    data_url = page.evaluate(
        """async () => {
            const img = document.querySelector('#captchaImg2');
            if (!img) return null;
            const res = await fetch(img.src + '&_r=' + Date.now(), {credentials: 'include'});
            const buf = new Uint8Array(await res.arrayBuffer());
            let bin = '';
            for (let i = 0; i < buf.length; i++) bin += String.fromCharCode(buf[i]);
            return 'data:' + (res.headers.get('content-type') || 'image/png') + ';base64,' + btoa(bin);
        }"""
    )
    if data_url and data_url.startswith("data:"):
        path.write_bytes(base64.b64decode(data_url.split(",", 1)[1]))
    return path


def _login(page, phone: str, result: FlowResult, out_dir: Path,
           captcha_solver: Callable[[Path], str],
           sms_provider: Callable[[str, int], str]) -> bool:
    page.wait_for_selector(SEL_PHONE, timeout=30000)
    page.fill(SEL_PHONE, phone)
    result.log("填入手机号")

    try:
        page.click(SEL_AGREE, timeout=3000)
        result.log("勾选协议")
    except Exception:
        pass

    # 图形算术验证码识别是概率性的（干扰线与字符粘连），多试几次提升成功率
    for attempt in range(1, 11):
        # 等验证码图片真正加载（naturalWidth>0），否则截到空白图 OCR 出纯数字
        try:
            page.wait_for_function(
                """() => { const i = document.querySelector('#captchaImg2');
                    return i && i.complete && i.naturalWidth > 0; }""",
                timeout=10000,
            )
        except Exception:
            pass
        img = _dump_captcha(page, out_dir)
        answer = captcha_solver(img)
        if not answer:
            result.log(f"第 {attempt} 次：没拿到图形验证码答案")
            # 刷新验证码（否则一直读同一张图）
            try:
                page.click(SEL_CAPTCHA_IMG, timeout=3000)
                page.wait_for_timeout(1200)
            except Exception:
                pass
            continue
        page.fill(SEL_CAPTCHA_INPUT, answer)
        page.click(SEL_GET_PWD)
        page.wait_for_timeout(2500)

        text = page.inner_text("body")
        if "图形验证码有误" in text or "验证码有误" in text:
            result.log(f"第 {attempt} 次：图形验证码错误，重试")
            # 直接点验证码图片刷新（比整页 reload 快，且保留手机号输入）
            try:
                page.click(SEL_CAPTCHA_IMG, timeout=3000)
                page.wait_for_timeout(1200)
            except Exception:
                page.reload(wait_until="domcontentloaded")
                page.wait_for_selector(SEL_PHONE, timeout=30000)
                page.fill(SEL_PHONE, phone)
                try:
                    page.click(SEL_AGREE, timeout=3000)
                except Exception:
                    pass
            continue

        result.log("随机密码已发送（短信①）")
        break
    else:
        result.stage = "captcha"
        result.message = "图形验证码连续失败"
        return False

    pwd = sms_provider("登录随机密码（短信①）", 300)
    if not pwd:
        result.stage = "sms_login"
        result.message = "没收到登录随机密码"
        return False

    page.fill(SEL_SMS_PWD, pwd)
    page.click(SEL_LOGIN_SUBMIT)
    # 登录后可能经 checkLogin?artifact= 中转再回活动页，
    # 用轮询等待登录表单消失 + 产品卡片出现，比严格 wait_for_url 稳。
    logged_in = False
    for _ in range(40):
        try:
            if page.locator(SEL_PRIZE_ITEM).count() > 0:
                logged_in = True
                break
            # 登录页表单消失且 URL 回到活动页也算成功
            if (page.locator(SEL_PHONE).count() == 0
                    and "tyFreeProPage" in page.url):
                logged_in = True
                break
        except Exception:
            pass
        page.wait_for_timeout(1000)
    if not logged_in:
        result.stage = "login"
        result.message = f"登录后没有回跳活动页 url={page.url[:120]}，随机密码可能已失效"
        return False

    result.log("登录成功，已回跳活动页")
    result.fresh_login = True
    return True


def _claim(page, result: FlowResult, sms_provider: Callable[[str, int], str],
           out_dir: Path, probe: bool = False) -> bool:
    # 抓 sendDXSMS 的响应体，定位 400 的具体原因
    send_status: list[int] = []
    # 关键业务接口状态：showBLJG 200 = 办理结果已出（办理成功）
    api_status: dict[str, int] = {}

    def _on_resp(resp):
        if "portal-bff" in resp.url and "keys/v1.0/get" not in resp.url:
            path = resp.url.split("/portal-bff/")[-1].split("?")[0]
            result.log(f"[bff] {resp.status} {path[:90]}")
            if "showBLJG" in resp.url:
                api_status["bljg"] = resp.status
            if "checkDxCodeForMT" in resp.url:
                api_status["check"] = resp.status
        if any(k in resp.url for k in ("sendDXSMS", "checkDxCode", "keys/v1.0/get")):
            tok = resp.url.split("XEbtxIBt=")[-1].split("&")[0] if "XEbtxIBt=" in resp.url else ""
            try:
                body = resp.text()[:300]
            except Exception:
                body = "<unreadable>"
            result.log(f"[net] {resp.status} {resp.url.split('/')[-1].split('?')[0][:40]} toklen={len(tok)} body={body[:200]}")
            if "checkDxCode" in resp.url:
                try:
                    result.log(f"[net] checkDxCode post: {str(resp.request.post_data)[:200]}")
                except Exception:
                    pass
            if "sendDXSMS" in resp.url:
                send_status.append(resp.status)
                try:
                    result.log(f"[net] server_addr={resp.server_addr()}")
                except Exception:
                    pass
                try:
                    raw = resp.body()
                    result.log(f"[net] sendDXSMS raw body({len(raw)}): {raw[:200]!r}")
                except Exception as exc:
                    result.log(f"[net] sendDXSMS raw body err: {str(exc)[:80]}")
                try:
                    rh = {k.lower(): v[:100] for k, v in resp.headers.items()
                          if k.lower() not in ("set-cookie",)}
                    result.log(f"[net] sendDXSMS 响应头: {json.dumps(rh, ensure_ascii=False)[:500]}")
                except Exception:
                    pass
                # 抓完整请求头/cookie 对比 12-14 成功记录
                try:
                    hdrs = {k.lower(): v for k, v in resp.request.headers.items()}
                    keep = {k: v[:120] for k, v in hdrs.items() if k not in ("accept-encoding",)}
                    result.log(f"[net] sendDXSMS 请求头: {json.dumps(keep, ensure_ascii=False)[:900]}")
                except Exception:
                    pass
                try:
                    ck = [c["name"] for c in (page.context.cookies() or [])]
                    result.log(f"[net] cookies: {ck}")
                except Exception:
                    pass
    try:
        page.on("response", _on_resp)
    except Exception:
        pass
    try:
        page.wait_for_selector(SEL_PRIZE_ITEM, timeout=30000)
    except Exception:
        body = page.inner_text("body")[:300].replace("\n", " ")
        result.stage = "claim"
        result.message = f"产品卡片未出现 url={page.url[:120]} body={body}"
        result.log(result.message)
        return False
    page.wait_for_timeout(1500)

    # 第一个卡片是「体验官服务包」（3GB 流量），无遮罩才可点
    items = page.query_selector_all(SEL_PRIZE_ITEM)
    if not items:
        result.stage = "claim"
        result.message = "没找到产品卡片"
        return False

    first = items[0]
    name = (first.query_selector(".prize-item-name").inner_text() or "").strip()
    if first.query_selector(".prize-item-mask"):
        result.stage = "claim"
        result.message = f"「{name}」已带遮罩，可能本月已领或已售罄"
        return False

    result.log(f"点击产品：{name}")
    # 12-14 成功记录（记录器 step 14-17）：登录成功后是 navigate 到
    # 新标签页再 navigate 回 tyFreeProPage，而不是 reload。
    # 注意：不能直接 page.reload()——会破坏 sendDXSMS 的 WASM 加密 token，
    # 导致二次验证页点"获取验证码"返回 400。
    page.goto("about:blank", wait_until="domcontentloaded", timeout=30000)
    page.goto(ACTIVITY_URL, wait_until="domcontentloaded", timeout=90000)
    page.wait_for_timeout(3000)
    items = page.query_selector_all(SEL_PRIZE_ITEM)
    if not items:
        result.stage = "claim"
        result.message = "重新导航后产品卡片消失"
        return False
    first = items[0]
    first.click()
    # 12-14 实测：第一次点击常常只是激活页面（URL 加 ssotouch2017=0），
    # 需要再点一次才出弹窗。两条路径都接受：跳验证页 或 弹确认窗。
    def popup_state():
        """返回 'verify' / 'claimed' / 'ok' / None。"""
        if SMS_PAGE.rsplit('/', 1)[-1] in page.url:
            return "verify"
        # 成功弹窗：「恭喜您 / 开心收下」。按钮必须可见才算真弹窗
        # （DOM 里常驻隐藏容器，count()>0 会误判）。
        btn = page.locator(SEL_POPUP_OK).first
        try:
            if btn.count() and btn.is_visible():
                return "ok"
        except Exception:
            pass
        # 失败弹窗：标题「领取失败」+ 明确的「请下月再来」。
        # 注意：页面顶部常驻规则说明里就有「已领取任意一款产品，请间隔30天」，
        # 不能用 body 全文匹配「已领取任意」，否则会把可领状态误判成已领。
        try:
            b = page.inner_text("body", timeout=1500)
        except Exception:
            b = ""
        if "请下月再来" in b and "领取失败" in b:
            return "claimed"
        return None

    for attempt in range(3):
        for _ in range(12):
            if popup_state():
                break
            page.wait_for_timeout(1000)
        if popup_state():
            break
        if attempt < 2:
            result.log("首次点击无反应，用真实鼠标坐标再点一次产品卡片")
            # JS el.click() 不触发 Vue 的合成事件，必须用真实鼠标坐标点击
            el = page.locator(SEL_PRIZE_ITEM).first
            box = el.bounding_box(timeout=8000)
            if not box:
                result.log("找不到产品卡片坐标")
                break
            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            page.wait_for_timeout(1500)
    state = popup_state()
    if state == "claimed":
        result.stage = "already_claimed"
        result.message = "本月已领取过体验官权益，请下月再来"
        result.log(result.message)
        return False
    if state == "ok":
        # 12-14 实测节奏：弹窗出现后约 20 秒才点「开心收下」。
        # 放慢节奏以避开瑞数的行为检测（点击间隔过短可能被判自动化）。
        page.wait_for_timeout(20000)
        # dump 弹窗区域 HTML，便于定位「开心收下」真实选择器
        try:
            modal_html = page.evaluate("""() => {
                const e = document.querySelector('.twoPop') || document.querySelector('[class*=modal]');
                return e ? e.outerHTML.slice(0, 3000) : 'no modal';
            }""")
            result.log(f"弹窗HTML: {modal_html[:600]}")
        except Exception:
            pass
        # 弹窗按钮是空 div（文字是 CSS 背景图），text= 选择器匹配不到。
        # 12-14 成功用 Playwright 真实点击；JS el.click() 的 isTrusted=false
        # 会被瑞数标记。force=True 跳过可见性等待，仍是真实事件。
        sms_mark0 = SMS_PAGE.rsplit("/", 1)[-1]
        try:
            page.locator(SEL_POPUP_OK).first.click(timeout=8000, force=True)
            result.log("真实点击弹窗确认按钮 .ik.ik4（force）")
        except Exception as exc:
            result.log(f"force click 弹窗按钮失败：{str(exc)[:80]}")
        page.wait_for_timeout(1500)
        if sms_mark0 not in page.url:
            # Firefox(camoufox) 下 force click 可能不触发 Vue 事件（弹窗还在），
            # 用 JS click 补一刀
            try:
                page.evaluate("""() => {
                    const el = document.querySelector('.twoPop .success-modal-body .ik.ik4');
                    if (el) el.click();
                }""")
                result.log("JS click 弹窗确认按钮")
                page.wait_for_timeout(1500)
            except Exception:
                pass
        if sms_mark0 not in page.url:
            try:
                box = page.locator(SEL_POPUP_OK).first.bounding_box(timeout=5000)
                if box:
                    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                    result.log("鼠标坐标点击弹窗确认按钮")
            except Exception:
                pass
    elif state != "verify":
        body = page.inner_text("body")[:400].replace("\n", " ")
        result.stage = "popup"
        result.message = f"点击后既没跳验证页也没弹窗 url={page.url[:100]} body={body}"
        result.log(result.message)
        return False

    # 点「开心收下」后跳二次验证页。用轮询代替严格 wait_for_url，
    # 避免 URL 带查询参数或跳转慢时误超时。
    sms_mark = SMS_PAGE.rsplit('/', 1)[-1]
    for _ in range(60):
        if sms_mark in page.url:
            break
        page.wait_for_timeout(1000)
    if sms_mark not in page.url:
        body = page.inner_text("body")[:400].replace("\n", " ")
        result.stage = "to_sms_page"
        result.message = f"点开心收下后未跳二次验证页 url={page.url[:120]} body={body}"
        result.log(result.message)
        _shot(page, out_dir, "fail_to_sms_page", result)
        return False
    page.wait_for_selector(SEL_SEND_CODE, timeout=30000)
    result.log("进入二次验证页")
    # 12-14 成功记录：点确认到点发码间隔 8 秒。二次验证页的 crypto/WASM
    # 需要时间初始化才能生成完整 token（成功 token ~400 字符，过早只有 ~90
    # 字符会导致 sendDXSMS 400）。等 WASM 就绪再发码。
    page.wait_for_timeout(9000)

    for attempt in range(1, 3):
        # 12-14 成功记录（cmd: {"action":"click","selector":"#time"}）用的是
        # Playwright 真实点击（isTrusted=true）。JS el.click() 的 isTrusted=false
        # 会让瑞数生成残缺 token（83 字符 vs 成功 248 字符）→ sendDXSMS 400。
        # force=True 跳过可见性/稳定性等待（xvfb 下会超时），但仍是真实事件。
        try:
            loc = page.locator(SEL_SEND_CODE).first
            loc.scroll_into_view_if_needed(timeout=5000)
            page.wait_for_timeout(300)
            box = loc.bounding_box(timeout=5000)
            if box:
                # 带鼠标移动轨迹点击（真实用户有 mousemove，force click 没有）
                cx = box["x"] + box["width"] / 2
                cy = box["y"] + box["height"] / 2
                page.mouse.move(cx - 120, cy - 60)
                page.mouse.move(cx, cy, steps=15)
                page.wait_for_timeout(250)
                page.mouse.click(cx, cy)
                result.log("鼠标轨迹点击 #time 获取验证码")
            else:
                loc.click(timeout=8000, force=True)
                result.log("真实点击 #time 获取验证码（force）")
        except Exception as exc:
            result.log(f"鼠标轨迹点击失败：{str(exc)[:80]}，改用 force click")
            try:
                page.locator(SEL_SEND_CODE).first.click(timeout=8000, force=True)
            except Exception:
                continue
        page.wait_for_timeout(2000)
        # 点击后 dump 页面文本，确认按钮是否变成倒计时（如"60s后重发"）
        try:
            after = page.inner_text("body", timeout=2000)[-200:].replace("\n", " ")
            result.log(f"发码后页面: {after}")
        except Exception:
            pass
        # 抓所有 portal-bff 请求路径（去重），对比 12-14 成功链路
        # （含 InitTYProData / compositeCommit / keys/get 等）
        try:
            net = page.evaluate("""() => {
                const seen = new Set();
                const out = [];
                for (const e of (performance.getEntriesByType('resource')||[])) {
                    const m = e.name.match(/\\/portal-bff\\/api\\/([^?]+)/);
                    if (m && !seen.has(m[1])) { seen.add(m[1]); out.push(m[1]); }
                }
                return out;
            }""")
            result.log(f"bff全部路径: {json.dumps(net, ensure_ascii=False)[:900]}")
        except Exception:
            pass
        result.log(f"办理验证码已发送（短信②，第 {attempt} 次）")

        if probe:
            # 探测模式：只验证 sendDXSMS 是否 200/400，不收码、不填码、
            # 不点确认订购（绝不真正领取）。
            status = send_status[-1] if send_status else "无响应"
            result.stage = f"probe_send_status={status}"
            result.message = f"探测模式：sendDXSMS 状态={status}（未领取）"
            result.log(result.message)
            _shot(page, out_dir, "probe_sms_page", result)
            return status == 200

        code = sms_provider("办理验证码（短信②）", 60)
        if not code:
            continue

        page.fill(SEL_CODE_INPUT, code)
        try:
            result.log(f"填码 {code!r} -> 输入框 {page.input_value(SEL_CODE_INPUT)!r}")
        except Exception:
            pass
        page.click(SEL_CONFIRM)

        # 办理成功判据（按可靠性排序）：
        # 1) showBLJG 200：办理结果接口已返回（Firefox 下 proResultPage 白屏，
        #    body 读不到「办理成功」，但接口 200 说明办理已成功）
        # 2) proResultPage + body 含「办理成功」
        for _ in range(20):
            page.wait_for_timeout(1000)
            if api_status.get("bljg") == 200:
                result.log("办理成功（showBLJG 200）")
                return True
            if RESULT_PAGE_MARK in page.url:
                try:
                    if "办理成功" in page.inner_text("body"):
                        result.log("办理成功")
                        return True
                except Exception:
                    pass
            try:
                if "验证码有误" in page.inner_text("body", timeout=1000):
                    result.log("验证码有误，重试")
                    break
            except Exception:
                pass

        if RESULT_PAGE_MARK in page.url:
            body = page.inner_text("body")
            if "办理成功" in body:
                result.log("办理成功")
                return True
            result.stage = "claim"
            result.message = "结果页未显示办理成功"
            return False

        try:
            if "办理成功" in page.inner_text("body"):
                result.log("办理成功（未跳转结果页）")
                return True
        except Exception:
            pass

        result.log("没跳到结果页，可能验证码超时，重试")
        page.wait_for_timeout(1500)

    result.stage = "sms_claim"
    result.message = "二次验证未通过（验证码超时或错误）"
    return False


def run(page, phone: str, out_dir: Path,
        captcha_solver: Callable[[Path], str],
        sms_provider: Callable[[str, int], str],
        keep_open: bool = False, probe: bool = False) -> FlowResult:
    out_dir.mkdir(parents=True, exist_ok=True)
    result = FlowResult()

    print("[1/3] 打开活动页", flush=True)
    page.goto(ACTIVITY_URL, wait_until="domcontentloaded", timeout=90000)
    # 页面会 302 跳到登录页。等导航稳定：轮询登录表单或产品卡片出现。
    # 不用 body 长度判断（登录页 body 很短，且 camoufox 下可能短暂为空）。
    for _ in range(20):
        has_form = page.locator(SEL_PHONE).count()
        has_prize = page.locator(SEL_PRIZE_ITEM).count()
        if has_form or has_prize:
            break
        page.wait_for_timeout(1000)
    page.wait_for_timeout(1000)

    print("[2/3] 登录", flush=True)
    has_login_form = page.locator(SEL_PHONE).count() > 0
    has_prize = page.locator(SEL_PRIZE_ITEM).count() > 0
    if not has_login_form and not has_prize:
        # 活动页既没有登录表单也没有产品卡片：活动可能已结束/下线/改版
        snippet = ""
        try:
            snippet = page.inner_text("body")[:300].replace("\n", " ")
        except Exception:
            pass
        _shot(page, out_dir, "fail_no_form_no_prize", result)
        result.stage = "activity_ended"
        result.message = f"活动页无登录表单且无产品卡片 url={page.url[:120]} body={snippet}"
        result.log("活动页无登录表单且无产品卡片（活动可能已结束/改版）")
        return result
    on_activity = has_prize and not has_login_form
    if not on_activity:
        try:
            if not _login(page, phone, result, out_dir, captcha_solver, sms_provider):
                _shot(page, out_dir, "fail_login", result)
                return result
        except Exception as exc:  # noqa: BLE001
            _shot(page, out_dir, "fail_login_exc", result)
            result.stage = "login"
            result.message = f"登录流程异常: {str(exc)[:160]} url={page.url[:120]}"
            result.log("登录流程异常")
            return result
    else:
        result.log("已有登录态，跳过登录")

    print("[3/3] 领取", flush=True)
    result.ok = _claim(page, result, sms_provider, out_dir, probe=probe)
    _shot(page, out_dir, "ok" if result.ok else f"fail_{result.stage or 'claim'}", result)
    return result


def _shot(page, out_dir: Path, name: str, result: FlowResult) -> None:
    path = out_dir / f"bj_{name}.png"
    try:
        page.screenshot(path=str(path), full_page=False)
        result.screenshot = str(path)
    except Exception:
        pass


def save_state(context, path: Path) -> None:
    try:
        context.storage_state(path=str(path))
    except Exception:
        pass
