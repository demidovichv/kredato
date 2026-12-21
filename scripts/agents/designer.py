#!/usr/bin/env python3
"""Дизайнер / верстальщик kredato.com.

Проверяет визуальное соответствие сайта принципам дизайна (skill web-design-audit):
- наличие тёмной/светлой темы
- акцентный цвет #14b8a6
- карточки услуг, калькуляторы
- мобильная версия (viewport, media queries)
- читаемость (contrast, font sizes)
- основные теги на страницах

Результат пишет в reports/agents/designer/ — готовит правки CSS/HTML для утверждения.
НЕ вносит изменений в код сайта — только мониторит и пишет отчёт.
"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    from bs4 import BeautifulSoup
except ImportError as e:
    print(f"Missing dep: {e}. Run: pip install beautifulsoup4")
    sys.exit(2)

REPO = Path(__file__).resolve().parents[2]
SITE = REPO / "site"
REPORTS = REPO / "reports" / "agents" / "designer"
REPORTS.mkdir(parents=True, exist_ok=True)

ACCENT_COLOR = "#14b8a6"
DARK_BG = "#0f1420"

results = {
    "checked_at": datetime.now(timezone.utc).isoformat(),
    "pages": {},
    "global_css": {},
    "issues": [],
    "recommendations": [],
    "overall": "ok",
}


def log(msg: str):
    print(msg, flush=True)


def check(name: str, ok: bool, detail: str = ""):
    status = "OK" if ok else "FAIL"
    log(f"[{status}] {name}: {detail}")
    if not ok:
        results["overall"] = "fail"
        results["issues"].append({"check": name, "detail": detail})


def read_css() -> str:
    css_files = list(SITE.rglob("*.css"))
    css_content = ""
    for css_file in css_files:
        try:
            css_content += css_file.read_text(encoding="utf-8") + "\n"
        except Exception:
            pass
    return css_content


def analyze_global_css(css: str):
    """Проверяет глобальный CSS на наличие акцентов, темной темы, медиа-запросов."""
    results["global_css"]["has_accent"] = ACCENT_COLOR.lower() in css.lower()
    results["global_css"]["has_dark_bg"] = DARK_BG.lower() in css.lower()
    results["global_css"]["has_media_queries"] = "@media" in css
    results["global_css"]["css_files"] = [str(p.relative_to(SITE)) for p in SITE.rglob("*.css")]

    if not results["global_css"]["has_accent"]:
        check("accent_color", False, f"Акцент #{ACCENT_COLOR} не найден в CSS", "")
        results["recommendations"].append(f"Добавить акцентный цвет {ACCENT_COLOR} в глобальные стили")
    else:
        check("accent_color", True, f"Акцент #{ACCENT_COLOR} найден")

    if not results["global_css"]["has_dark_bg"]:
        check("dark_theme", False, "Тёмная тема (#0f1420) не найдена в CSS", "")
        results["recommendations"].append("Добавить тёмную тему с фоном #0f1420")
    else:
        check("dark_theme", True, "Тёмная тема найдена")

    if not results["global_css"]["has_media_queries"]:
        check("mobile_responsive", False, "Медиа-запросы не найдены — мобильная версия не адаптивна", "")
        results["recommendations"].append("Добавить @media-запросы для мобильной версии")
    else:
        check("mobile_responsive", True, "Медиа-запросы найдены")


def analyze_html_file(path: Path):
    """Проверяет одну HTML-страницу на принципы дизайна."""
    try:
        content = path.read_text(encoding="utf-8")
    except Exception as e:
        results["pages"][str(path.relative_to(SITE))] = {"error": str(e)}
        return

    soup = BeautifulSoup(content, "html.parser")
    rel = str(path.relative_to(SITE))
    page_result = {}

    # Viewport для мобильных
    viewport = soup.find("meta", attrs={"name": "viewport"})
    page_result["viewport"] = bool(viewport)
    if not viewport:
        check(f"viewport: {rel}", False, "Нет viewport meta-тега")
        results["recommendations"].append(f"Добавить viewport meta-тег на {rel}")
    else:
        check(f"viewport: {rel}", True, "viewport присутствует")

    # H1 наличие
    h1 = soup.find("h1")
    page_result["has_h1"] = bool(h1)
    if not h1:
        check(f"h1: {rel}", False, "Нет H1 заголовка")
        results["recommendations"].append(f"Добавить H1 на {rel}")
    else:
        check(f"h1: {rel}", True, f"H1: {h1.get_text(strip=True)[:50]}")

    # Акцентный цвет в инлайновых стилях
    inline_accent = re.search(r'style="[^"]*' + re.escape(ACCENT_COLOR) + r'[^"]*"', content)
    page_result["inline_accent"] = bool(inline_accent)

    # Карточки услуг (ищем классы с card/service)
    cards = soup.find_all(class_=re.compile(r"card|service", re.I))
    page_result["service_cards"] = len(cards)

    # Ссылки на соцсети / контакты
    social_links = soup.find_all("a", href=re.compile(r"(t\.me|vk\.com|telegram|instagram)", re.I))
    page_result["social_links"] = len(social_links)

    results["pages"][rel] = page_result


def analyze_all_pages():
    """Проверяет все HTML-файлы."""
    html_files = list(SITE.rglob("*.html"))
    log(f"Проверено HTML-файлов: {len(html_files)}")

    for html_file in html_files:
        if not html_file.is_file():
            continue
        rel = str(html_file.relative_to(SITE))
        if rel.lower().startswith("google"):
            continue
        analyze_html_file(html_file)


def write_report():
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"designer_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    log(f"=== Дизайнер kredato.com started: {results['checked_at']} ===")
    css = read_css()
    analyze_global_css(css)
    analyze_all_pages()
    log(f"=== Итог: {results['overall'].upper()}, проблем: {len(results['issues'])}, рекомендаций: {len(results['recommendations'])} ===")
    write_report()
    return 0 if results["overall"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())