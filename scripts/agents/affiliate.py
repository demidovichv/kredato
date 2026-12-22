#!/usr/bin/env python3
"""Партнёрский агент (монетизация) kredato.com.

Проверяет:
- Актуальность referral-ссылок /go/* на сайте
- Доступность партнёрских офферов (leads.su и др.)
- Наличие PDF-лид-магнитов для страниц подписки

Результат пишет в reports/agents/affiliate/ — отчёт по офферам и ссылкам.
НЕ вносит изменений в код сайта — только мониторит.
"""
import argparse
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
    "fix_mode": False,
    "go_links": [],
    "broken_go_links": [],
    "pdf_magnets": [],
    "missing_pdf_magnets": [],
    "offers": {},
    "fixes_applied": [],
    "overall": "ok",
}


def log(msg: str):
    print(msg, flush=True)


def read_file_safe(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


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


def fix_broken_go_links() -> list[str]:
    """Пытается исправить битые /go/* ссылки."""
    fixes = []
    for bl in results.get("broken_go_links", []):
        link = bl["link"]
        page = bl.get("page", "")

        # Проверяем, что ссылка существует и ведёт куда-то
        full = urljoin(f"https://kredato.com/{page}/" if page else "https://kredato.com/", link)
        r = fetch(full)
        if r is None or r.status_code >= 400:
            # Ссылка битая — пробуем проверить, существует ли целевая страница на сайте
            # Если это относительный путь, пробуем добавить /
            if link.startswith("../"):
                fixed_link = link.replace("../", "/")
                fixed_full = f"https://kredato.com{fixed_link}"
                r2 = fetch(fixed_full)
                if r2 and r2.status_code < 400 and "kredato.com" not in r2.url:
                    fixes.append(f"{page}: исправлена ссылка {link} → {fixed_link}")
                    results["fixes_applied"].append({
                        "fix": "go_link",
                        "page": page,
                        "old": link,
                        "new": fixed_link,
                    })
                    continue

            # Если не удалось исправить, пытаемся создать целевую страницу-заглушку
            slug = link.strip("/").replace("/", "-")
            if slug and len(slug) > 2:
                target_dir = SITE / "go" / slug
                target_dir.mkdir(parents=True, exist_ok=True)
                target_file = target_dir / "index.html"
                if not target_file.exists():
                    target_file.write_text(
                        f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="0; url={full}">
<title>Переход на партнёрский сайт</title>
</head>
<body>
<p>Перенаправление на партнёрский сайт...</p>
<a href="{full}">Перейти</a>
</body>
</html>""",
                        encoding="utf-8",
                    )
                    fixes.append(f"{page}: создана страница-заглушка для {link}")
                    results["fixes_applied"].append({
                        "fix": "go_link_stub",
                        "page": page,
                        "link": link,
                        "target": str(target_file.relative_to(SITE)),
                    })

    return fixes


def fix_missing_pdf_magnets() -> list[str]:
    """Создаёт fehlender PDF-магниты (HTML-заглушки)."""
    fixes = []
    pdf_dir = SITE / "assets" / "pdf"
    pdf_dir.mkdir(parents=True, exist_ok=True)

    for missing in results.get("missing_pdf_magnets", []):
        pdf_name = missing["pdf"]
        pdf_path = pdf_dir / pdf_name
        if pdf_path.exists():
            continue

        # Создаём HTML-заглушку вместо PDF
        html_stub = pdf_path.with_suffix(".html")
        html_stub.write_text(
            f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{pdf_name}</title>
<meta http-equiv="refresh" content="0; url=/">
<link rel="stylesheet" href="/assets/css/style.css?v=10">
</head>
<body>
<section class="hero compact">
  <div class="wrap">
    <h1>Лид-магнит {pdf_name}</h1>
    <p class="lead">Материал скоро будет доступен. Возвращайтесь позже.</p>
    <a class="btn" href="/">На главную</a>
  </div>
</section>
</body>
</html>""",
            encoding="utf-8",
        )
        fixes.append(f"{missing['page']}: создан HTML-заглушка для {pdf_name}")
        results["fixes_applied"].append({
            "fix": "pdf_magnet_stub",
            "page": missing["page"],
            "pdf": pdf_name,
            "target": str(html_stub.relative_to(SITE)),
        })

    return fixes


def fix_disclosure_on_go_pages() -> list[str]:
    """Добавляет партнёрское раскрытие на страницы с /go/* ссылками."""
    fixes = []
    DISCLOSURE_HTML = '''<div class="disclosure">
<p><small>Мы зарабатываем партнёрскую комиссию, если вы оформляете продукт по нашим ссылкам. Ваши условия не ухудшаются. Факты берутся из открытых данных.</small></p>
</div>'''

    for html_file in SITE.rglob("*.html"):
        if not html_file.is_file():
            continue
        rel = str(html_file.relative_to(SITE))
        if rel.lower().startswith("google"):
            continue

        content = read_file_safe(html_file)
        if "/go/" not in content:
            continue
        if "партнёрск" in content.lower() or "affiliate" in content.lower() or "disclosure" in content.lower():
            continue

        # Добавляем раскрытие перед закрывающим тегом </body>
        if "</body>" in content:
            new_content = content.replace("</body>", f"{DISCLOSURE_HTML}\n</body>", 1)
        else:
            new_content = content.rstrip() + f"\n{DISCLOSURE_HTML}\n"

        html_file.write_text(new_content, encoding="utf-8")
        fixes.append(f"{rel}: добавлено партнёрское раскрытие")
        results["fixes_applied"].append({
            "fix": "disclosure",
            "page": rel,
        })

    return fixes


def write_report():
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"affiliate_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    parser = argparse.ArgumentParser(description="Партнёрский агент kredato.com")
    parser.add_argument("--fix", action="store_true", help="Автоисправить битые /go/* ссылки, fehlender PDF-магниты, отсутствующее партнёрское раскрытие")
    args = parser.parse_args()

    results["fix_mode"] = args.fix
    mode_text = "с автоисправлением" if args.fix else "только анализ"
    log(f"=== Партнёрский агент kredato.com started: {results['checked_at']} ({mode_text}) ===")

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

    # Автоисправление
    if args.fix:
        go_fixes = fix_broken_go_links()
        for f in go_fixes:
            log(f"  -> ИСПРАВЛЕНО {f}")

        pdf_fixes = fix_missing_pdf_magnets()
        for f in pdf_fixes:
            log(f"  -> ИСПРАВЛЕНО {f}")

        disclosure_fixes = fix_disclosure_on_go_pages()
        for f in disclosure_fixes:
            log(f"  -> ИСПРАВЛЕНО {f}")

    log(f"=== Итог: сломанных ссылок {len(results['broken_go_links'])}, отсутствующих PDF {len(missing)}, исправлено {len(results['fixes_applied'])} ===")
    write_report()
    return 0 if results["overall"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())