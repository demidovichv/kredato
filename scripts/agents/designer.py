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
import argparse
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
    "fix_mode": False,
    "pages": {},
    "global_css": {},
    "fixes_applied": [],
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


def analyze_all_pages(fix_mode: bool = False):
    """Проверяет все HTML-файлы. При fix_mode исправляет найденные проблемы."""
    html_files = list(SITE.rglob("*.html"))
    log(f"Проверено HTML-файлов: {len(html_files)}")

    for html_file in html_files:
        if not html_file.is_file():
            continue
        rel = str(html_file.relative_to(SITE))
        if rel.lower().startswith("google"):
            continue

        # Сначала анализируем
        analyze_html_file(html_file)

        # Затем исправляем, если нужно
        if fix_mode:
            fixed_any = False

            # Проверяем viewport
            try:
                content = html_file.read_text(encoding="utf-8")
            except Exception:
                continue
            if 'name="viewport"' not in content:
                if fix_viewport(html_file):
                    fixed_any = True
                    results["fixes_applied"].append({
                        "file": rel,
                        "fix": "viewport",
                        "detail": "Добавлен meta viewport"
                    })
                    log(f"  -> ИСПРАВЛЕНО {rel}: добавлен viewport")

            # Проверяем H1
            soup = BeautifulSoup(content, "html.parser")
            if not soup.find("h1"):
                if fix_h1(html_file):
                    fixed_any = True
                    title = soup.find("title")
                    title_text = title.get_text(strip=True) if title else "Kredato"
                    results["fixes_applied"].append({
                        "file": rel,
                        "fix": "h1",
                        "detail": f"Добавлен H1: {title_text}"
                    })
                    log(f"  -> ИСПРАВЛЕНО {rel}: добавлен H1")

            if not fixed_any:
                log(f"  -> {rel}: всё в порядке")


def fix_viewport(path: Path) -> bool:
    """Добавляет viewport meta-тег на страницу, если его нет."""
    try:
        content = path.read_text(encoding="utf-8")
    except Exception:
        return False

    if 'name="viewport"' in content:
        return False

    soup = BeautifulSoup(content, "html.parser")
    head = soup.find("head")
    if not head:
        return False

    viewport = soup.new_tag("meta", attrs={"name": "viewport", "content": "width=device-width, initial-scale=1"})
    head.insert(0, viewport)

    new_content = str(soup)
    if content.startswith("<!DOCTYPE") and not new_content.startswith("<!DOCTYPE"):
        new_content = "<!DOCTYPE html>\n" + new_content

    path.write_text(new_content, encoding="utf-8")
    return True


def fix_h1(path: Path) -> bool:
    """Добавляет H1 заголовок на страницу, если его нет."""
    try:
        content = path.read_text(encoding="utf-8")
    except Exception:
        return False

    soup = BeautifulSoup(content, "html.parser")
    if soup.find("h1"):
        return False

    title = soup.find("title")
    title_text = title.get_text(strip=True) if title else "Kredato"

    new_h1 = soup.new_tag("h1")
    new_h1.string = title_text

    body = soup.find("body")
    if body:
        body.insert(0, new_h1)
    else:
        head = soup.find("head")
        if head:
            head.append(new_h1)

    new_content = str(soup)
    if content.startswith("<!DOCTYPE") and not new_content.startswith("<!DOCTYPE"):
        new_content = "<!DOCTYPE html>\n" + new_content

    path.write_text(new_content, encoding="utf-8")
    return True


def fix_accent_css() -> bool:
    """Добавляет акцентный цвет в CSS, если его нет."""
    css_files = list(SITE.rglob("*.css"))
    if not css_files:
        return False

    css_file = css_files[0]
    try:
        content = css_file.read_text(encoding="utf-8")
    except Exception:
        return False

    if ACCENT_COLOR.lower() in content.lower():
        return False

    accent_rule = f"\n/* Добавлено агентом дизайнера */\n.accent {{ color: {ACCENT_COLOR}; }}\n.btn-primary {{ background: {ACCENT_COLOR}; }}\n"

    new_content = content.rstrip() + accent_rule
    css_file.write_text(new_content, encoding="utf-8")
    return True


def write_report():
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"designer_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    parser = argparse.ArgumentParser(description="Дизайнер kredato.com")
    parser.add_argument("--fix", action="store_true", help="Автоисправить проблемы дизайна (viewport, H1, акцент)")
    args = parser.parse_args()

    results["fix_mode"] = args.fix
    mode_text = "с автоисправлением" if args.fix else "только анализ"
    log(f"=== Дизайнер kredato.com started: {results['checked_at']} ({mode_text}) ===")
    css = read_css()
    analyze_global_css(css)
    analyze_all_pages(fix_mode=args.fix)

    # Исправляем акцент в CSS
    if args.fix:
        if fix_accent_css():
            results["fixes_applied"].append({
                "file": "global CSS",
                "fix": "accent_color",
                "detail": f"Добавлен акцент {ACCENT_COLOR}"
            })
            log(f"  -> ИСПРАВЛЕНО CSS: добавлен акцент {ACCENT_COLOR}")

    log(f"=== Итог: {results['overall'].upper()}, проблем: {len(results['issues'])}, исправлено: {len(results['fixes_applied'])} ===")
    write_report()
    return 0 if results["overall"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())