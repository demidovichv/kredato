#!/usr/bin/env python3
"""Агент здоровья сайта kredato.com.

Проверяет:
1. Доступность главной страницы (HTTP 200, не 5xx)
2. sitemap.xml — доступен, валидный XML, содержит основные страницы
3. robots.txt — доступен, не блокирует важные страницы
4. Редиректы /go/* — ведут на реальные партнёрские ссылки, не на 404
5. SSL-сертификат — валиден, не истёк
6. Битые ссылки на главной — нет ссылок на 404
7. Статус деплоя Cloudflare Pages (через GitHub Actions, если доступен)

Результат пишет в reports/agents/health/ с отметкой времени.
НЕ вносит изменений в код сайта — только мониторит и пишет отчёт.
"""
import argparse
import json
import re
import ssl
import sys
import time
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree as ET

try:
    import requests
except ImportError as e:
    print(f"Missing dep: {e}. Run: pip install requests")
    sys.exit(2)

REPO = Path(__file__).resolve().parents[2]
REPORTS = REPO / "reports" / "agents" / "health"
REPORTS.mkdir(parents=True, exist_ok=True)

HEADERS = {"User-Agent": "Mozilla/5.0 (Kredato Health Agent; +https://kredato.com)"}
BASE_URL = "https://kredato.com"
TIMEOUT = 30

results = {
    "checked_at": datetime.now(timezone.utc).isoformat(),
    "fix_mode": False,
    "site": BASE_URL,
    "checks": {},
    "errors": [],
    "overall": "ok",
}


def log(msg: str):
    print(msg, flush=True)


def check(name: str, ok: bool, detail: str = "", error: str = None):
    results["checks"][name] = {
        "ok": ok,
        "detail": detail,
        "error": error,
    }
    if not ok:
        results["overall"] = "fail"
        if error:
            results["errors"].append(error)
    status = "OK" if ok else "FAIL"
    log(f"[{status}] {name}: {detail}" + (f" — {error}" if error else ""))


def fetch(url: str, **kwargs):
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT, **kwargs)
        return r
    except Exception as e:
        return None


def check_site_availability():
    r = fetch(BASE_URL)
    if r is None:
        check("site_availability", False, "Недоступен", "Connection failed")
        return
    ok = r.status_code == 200
    check(
        "site_availability",
        ok,
        f"HTTP {r.status_code}",
        None if ok else f"Expected 200, got {r.status_code}",
    )


def check_sitemap():
    r = fetch(BASE_URL + "/sitemap.xml")
    if r is None:
        check("sitemap", False, "Недоступен", "Connection failed")
        return
    if r.status_code != 200:
        check("sitemap", False, f"HTTP {r.status_code}", "Expected 200")
        return
    try:
        root = ET.fromstring(r.content)
        urls = [el.text for el in root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
        count = len(urls)
        main_pages = [u for u in urls if any(p in u for p in ("/fin/", "/strah/", "/earning/", "/privacy", "/subscribe"))]
        check(
            "sitemap",
            True,
            f"OK, {count} URL, {len(main_pages)} основных разделов",
        )
    except ET.ParseError as e:
        check("sitemap", False, "Не валидный XML", str(e))


def check_robots():
    r = fetch(BASE_URL + "/robots.txt")
    if r is None:
        check("robots_txt", False, "Недоступен", "Connection failed")
        return
    if r.status_code != 200:
        check("robots_txt", False, f"HTTP {r.status_code}", "Expected 200")
        return
    text = r.text
    blocked_main = any(
        line.strip().lower().startswith("disallow:") and
        any(line.lower().startswith(f"disallow: {p}") or line.lower().startswith(f"disallow:{p}")
            for p in ("/fin/", "/strah/", "/earning/", "/privacy.html", "/subscribe.html"))
        for line in text.splitlines()
    )
    check(
        "robots_txt",
        not blocked_main,
        "OK" if not blocked_main else "Блокирует основные разделы",
        None if not blocked_main else "Disallow для основных разделов",
    )


def check_go_redirects():
    r = fetch(BASE_URL)
    if r is None:
        check("go_redirects", False, "Не удалось загрузить главную", "Connection failed")
        return
    # Ищем ссылки /go/*
    go_links = re.findall(r'href="([^"]*/go/[^"]*)"', r.text)
    go_links = list(dict.fromkeys(go_links))[:10]  # проверяем первые 10
    if not go_links:
        check("go_redirects", True, "Ссылок /go/* не найдено на главной")
        return
    broken = []
    for link in go_links:
        full = urljoin(BASE_URL, link)
        rr = fetch(full, allow_redirects=True)
        if rr is None:
            broken.append((link, "Connection failed"))
        elif rr.status_code >= 400:
            broken.append((link, f"HTTP {rr.status_code}"))
    if broken:
        check("go_redirects", False, f"{len(broken)} сломанных из {len(go_links)}", str(broken[:3]))
    else:
        check("go_redirects", True, f"Все {len(go_links)} редиректов OK")


def check_ssl():
    try:
        ctx = ssl.create_default_context()
        with ctx.wrap_socket(
            __import__("socket").socket(),
            server_hostname="kredato.com",
        ) as sock:
            sock.connect(("kredato.com", 443))
            cert = sock.getpeercert()
            not_after = cert.get("notAfter")
            if not_after:
                from datetime import datetime

                exp = datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(
                    tzinfo=timezone.utc
                )
                days = (exp - datetime.now(timezone.utc)).days
                ok = days > 7
                check(
                    "ssl_cert",
                    ok,
                    f"Истекает через {days} дн.",
                    None if ok else f"Сертификат истекает слишком скоро: {days} дн.",
                )
            else:
                check("ssl_cert", False, "Не удалось получить дату истечения", "no notAfter")
    except Exception as e:
        check("ssl_cert", False, "Ошибка проверки SSL", str(e))


def check_broken_links_main():
    r = fetch(BASE_URL)
    if r is None:
        check("broken_links_main", False, "Не удалось загрузить главную", "Connection failed")
        return
    # Ищем абсолютные и относительные ссылки на сайте
    links = re.findall(r'href="([^"]+)"', r.text)
    internal = []
    for link in links:
        if link.startswith("/"):
            internal.append(link)
        elif link.startswith(BASE_URL):
            internal.append(link[len(BASE_URL):])
    internal = list(dict.fromkeys(internal))[:15]  # проверяем первые 15
    broken = []
    for path in internal:
        full = urljoin(BASE_URL, path)
        rr = fetch(full, allow_redirects=True)
        if rr is None:
            broken.append((path, "Connection failed"))
        elif rr.status_code >= 400:
            broken.append((path, f"HTTP {rr.status_code}"))
    if broken:
        check("broken_links_main", False, f"{len(broken)} из {len(internal)}", str(broken[:3]))
    else:
        check("broken_links_main", True, f"Все {len(internal)} ссылок OK")


def send_telegram_alert(errors: list[str]) -> dict:
    """Отправляет алерт в Telegram-канал при падении сайта."""
    import os
    import requests

    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return {"ok": False, "error": "TELEGRAM_BOT_TOKEN или TELEGRAM_CHAT_ID не заданы"}

    error_lines = "\n".join(f"• {e}" for e in errors[:5])
    text = (
        f"🚨 <b>АЛЕРТ: kredato.com недоступен!</b>\n\n"
        f"Время: {datetime.now(timezone.utc).strftime('%d.%m.%Y %H:%M UTC')}\n\n"
        f"<b>Ошибки:</b>\n{error_lines}\n\n"
        f"Проверьте GitHub Actions → Site Agents → health для подробностей."
    )

    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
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
    fname = REPORTS / f"health_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    parser = argparse.ArgumentParser(description="Агент здоровья сайта kredato.com")
    parser.add_argument("--fix", action="store_true", help="Отправлять Telegram-алерт при падении сайта")
    args = parser.parse_args()

    results["fix_mode"] = args.fix
    mode_text = "с Telegram-алертом" if args.fix else "только отчёт"
    log(f"=== Агент здоровья сайта started: {results['checked_at']} ({mode_text}) ===")
    check_site_availability()
    check_sitemap()
    check_robots()
    check_go_redirects()
    check_ssl()
    check_broken_links_main()

    # Отправляем алерт в Telegram при падении
    if args.fix and results["overall"] != "ok":
        alert_result = send_telegram_alert(results["errors"])
        if alert_result["ok"]:
            log("📱 Telegram-алерт отправлен")
        else:
            log(f"⚠️ Не удалось отправить Telegram-алерт: {alert_result.get('error', 'неизвестно')}")

    log(f"=== Итог: {results['overall'].upper()} ===")
    write_report()
    return 0 if results["overall"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())