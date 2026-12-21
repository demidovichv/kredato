#!/usr/bin/env python3
"""SEO-аналитик kredato.com.

Проверяет локальное SEO состояние страниц:
- title, description, canonical, h1
- JSON-LD валидность
- og/twitter теги
- Индексация site:kredato.com (через Bing, т.к. Google/Яндекс блокируют капчу)
- Конкуренты (Сравни, Банки.ру, ГидБанков) — заголовки и описания

Результат пишет в reports/agents/seo/ с отметкой времени.
НЕ вносит изменений в код сайта — только мониторит и пишет отчёт.
"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError as e:
    print(f"Missing dep: {e}. Run: pip install requests beautifulsoup4")
    sys.exit(2)

REPO = Path(__file__).resolve().parents[2]
SITE = REPO / "site"
REPORTS = REPO / "reports" / "agents" / "seo"
REPORTS.mkdir(parents=True, exist_ok=True)

HEADERS = {"User-Agent": "Mozilla/5.0 (Kredato SEO Agent; +https://kredato.com)"}
TIMEOUT = 30

results = {
    "checked_at": datetime.now(timezone.utc).isoformat(),
    "site": "https://kredato.com",
    "checks": {},
    "pages": {},
    "competitors": {},
    "indexing": {},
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


def fetch(url: str):
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        return r
    except Exception as e:
        return None


def analyze_html_file(path: Path) -> dict:
    """Analyze a single HTML file for SEO fields."""
    try:
        content = path.read_text(encoding="utf-8")
    except Exception as e:
        return {"error": str(e)}

    soup = BeautifulSoup(content, "html.parser")

    title = soup.find("title")
    title_text = title.get_text(strip=True) if title else ""

    meta_desc = soup.find("meta", attrs={"name": "description"})
    meta_desc_content = meta_desc.get("content", "") if meta_desc else ""

    canonical = soup.find("link", attrs={"rel": "canonical"})
    canonical_href = canonical.get("href", "") if canonical else ""

    h1 = soup.find("h1")
    h1_text = h1.get_text(strip=True) if h1 else ""

    # JSON-LD
    json_ld_scripts = soup.find_all("script", attrs={"type": "application/ld+json"})
    json_ld_valid = 0
    json_ld_errors = []
    for script in json_ld_scripts:
        try:
            json.loads(script.string or "{}")
            json_ld_valid += 1
        except Exception as e:
            json_ld_errors.append(str(e))

    # og tags
    og_title = soup.find("meta", attrs={"property": "og:title"})
    og_desc = soup.find("meta", attrs={"property": "og:description"})
    og_image = soup.find("meta", attrs={"property": "og:image"})

    # twitter
    twitter_card = soup.find("meta", attrs={"name": "twitter:card"})

    return {
        "path": str(path.relative_to(SITE)),
        "title": title_text,
        "title_len": len(title_text),
        "meta_description": meta_desc_content,
        "meta_desc_len": len(meta_desc_content),
        "canonical": canonical_href,
        "h1": h1_text,
        "h1_len": len(h1_text),
        "json_ld_valid": json_ld_valid,
        "json_ld_errors": json_ld_errors,
        "og_title": og_title.get("content", "") if og_title else "",
        "og_desc": og_desc.get("content", "") if og_desc else "",
        "og_image": og_image.get("content", "") if og_image else "",
        "twitter_card": twitter_card.get("content", "") if twitter_card else "",
    }


def analyze_local_pages():
    """Analyze all HTML files in site/."""
    html_files = list(SITE.rglob("*.html"))
    log(f"Найдено HTML-файлов: {len(html_files)}")

    for html_file in html_files:
        if not html_file.is_file():
            continue
        rel = str(html_file.relative_to(SITE))
        # Пропускаем служебный файл подтверждения Google Search Console
        if "google" in rel.lower() and "verification" in rel.lower():
            continue
        rel_str = rel
        result = analyze_html_file(html_file)
        results["pages"][rel_str] = result

        if "error" in result:
            check(f"SEO: {rel_str}", False, "Ошибка чтения", result["error"])
            results["overall"] = "fail"
            continue

        issues = []
        if not result["title"]:
            issues.append("пустой title")
        if not result["meta_description"]:
            issues.append("пустой meta description")
        if not result["canonical"]:
            issues.append("нет canonical")
        if not result["h1"]:
            issues.append("пустой h1")
        if result["json_ld_errors"]:
            issues.append(f"ошибки JSON-LD: {len(result['json_ld_errors'])}")
        if not result["og_title"]:
            issues.append("нет og:title")

        ok = len(issues) == 0
        check(f"SEO: {rel_str}", ok, "; ".join(issues) if issues else "все основные поля заполнены", "; ".join(issues) if issues else None)
        if not ok:
            results["overall"] = "fail"


def check_indexing():
    """Check site:kredato.com indexing via Bing (Google/Яндекс блокируют капчу)."""
    queries = [
        "site:kredato.com",
        "kredato.com ставки",
        "kredato.com ипотека",
    ]

    for query in queries:
        url = f"https://www.bing.com/search?q={query}"
        r = fetch(url)
        if r is None:
            results["indexing"][query] = {"error": "Connection failed"}
            check(f"Индексация: {query}", False, "Не удалось выполнить запрос", "Connection failed")
            continue

        if r.status_code != 200:
            results["indexing"][query] = {"error": f"HTTP {r.status_code}"}
            check(f"Индексация: {query}", False, f"HTTP {r.status_code}")
            continue

        found = "kredato.com" in r.text
        results["indexing"][query] = {"found": found, "status_code": r.status_code}
        check(f"Индексация: {query}", found, "kredato.com найдена в выдаче" if found else "kredato.com НЕ найдена в топе Bing")


def check_competitors():
    """Check competitor pages for title/meta comparison."""
    competitors = [
        ("Сравни", "https://www.sravni.ru/"),
        ("Банки.ру", "https://www.banki.ru/"),
        ("ГидБанков", "https://www.gidbankov.ru/"),
    ]

    for name, url in competitors:
        r = fetch(url)
        if r is None:
            results["competitors"][name] = {"error": "Connection failed"}
            check(f"Конкурент: {name}", False, "Недоступен", "Connection failed")
            continue

        if r.status_code != 200:
            results["competitors"][name] = {"error": f"HTTP {r.status_code}"}
            check(f"Конкурент: {name}", False, f"HTTP {r.status_code}")
            continue

        soup = BeautifulSoup(r.text, "html.parser")
        title = soup.find("title")
        title_text = title.get_text(strip=True) if title else ""
        meta_desc = soup.find("meta", attrs={"name": "description"})
        desc = meta_desc.get("content", "") if meta_desc else ""

        results["competitors"][name] = {
            "url": url,
            "title": title_text,
            "description": desc[:200] if desc else "",
        }
        check(f"Конкурент: {name}", True, f"title: {title_text[:60]}..., desc: {desc[:60]}...")


def write_report():
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"seo_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    log(f"=== SEO-аналитик kredato.com started: {results['checked_at']} ===")
    analyze_local_pages()
    check_indexing()
    check_competitors()
    log(f"=== Итог: {results['overall'].upper()} ===")
    write_report()
    return 0 if results["overall"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())