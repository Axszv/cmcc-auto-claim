/**
 * 短信验证码中转：SmsForwarder -> Worker(KV) -> GitHub Actions
 * 免费额度内，国内走自定义域名 sms.axs.dpdns.org。
 */

const json = (obj, status = 200) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });

function extractCode(text = "") {
  // 优先取带“验证码/随机码/密码/code”语义的那一行
  for (const line of String(text).split(/\r?\n/)) {
    if (/验证码|随机码|密码|code/i.test(line)) {
      const m = line.match(/(?<!\d)\d{6}(?!\d)/);
      if (m) return m[0];
    }
  }
  const m = String(text).match(/(?<!\d)\d{6}(?!\d)/);
  return m ? m[0] : "";
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname === "/health") {
      return json({ ok: true, service: "cmcc-sms-relay" });
    }

    // SmsForwarder 上报：支持 JSON 与 form-urlencoded
    if (url.pathname === "/ingest" && request.method === "POST") {
      const raw = await request.text();
      let body = {};
      try {
        body = JSON.parse(raw);
      } catch {
        body = Object.fromEntries(new URLSearchParams(raw));
      }
      const token = body.token || request.headers.get("x-relay-token") || "";
      if (token !== env.RELAY_TOKEN) return json({ error: "unauthorized" }, 401);

      const text = body.text || body.message || body.content || "";
      const code = body.code || extractCode(text);
      // SmsForwarder 的「测试」短信不含验证码；返回 200 但不覆盖 KV
      if (!code) {
        return json({ ok: true, ignored: true, reason: "no verification code in text" });
      }

      const record = {
        code,
        text: String(text).slice(0, 500),
        from: body.from || body.sender || "",
        ts: Date.now(),
      };
      await env.SMS.put("latest", JSON.stringify(record));
      return json({ ok: true, code: code.slice(0, 2) + "****", ts: record.ts });
    }

    // Actions 轮询：只取最新一条
    if (url.pathname === "/latest" && request.method === "GET") {
      if (url.searchParams.get("token") !== env.RELAY_TOKEN) {
        return json({ error: "unauthorized" }, 401);
      }
      const raw = await env.SMS.get("latest");
      if (!raw) return json({ code: "", ts: 0 }, 404);
      return json(JSON.parse(raw));
    }

    return json({ error: "not found" }, 404);
  },
};
