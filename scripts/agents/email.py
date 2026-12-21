#!/usr/bin/env python3
"""Email-маркетинг kredato.com.

Готовит еженедельный дайджест ставок ЦБ и новых материалов для подписчиков.
Управляет double opt-in и отписками (логика — заглушка, реализовать при подключении рассыльщика).

Пишет отчёт в reports/agents/email/.
Реальная отправка требует настроек SMTP/Resend (добавить в GitHub Secrets).
"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SITE = REPO / "site"
DRAFTS = REPO / "content" / "drafts"
REPORTS = REPO / "reports" / "agents" / "email"
REPORTS.mkdir(parents=True, exist_ok=True)

results = {
    "checked_at": datetime.now(timezone.utc).isoformat(),
    "digest_items": [],
    "subscribers": 0,
    "emails_prepared": 0,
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


def write_report():
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"email_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    log(f"=== Email-маркетинг kredato.com started: {results['checked_at']} ===")

    settings = check_email_settings()
    results["smtp_configured"] = settings["smtp"]
    results["resend_configured"] = settings["resend"]

    items = scan_latest_content()
    results["digest_items"] = items
    log(f"Найдено материалов для дайджеста: {len(items)}")

    digest = prepare_digest(items)
    log(f"Дайджест подготовлен ({len(digest)} символов)")

    if not settings["smtp"] and not settings["resend"]:
        log("SMTP/Resend не настроены — дайджест не отправляется, только отчёт")
    else:
        results["emails_prepared"] = len(items)
        log(f"Письма подготовлены к отправке: {len(items)}")

    log(f"=== Итог: материалов {len(items)}, готово к отправке {results['emails_prepared']} ===")
    write_report()
    return 0


if __name__ == "__main__":
    sys.exit(main())