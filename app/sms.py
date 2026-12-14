"""从邮箱读取短信验证码（配合 SmsForwarder 把 10086 短信转发到邮箱）。

免费、无需自建服务器：Actions 里用 imaplib 轮询收件箱。
环境变量：
    CMCC_MAIL_HOST   IMAP 主机，默认 imap.qq.com
    CMCC_MAIL_PORT   默认 993
    CMCC_MAIL_USER    邮箱地址
    CMCC_MAIL_PASS    邮箱授权码（不是登录密码）
    CMCC_SMS_SENDER   发件人关键字，默认 10086
    CMCC_SMS_TAG      主题标签，可选，如 [CMCC]
"""

from __future__ import annotations

import email
import imaplib
import os
import re
import time
from email.header import decode_header
from typing import Optional


CODE_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")


def _decode(raw: bytes | str | None) -> str:
    if not raw:
        return ""
    if isinstance(raw, str):
        return raw
    parts = []
    for chunk, charset in decode_header(raw):
        if isinstance(chunk, bytes):
            try:
                parts.append(chunk.decode(charset or "utf-8", "ignore"))
            except LookupError:
                parts.append(chunk.decode("utf-8", "ignore"))
        else:
            parts.append(chunk)
    return "".join(parts)


class ImapSmsProvider:
    def __init__(self) -> None:
        self.host = os.environ.get("CMCC_MAIL_HOST", "imap.qq.com")
        self.port = int(os.environ.get("CMCC_MAIL_PORT") or "993")
        self.user = os.environ.get("CMCC_MAIL_USER", "")
        self.password = os.environ.get("CMCC_MAIL_PASS", "")
        self.sender = os.environ.get("CMCC_SMS_SENDER", "10086")
        self.tag = os.environ.get("CMCC_SMS_TAG", "")

    def configured(self) -> bool:
        return bool(self.user and self.password)

    def _connect(self) -> imaplib.IMAP4_SSL:
        conn = imaplib.IMAP4_SSL(self.host, self.port, timeout=30)
        conn.login(self.user, self.password)
        conn.select("INBOX")
        return conn

    @staticmethod
    def _max_uid(conn: imaplib.IMAP4_SSL) -> int:
        typ, data = conn.uid("SEARCH", None, "ALL")
        if typ != "OK" or not data or not data[0]:
            return 0
        uids = [int(u) for u in data[0].split() if u.isdigit()]
        return max(uids) if uids else 0

    def _extract(self, msg: email.message.Message) -> str:
        subject = _decode(msg.get("Subject"))
        if self.tag and self.tag not in subject:
            return ""
        sender = _decode(msg.get("From"))
        if self.sender and self.sender not in sender:
            return ""
        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    payload = part.get_payload(decode=True) or b""
                    charset = part.get_content_charset() or "utf-8"
                    body += payload.decode(charset, "ignore")
        else:
            payload = msg.get_payload(decode=True) or b""
            body = payload.decode(msg.get_content_charset() or "utf-8", "ignore")

        # 优先取带验证码语义的那一行
        for line in body.splitlines():
            if any(k in line for k in ("验证码", "随机码", "密码", "code", "Code")):
                m = CODE_RE.search(line)
                if m:
                    return m.group(1)
        m = CODE_RE.search(body)
        return m.group(1) if m else ""

    def wait_for_code(self, label: str, timeout: int = 300) -> Optional[str]:
        """等待一条新邮件里的 6 位码。只接受调用开始之后到达的邮件。"""
        if not self.configured():
            raise RuntimeError("邮箱未配置：需要 CMCC_MAIL_USER / CMCC_MAIL_PASS")

        conn = self._connect()
        try:
            baseline = self._max_uid(conn)
            print(f"[sms] 等待「{label}」，已跳过 UID<={baseline} 的旧邮件", flush=True)
            deadline = time.time() + timeout
            while time.time() < deadline:
                typ, data = conn.uid("SEARCH", None, f"UID {baseline + 1}:*")
                if typ == "OK" and data and data[0]:
                    for uid in data[0].split():
                        typ2, msgdata = conn.uid("FETCH", uid, "(RFC822)")
                        if typ2 != "OK" or not msgdata or not msgdata[0]:
                            continue
                        raw = msgdata[0][1]
                        msg = email.message_from_bytes(raw)
                        code = self._extract(msg)
                        if code:
                            print(f"[sms] 收到 {label}: {code}", flush=True)
                            return code
                time.sleep(4)
                try:
                    conn.noop()
                except Exception:
                    conn = self._connect()
            return None
        finally:
            try:
                conn.logout()
            except Exception:
                pass
