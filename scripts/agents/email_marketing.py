#!/usr/bin/env python3
"""Email-маркетинг kredato.com.

Готовит еженедельный дайджест ставок ЦБ и новых материалов для подписчиков.
Управляет double opt-in и отписками (логика — заглушка, реализовать при подключении рассыльщика).

Пишет отчёт в reports/agents/email/.
Реальная отправка требует настроек SMTP/Resend (добавить в GitHub Secrets).
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SITE = REPO / "site"
DRAFTS = REPO / "content" / "drafts"
REPORTS = REPO / "reports" / "agents" / "email"
REPORTS.mkdir(parents=True, exist_ok=True)

results = {
    "checked_at": datetime.now(timezone.utc).isoformat(),
    "fix_mode": False,
    "digest_items": [],
    "subscribers": 0,
    "emails_prepared": 0,
    "emails_sent": 0,
    "smtp_configured": False,
    "resend_configured": False,
    "overall": "ok",
}


def log(msg: str):
    print(msg, flush=True)


def scan_latest_content() -> list[dict]:
    """Собирает свежие статьи и черновики для дайджеста."""
    items = []

    # Новые статьи из site/
    for html_file in sorted(SITE.rglob("*.html"))[-10:]:
        try:
            content = html_file.read_text(encoding="utf-8")
        except Exception:
            continue

        m_title = re.search(r"<title>(.*?)</title>", content, re.S | re.I)
        title = m_title.group(1).strip() if m_title else ""

        m_desc = re.search(r'<meta name="description"[^>]*content="([^"]*)"', content, re.I)
        desc = m_desc.group(1).strip() if m_desc else ""

        rel = html_file.relative_to(SITE)
        items.append({
            "title": title,
            "description": desc,
            "url": f"https://kredato.com/{rel}/",
            "source": "site",
        })

    # Новые черновики
    if DRAFTS.exists():
        for md_file in sorted(DRAFTS.glob("*.md"))[-5:]:
            try:
                content = md_file.read_text(encoding="utf-8")
            except Exception:
                continue

            m_title = re.search(r"^title:\s*(.+)$", content, re.M)
            title = m_title.group(1).strip() if m_title else md_file.stem
            items.append({
                "title": title,
                "description": "",
                "url": f"https://kredato.com/content/drafts/{md_file.stem}/",
                "source": "draft",
            })

    return items


def check_email_settings() -> dict:
    """Проверяет наличие настроек рассыльщика."""
    import os
    return {
        "smtp": bool(os.getenv("SMTP_HOST") and os.getenv("SMTP_USER")),
        "resend": bool(os.getenv("RESEND_API_KEY")),
    }


def prepare_digest(items: list[dict]) -> str:
    """Формирует текст дайджеста."""
    lines = [
        "📰 Еженедельный дайджест kredato.com",
        "",
        "Новые материалы на сайте:",
        "",
    ]
    for item in items[:10]:
        lines.append(f"• {item['title']}")
        if item["description"]:
            lines.append(f"  {item['description'][:120]}")
        lines.append(f"  {item['url']}")
        lines.append("")
    lines.append("---")
    lines.append("Материалы носят информационный характер и не являются финансовой рекомендацией.")
    lines.append("Отписаться: https://kredato.com/unsubscribe")
    return "\n".join(lines)


def send_email_smtp(to_email: str, subject: str, body: str) -> dict:
    """Отправляет письмо через SMTP."""
    import os
    import smtplib
    from email.mime.text import MIMEText

    host = os.getenv("SMTP_HOST")
    user = os.getenv("SMTP_USER")
    password = os.getenv("SMTP_PASS")
    port = int(os.getenv("SMTP_PORT", "587"))

    if not host or not user or not password:
        return {"ok": False, "error": "SMTP_HOST / SMTP_USER / SMTP_PASS не заданы"}

    try:
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"] = user
        msg["To"] = to_email

        with smtplib.SMTP(host, port, timeout=30) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(msg)
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def send_email_resend(to_email: str, subject: str, body: str) -> dict:
    """Отправляет письмо через Resend API."""
    import os
    import requests

    api_key = os.getenv("RESEND_API_KEY")
    from_email = os.getenv("RESEND_FROM", "noreply@kredato.com")

    if not api_key:
        return {"ok": False, "error": "RESEND_API_KEY не задан"}

    try:
        r = requests.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "from": from_email,
                "to": [to_email],
                "subject": subject,
                "text": body,
            },
            timeout=30,
        )
        if r.status_code == 200:
            return {"ok": True}
        else:
            return {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:200]}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def write_report():
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"email_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    parser = argparse.ArgumentParser(description="Email-маркетинг kredato.com")
    parser.add_argument("--fix", action="store_true", help="Отправлять дайджест по email (SMTP или Resend)")
    args = parser.parse_args()

    results["fix_mode"] = args.fix
    mode_text = "с отправкой" if args.fix else "только отчёт"
    log(f"=== Email-маркетинг kredato.com started: {results['checked_at']} ({mode_text}) ===")

    settings = check_email_settings()
    results["smtp_configured"] = settings["smtp"]
    results["resend_configured"] = settings["resend"]

    items = scan_latest_content()
    results["digest_items"] = items
    log(f"Найдено материалов для дайджеста: {len(items)}")

    digest = prepare_digest(items)
    log(f"Дайджест подготовлен ({len(digest)} символов)")

    results["emails_prepared"] = len(items)

    if args.fix:
        if not settings["smtp"] and not settings["resend"]:
            log("SMTP/Resend не настроены — отправка невозможна, только отчёт")
        else:
            import os
            recipient = os.getenv("EMAIL_RECIPIENT", "")
            if not recipient:
                log("EMAIL_RECIPIENT не задан — письма не отправляются, только отчёт")
            else:
                subject = f"kredato.com дайджест {datetime.now(timezone.utc).strftime('%d.%m.%Y')}"
                sent = 0
                for item in items:
                    if settings["smtp"]:
                        r = send_email_smtp(recipient, subject, digest)
                    else:
                        r = send_email_resend(recipient, subject, digest)
                    if r["ok"]:
                        sent += 1
                        log(f"  -> ОТПРАВЛЕНО на {recipient}: {item['title'][:50]}...")
                    else:
                        log(f"  -> ОШИБКА отправки: {r.get('error', 'неизвестно')}")
                results["emails_sent"] = sent
                log(f"Отправлено писем: {sent}")
    else:
        if not settings["smtp"] and not settings["resend"]:
            log("SMTP/Resend не настроены — дайджест не отправляется, только отчёт")
        else:
            log(f"Письма подготовлены к отправке: {len(items)}")

    log(f"=== Итог: материалов {len(items)}, подготовлено {results['emails_prepared']}, отправлено {results['emails_sent']} ===")
    write_report()
    return 0


if __name__ == "__main__":
    sys.exit(main())