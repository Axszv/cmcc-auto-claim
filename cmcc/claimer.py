"""领取引擎：滚动加载 → 扫描按钮 → 逐个点击 → 关闭弹窗 → 记录结果。

刻意不依赖脆弱的 CSS 选择器，而是按「按钮可见文字」定位。
活动页改版后一般只需在 config/activities.json 里补几个词，不用改代码。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import Page, TimeoutError as PWTimeout

# 扫描页面里「文字完全匹配」且可见、未被点过的叶子节点，打上临时标记后返回下标
SCAN_JS = r"""
(args) => {
  const texts = args.texts || [];
  const scope = args.scope || [];
  const limit = args.limit || 20;
  const out = [];

  // 只在「包含 scope 文字的卡片」内部找按钮，避免把话费券、会员券一起兑了。
  // 逐层向上找，容器文字一旦过长说明已经爬到页面级，停止。
  const inScope = (el) => {
    if (!scope.length) return true;
    let node = el;
    for (let i = 0; i < 6 && node; i++) {
      const t = node.innerText || '';
      if (t.length > 400) break;
      for (const s of scope) { if (t.indexOf(s) !== -1) return true; }
      node = node.parentElement;
    }
    return false;
  };

  // 每次扫描前清空旧下标，避免上一次扫描（如弹窗）残留的标记串到本轮
  document.querySelectorAll('[data-cmcc-idx]').forEach((e) => e.removeAttribute('data-cmcc-idx'));
  const nodes = document.body ? document.body.querySelectorAll('*') : [];
  for (const el of nodes) {
    const tag = el.tagName;
    if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'NOSCRIPT' || tag === 'HTML') continue;
    if (el.hasAttribute('data-cmcc-done')) continue;
    const raw = el.innerText || '';
    if (!raw) continue;
    const t = raw.replace(/\s+/g, '');
    if (!t || t.length > 8) continue;
    if (texts.indexOf(t) === -1) continue;

    // 只取最内层节点，避免父容器重复命中
    let childSame = false;
    for (const c of el.children) {
      const ct = (c.innerText || '').replace(/\s+/g, '');
      if (ct === t) { childSame = true; break; }
    }
    if (childSame) continue;

    const r = el.getBoundingClientRect();
    if (r.width < 8 || r.height < 8) continue;
    const st = window.getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none') continue;
    if (parseFloat(st.opacity || '1') === 0) continue;
    if (!inScope(el)) continue;

    const idx = String(out.length);
    el.setAttribute('data-cmcc-idx', idx);
    out.push({ idx: idx, text: t, top: Math.round(r.top) });
    if (out.length >= limit) break;
  }
  return out;
}
"""

MARK_DONE_JS = r"""
(idx) => {
  const el = document.querySelector('[data-cmcc-idx="' + idx + '"]');
  if (!el) return false;
  el.setAttribute('data-cmcc-done', '1');
  el.removeAttribute('data-cmcc-idx');
  return true;
}
"""

MASKED_PHONE = re.compile(r"1\d{2}\*{4}\d{4}")


@dataclass
class ActivityResult:
    id: str
    name: str
    account: str = ""
    status: str = "unknown"
    clicks: list[str] = field(default_factory=list)
    note: str = ""
    screenshot: str = ""
    text_dump: str = ""

    @property
    def ok(self) -> bool:
        return self.status in ("claimed", "already_claimed", "redeemed", "dry_run")


def _body_text(page: Page) -> str:
    try:
        return page.inner_text("body", timeout=5000)
    except Exception:
        return ""


def scroll_through(page: Page, steps: int = 14, pause: float = 0.35) -> None:
    """缓慢滚到底再回顶，触发懒加载的权益卡片。"""
    for _ in range(steps):
        page.evaluate("window.scrollBy(0, Math.round(window.innerHeight * 0.75))")
        page.wait_for_timeout(int(pause * 1000))
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(500)


def scan(page: Page, texts: list[str], limit: int = 20, scope: list[str] | None = None) -> list[dict]:
    try:
        return page.evaluate(
            SCAN_JS, {"texts": texts, "limit": limit, "scope": scope or []}
        ) or []
    except Exception:
        return []


def click_index(page: Page, idx: str) -> bool:
    loc = page.locator(f'[data-cmcc-idx="{idx}"]').first
    try:
        loc.scroll_into_view_if_needed(timeout=3000)
    except Exception:
        pass
    for force in (False, True):
        try:
            loc.click(timeout=4000, force=force)
            return True
        except Exception:
            continue
    return False


def dismiss(page: Page, texts: list[str], rounds: int = 2) -> int:
    """关掉活动规则 / 领取成功 / 引导弹窗，返回关掉的个数。"""
    closed = 0
    for _ in range(rounds):
        targets = scan(page, texts, 4)
        if not targets:
            break
        for t in targets:
            if click_index(page, t["idx"]):
                closed += 1
                page.wait_for_timeout(600)
            page.evaluate(MARK_DONE_JS, t["idx"])
    return closed


def looks_like_login_wall(page: Page, cfg: dict) -> bool:
    body = _body_text(page)
    if MASKED_PHONE.search(body):
        return False
    for token in cfg.get("login_ok_texts") or []:
        if token and token in body:
            return False
    markers = cfg.get("login_texts") or ["请先登录", "立即登录"]
    return any(m in body for m in markers)


def _save_artifacts(page: Page, out_dir: Path, aid: str, result: ActivityResult) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{result.account}_{aid}" if result.account else aid
    shot = out_dir / f"{stem}.png"
    try:
        page.screenshot(path=str(shot), full_page=True)
        result.screenshot = str(shot)
    except Exception:
        pass
    dump = out_dir / f"{stem}.txt"
    try:
        dump.write_text(_body_text(page), encoding="utf-8")
        result.text_dump = str(dump)
    except Exception:
        pass


def run_activity(
    page: Page, cfg: dict, dry_run: bool, out_dir: Path, account: str = ""
) -> ActivityResult:
    aid = cfg["id"]
    result = ActivityResult(id=aid, name=cfg.get("name", aid), account=account)
    scope = cfg.get("scope_texts") or []
    page.on("dialog", lambda d: d.accept())

    try:
        page.goto(cfg["url"], wait_until="domcontentloaded", timeout=60000)
    except PWTimeout:
        result.status = "load_timeout"
        result.note = "页面加载超时"
        return result

    page.wait_for_timeout(int(float(cfg.get("wait_after_load", 6)) * 1000))
    dismiss(page, cfg.get("popup_texts") or ["我知道了", "关闭", "取消"], rounds=1)

    if looks_like_login_wall(page, cfg):
        result.status = "auth_required"
        result.note = "登录态失效或未登录，需要重新抓取凭证"
        _save_artifacts(page, out_dir, aid, result)
        return result

    scroll_through(page)

    if dry_run:
        targets = scan(page, cfg["claim_texts"], int(cfg.get("max_targets", 20)), scope)
        result.status = "dry_run"
        result.note = f"发现 {len(targets)} 个目标按钮：" + "、".join(t["text"] for t in targets[:8])
        _save_artifacts(page, out_dir, aid, result)
        return result

    for _ in range(int(cfg.get("max_rounds", 6))):
        targets = scan(page, cfg["claim_texts"], int(cfg.get("max_targets", 20)), scope)
        if not targets:
            break
        for t in targets:
            clicked = click_index(page, t["idx"])
            page.evaluate(MARK_DONE_JS, t["idx"])
            if not clicked:
                continue
            result.clicks.append(t["text"])
            page.wait_for_timeout(int(float(cfg.get("click_wait", 1.5)) * 1000))
            dismiss(page, cfg.get("confirm_texts") or ["确定", "确认", "开心收下", "知道了"], rounds=2)
            page.wait_for_timeout(400)
        scroll_through(page, steps=4, pause=0.25)

    body = _body_text(page)
    if result.clicks:
        result.status = "redeemed" if cfg.get("phase") == "redeem" else "claimed"
        result.note = f"点击 {len(result.clicks)} 次"
    elif any(w in body for w in (cfg.get("already_texts") or ["已领取", "已完成", "已抢光"])):
        result.status = "already_claimed"
        result.note = "本月已处理过"
    elif looks_like_login_wall(page, cfg):
        result.status = "auth_required"
        result.note = "登录态失效"
    else:
        result.status = "no_target"
        result.note = "未找到目标按钮，可能需要更新 claim_texts / scope_texts"

    _save_artifacts(page, out_dir, aid, result)
    return result


def to_json(results: list[ActivityResult]) -> str:
    return json.dumps([r.__dict__ for r in results], ensure_ascii=False, indent=2)
