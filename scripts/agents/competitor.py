#!/usr/bin/env python3
"""Монитор конкурентов kredato.com.

Проверяет страницы конкурентов (Сравни, Банки.ру, Банкирос, Profinansy):
- заголовки, описания, ставки/офферы
- изменения по сравнению с прошлым отчётом

Результат пишет в reports/agents/competitor/ — идеи для копирайтера.
НЕ вносит изменений в код сайта — только мониторит.
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError as e:
    print(f"Missing dep: {e}. Run: pip install requests beautifulsoup4")
    sys.exit(2)

REPO = Path(__file__).resolve().parents[2]
REPORTS = REPO / "reports" / "agents" / "competitor"
REPORTS.mkdir(parents=True, exist_ok=True)
DRAFTS = REPO / "content" / "drafts"
DRAFTS.mkdir(parents=True, exist_ok=True)

HEADERS = {"User-Agent": "Mozilla/5.0 (Kredato Competitor Monitor; +https://kredato.com)"}
TIMEOUT = 30

results = {
    "checked_at": datetime.now(timezone.utc).isoformat(),
    "fix_mode": False,
    "competitors": {},
    "changes": [],
    "ideas_for_copywriter": [],
    "fixes_applied": [],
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


def extract_page_info(url: str) -> dict:
    """Извлекает заголовок, описание, основной контент со страницы конкурента."""
    r = fetch(url)
    if r is None:
        return {"error": "Connection failed"}
    if r.status_code != 200:
        return {"error": f"HTTP {r.status_code}"}

    soup = BeautifulSoup(r.text, "html.parser")

    title = soup.find("title")
    title_text = title.get_text(strip=True) if title else ""

    meta_desc = soup.find("meta", attrs={"name": "description"})
    desc = meta_desc.get("content", "") if meta_desc else ""

    h1 = soup.find("h1")
    h1_text = h1.get_text(strip=True) if h1 else ""

    # Ищем упоминания ставок/процентов на странице
    rates = re.findall(r"\d+(?:[.,]\d+)?\s*%", r.text)
    rates = list(dict.fromkeys(rates))[:10]

    return {
        "url": url,
        "title": title_text,
        "description": desc[:300] if desc else "",
        "h1": h1_text,
        "rates_found": rates,
        "status_code": r.status_code,
    }


def check_competitors():
    """Проверяет список конкурентов."""
    competitors = [
        ("Сравни", "https://www.sravni.ru/"),
        ("Банки.ру", "https://www.banki.ru/"),
        ("Банкирос", "https://www.bankiros.ru/"),
        ("Profinansy", "https://profinansy.ru/"),
    ]

    for name, url in competitors:
        info = extract_page_info(url)
        results["competitors"][name] = info

        if "error" in info:
            log(f"[{name}] ОШИБКА: {info['error']}")
            results["overall"] = "fail"
            continue

        log(f"[{name}] title: {info['title'][:60]}...")
        log(f"[{name}] h1: {info['h1'][:60] if info['h1'] else 'нет'}")
        if info["rates_found"]:
            log(f"[{name}] ставки: {', '.join(info['rates_found'])}")


def compare_with_previous():
    """Сравнивает с предыдущим отчётом, если он есть."""
    import glob

    files = sorted(REPORTS.glob("competitor_*.json"))
    if len(files) < 2:
        return

    previous = json.loads(files[-2].read_text(encoding="utf-8"))
    current = results["competitors"]

    for name in current:
        if name not in previous.get("competitors", {}):
            continue
        prev = previous["competitors"][name]
        curr = current[name]

        if prev.get("title") != curr.get("title"):
            results["changes"].append({
                "competitor": name,
                "field": "title",
                "old": prev.get("title", "")[:80],
                "new": curr.get("title", "")[:80],
            })
        if prev.get("rates_found") != curr.get("rates_found"):
            results["changes"].append({
                "competitor": name,
                "field": "rates",
                "old": prev.get("rates_found", []),
                "new": curr.get("rates_found", []),
            })


def generate_ideas():
    """Генерирует идеи для копирайтера на основе изменений."""
    for change in results["changes"]:
        name = change["competitor"]
        field = change["field"]

        if field == "rates":
            results["ideas_for_copywriter"].append({
                "topic": f"Обновление ставок у конкурента {name}",
                "category": "fin",
                "description": f"{name} изменил ставки/офферы. Стоит обновить сравнительную статью на kredato.com.",
                "suggested_title": f"Ставки {name} 2026: актуальные условия и сравнение",
            })
        elif field == "title":
            results["ideas_for_copywriter"].append({
                "topic": f"Изменение позиционирования {name}",
                "category": "fin",
                "description": f"{name} обновил заголовок главной страницы. Может указывать на neue офферы или направления.",
                "suggested_title": f"Что предлагает {name} в 2026: обзор офферов",
            })

    # Добавляем общие идеи даже если изменений нет
    results["ideas_for_copywriter"].extend([
        {
            "topic": "Сравнение ставок по вкладам у топ-5 банков",
            "category": "fin",
            "description": "Регулярное обновление сравнительной таблицы ставок.",
            "suggested_title": "Вклады 2026: сравнение ставок топ-5 банков",
        },
        {
            "topic": "Обзор кредитных карт с грейс-периодом",
            "category": "fin",
            "description": "Сравнение условий кредитных карт разных банков.",
            "suggested_title": "Кредитные карты с льготным периодом 2026",
        },
    ])


def write_idea_drafts() -> list[str]:
    """Записывает идеи конкурентов как черновики в content/drafts/ для копирайтера."""
    fixes = []
    default_outline = "1. Введение\n2. Основные условия\n3. Сравнение конкурентов\n4. Рекомендации"

    for idea in results.get("ideas_for_copywriter", []):
        slug = re.sub(r"[^\w\s-]", "", idea.get("suggested_title", idea.get("topic", ""))).strip().lower()
        slug = re.sub(r"[-\s]+", "-", slug)
        fname = DRAFTS / f"idea-{slug}.md"

        outline = idea.get("outline", default_outline)

        frontmatter = f"""---
title: {idea.get('suggested_title', idea.get('topic', ''))}
category: {idea.get('category', 'fin')}
keywords: {idea.get('keywords', '')}
affiliate_link: {idea.get('affiliate_link', '')}
created_at: {datetime.now(timezone.utc).isoformat()}
status: idea
source: competitor_monitor
---

# {idea.get('suggested_title', idea.get('topic', ''))}

{idea.get('description', '')}

## Источник идеи

Монитор конкурентов зафиксировал изменения на сайтах конкурентов. Стоит подготовить сравнительный материал для kredato.com.

## Предложенный план

{outline}
"""

        fname.write_text(frontmatter, encoding="utf-8")
        fixes.append(f"idea-{slug}.md: записана идея для копирайтера")

    return fixes


def write_report():
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"competitor_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    parser = argparse.ArgumentParser(description="Монитор конкурентов kredato.com")
    parser.add_argument("--fix", action="store_true", help="Записывать идеи как черновики в content/drafts/ для копирайтера")
    args = parser.parse_args()

    results["fix_mode"] = args.fix
    mode_text = "с записью идей в черновики" if args.fix else "только анализ"
    log(f"=== Монитор конкурентов kredato.com started: {results['checked_at']} ({mode_text}) ===")
    check_competitors()
    compare_with_previous()
    generate_ideas()

    # Автосохранение идей как черновиков
    if args.fix:
        idea_fixes = write_idea_drafts()
        for f in idea_fixes:
            log(f"  -> ИСПРАВЛЕНО {f}")
            results["fixes_applied"].append({"fix": "idea_draft", "detail": f})

    log(f"=== Изменений: {len(results['changes'])}, идей для копирайтера: {len(results['ideas_for_copywriter'])}, сохранено черновиков: {len(results['fixes_applied'])} ===")
    write_report()
    return 0 if results["overall"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())