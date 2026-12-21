#!/usr/bin/env python3
"""Партнёрский агент (монетизация) kredato.com.

Проверяет:
- Актуальность referral-ссылок /go/* на сайте
- Доступность партнёрских офферов (leads.su и др.)
- Наличие PDF-лид-магнитов для страниц подписки

Результат пишет в reports/agents/affiliate/ — отчёт по офферам и ссылкам.
НЕ вносит изменений в код сайта — только мониторит.
"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError as e:
    print(f"Missing dep: {e}. Run: pip install requests beautifulsoup4")
    sys.exit(2)

REPO = Path(__file__).resolve().parents[2]
SITE = REPO / "site"
REPORTS = REPO / "reports" / "agents" / "affiliate"
REPORTS.mkdir(parents=True, exist_ok=True)

HEADERS = {"User-Agent": "Mozilla/5.0 (Kredato Affiliate Agent; +https://kredato.com)"}
TIMEOUT = 30

results = {
    "checked_at": datetime.now(timezone.utc).isoformat(),
    "go_links": [],
    "broken_go_links": [],
    "pdf_magnets": [],
    "missing_pdf_magnets": [],
    "offers": {},
    "overall": "ok",
}


def log(msg: str):
    print(msg, flush=True)


def fetch(url: str):
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        return r
    except Exception as e:
        return None


def scan_go_links() -> list[dict]:
    """Ищет все ссылки /go/* на сайте и проверяет их доступность."""
    links = []
    for html_file in SITE.rglob("*.html"):
        try:
            content = html_file.read_text(encoding="utf-8")
        except Exception:
            continue

        found = re.findall(r'href="([^"]*/go/[^"]*)"', content)
        for link in found:
            links.append({
                "page": str(html_file.relative_to(SITE)),
                "link": link,
            })

    # Убираем дубли
    seen = set()
    unique = []
    for l in links:
        key = l["link"]
        if key not in seen:
            seen.add(key)
            unique.append(l)
    return unique


def check_go_link(link: str, page_url: str = None) -> dict:
    """Проверяет одну /go/* ссылку."""
    full = urljoin(f"https://kredato.com/{page_url}/" if page_url else "https://kredato.com/", link)
    r = fetch(full)
    if r is None:
        return {"status": "error", "detail": "Connection failed"}
    if r.status_code >= 400:
        return {"status": "broken", "detail": f"HTTP {r.status_code}"}
    # Проверяем, что редирект ведёт на внешний сайт (не на себя)
    final_url = r.url
    is_external = "kredato.com" not in final_url
    return {
        "status": "ok" if is_external else "self_redirect",
        "detail": f"HTTP {r.status_code} → {final_url[:80]}",
        "final_url": final_url,
    }


def scan_pdf_magnets() -> dict:
    """Проверяет наличие PDF-файлов лид-магнитов."""
    pdf_dir = SITE / "assets" / "pdf"
    if not pdf_dir.exists():
        return {"exists": False, "files": []}

    files = [f.name for f in pdf_dir.glob("*.pdf")]
    return {"exists": True, "files": files}


def check_subscribe_pages_have_magnets() -> list[str]:
    """Проверяет, что страницы подписки ссылаются на существующие PDF."""
    missing = []
    pdf_files = scan_pdf_magnets()["files"]

    for html_file in SITE.rglob("*.html"):
        try:
            content = html_file.read_text(encoding="utf-8")
        except Exception:
            continue

        if "subscribe" not in str(html_file).lower():
            continue

        # Ищем ссылки на PDF на странице подписки
        pdf_links = re.findall(r'href="([^"]*\.pdf)"', content)
        for pdf_link in pdf_links:
            pdf_name = pdf_link.split("/")[-1]
            if pdf_name not in pdf_files:
                missing.append({
                    "page": str(html_file.relative_to(SITE)),
                    "pdf": pdf_name,
                })

    return missing


def check_offers():
    """Проверяет доступность партнёрской платформы leads.su."""
    offers = {}

    # leads.su
    r = fetch("https://leads.su/")
    if r is None:
        offers["leads_su"] = {"status": "error", "detail": "Connection failed"}
    elif r.status_code == 200:
        offers["leads_su"] = {"status": "ok", "detail": "Доступен"}
    else:
        offers["leads_su"] = {"status": "warning", "detail": f"HTTP {r.status_code}"}

    results["offers"] = offers


def write_report():
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"affiliate_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    log(f"=== Партнёрский агент kredato.com started: {results['checked_at']} ===")

    go_links = scan_go_links()
    results["go_links"] = go_links
    log(f"Найдено /go/* ссылок: {len(go_links)}")

    for gl in go_links:
        check = check_go_link(gl["link"], gl.get("page"))
        if check["status"] != "ok":
            results["broken_go_links"].append({
                "page": gl["page"],
                "link": gl["link"],
                "status": check["status"],
                "detail": check["detail"],
            })
            log(f"[{check['status']}] {gl['link']} — {check['detail']}")

    pdf_info = scan_pdf_magnets()
    results["pdf_magnets"] = pdf_info
    log(f"PDF-лид-магнитов: {len(pdf_info['files'])}")

    missing = check_subscribe_pages_have_magnets()
    results["missing_pdf_magnets"] = missing
    if missing:
        log(f"Отсутствующие PDF на страницах подписки: {len(missing)}")

    check_offers()
    log(f"Партнёрские платформы: {list(results['offers'].keys())}")

    log(f"=== Итог: сломанных ссылок {len(results['broken_go_links'])}, отсутствующих PDF {len(missing)} ===")
    write_report()
    return 0 if results["overall"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())