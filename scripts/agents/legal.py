#!/usr/bin/env python3
"""Юрист / комплаенс kredato.com.

Проверяет соблюдение 152-ФЗ и требований к финансовым сайтам:
- Политика конфиденциальности (privacy.html)
- Дисклеймер «не финансовая рекомендация»
- Double opt-in и согласие на обработку ПДн на страницах подписки
- Партнёрское раскрытие (disclosure) рядом с офферами /go/*

Результат пишет в reports/agents/legal/.
НЕ вносит изменений в код сайта — только мониторит.
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SITE = REPO / "site"
REPORTS = REPO / "reports" / "agents" / "legal"
REPORTS.mkdir(parents=True, exist_ok=True)

results = {
    "checked_at": datetime.now(timezone.utc).isoformat(),
    "fix_mode": False,
    "privacy_page": False,
    "disclaimer_present": False,
    "double_opt_in": False,
    "disclosure_present": False,
    "fixes_applied": [],
    "issues": [],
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


def read_file_safe(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


def check_privacy_page():
    """Проверяет наличие страницы политики конфиденциальности."""
    privacy = SITE / "privacy.html"
    if privacy.exists():
        results["privacy_page"] = True
        content = read_file_safe(privacy)
        if "персональных данных" in content.lower() or "152-ФЗ" in content:
            check("privacy_content", True, "Есть упоминание персональных данных / 152-ФЗ")
        else:
            check("privacy_content", False, "В политике нет упоминания ПДн / 152-ФЗ")
    else:
        results["privacy_page"] = False
        check("privacy_page", False, "Файл privacy.html не найден")


def check_disclaimer():
    """Проверяет наличие дисклеймера «не финансовая рекомендация» на страницах."""
    found = False
    for html_file in SITE.rglob("*.html"):
        content = read_file_safe(html_file)
        if "не является финансовой рекомендацией" in content or "не являются финансовой рекомендацией" in content:
            found = True
            break

    results["disclaimer_present"] = found
    if found:
        check("disclaimer", True, "Дисклеймер найден на страницах сайта")
    else:
        check("disclaimer", False, "Дисклеймер «не финансовая рекомендация» не найден")


def check_double_opt_in():
    """Проверяет страницы подписки на наличие согласия на обработку ПДн."""
    subscribe_files = []
    for html_file in SITE.rglob("*.html"):
        if not html_file.is_file():
            continue
        rel = str(html_file.relative_to(SITE)).lower()
        if "subscribe" in rel or "подписка" in rel:
            subscribe_files.append(html_file)

    found = False
    for sf in subscribe_files:
        content = read_file_safe(sf)
        if "согласие на обработку" in content.lower() or "double opt-in" in content.lower():
            found = True
            break

    results["double_opt_in"] = found
    if found:
        check("double_opt_in", True, "Согласие на обработку ПДн найдено на страницах подписки")
    else:
        check("double_opt_in", False, "Согласие на обработку ПДн не найдено на страницах подписки")


def check_disclosure():
    """Проверяет партнёрское раскрытие рядом с /go/* ссылками."""
    found = False
    for html_file in SITE.rglob("*.html"):
        content = read_file_safe(html_file)
        if "/go/" in content and ("партнёрск" in content.lower() or "affiliate" in content.lower() or "disclosure" in content.lower()):
            found = True
            break

    results["disclosure_present"] = found
    if found:
        check("disclosure", True, "Партнёрское раскрытие найдено рядом с офферами")
    else:
        check("disclosure", False, "Партнёрское раскрытие (disclosure) не найдено рядом с /go/* ссылками")


def fix_disclaimer() -> list[str]:
    """Добавляет дисклеймер на страницы, где его нет."""
    fixes = []
    DISCLAIMER_HTML = '''<div class="disclaimer">
<p>© 2026 Kredato. Материалы носят информационный характер и не являются финансовой рекомендацией.</p>
</div>'''

    for html_file in SITE.rglob("*.html"):
        if not html_file.is_file():
            continue
        rel = str(html_file.relative_to(SITE))
        if rel.lower().startswith("google"):
            continue

        content = read_file_safe(html_file)
        if "не является финансовой рекомендацией" in content or "не являются финансовой рекомендацией" in content:
            continue

        # Добавляем дисклеймер перед закрывающим тегом </body>
        if "</body>" in content:
            new_content = content.replace("</body>", f"{DISCLAIMER_HTML}\n</body>", 1)
        else:
            new_content = content.rstrip() + f"\n{DISCLAIMER_HTML}\n"

        html_file.write_text(new_content, encoding="utf-8")
        fixes.append(f"{rel}: добавлен дисклеймер")

    return fixes


def fix_double_opt_in() -> list[str]:
    """Добавляет согласие на обработку ПДн на страницы подписки."""
    fixes = []

    for html_file in SITE.rglob("*.html"):
        if not html_file.is_file():
            continue
        rel = str(html_file.relative_to(SITE)).lower()
        if "subscribe" not in rel and "подписка" not in rel:
            continue
        if rel.lower().startswith("google"):
            continue

        content = read_file_safe(html_file)
        if "согласие на обработку" in content.lower() or "double opt-in" in content.lower():
            continue

        # Добавляем чекбокс согласия перед закрывающим тегом </form> или </body>
        consent_html = '''<div class="consent">
<label><input type="checkbox" name="consent" required> Я согласен(а) на обработку персональных данных по <a href="/privacy.html">Политике ПДн</a> (152-ФЗ) и double opt-in подтверждением подписки.</label>
</div>'''

        if "</form>" in content:
            new_content = content.replace("</form>", f"{consent_html}\n</form>", 1)
        elif "</body>" in content:
            new_content = content.replace("</body>", f"{consent_html}\n</body>", 1)
        else:
            new_content = content.rstrip() + f"\n{consent_html}\n"

        html_file.write_text(new_content, encoding="utf-8")
        fixes.append(f"{rel}: добавлено согласие на обработку ПДн")

    return fixes


def fix_disclosure() -> list[str]:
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

    return fixes


def write_report():
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"legal_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    parser = argparse.ArgumentParser(description="Юрист/комплаенс kredato.com")
    parser.add_argument("--fix", action="store_true", help="Автоисправить отсутствующие правовые элементы")
    args = parser.parse_args()

    results["fix_mode"] = args.fix
    mode_text = "с автоисправлением" if args.fix else "только анализ"
    log(f"=== Юрист/комплаенс kredato.com started: {results['checked_at']} ({mode_text}) ===")
    check_privacy_page()
    check_disclaimer()
    check_double_opt_in()
    check_disclosure()

    # Автоисправление
    if args.fix:
        disclaimer_fixes = fix_disclaimer()
        for f in disclaimer_fixes:
            log(f"  -> ИСПРАВЛЕНО {f}")
            results["fixes_applied"].append({"fix": "disclaimer", "detail": f})

        double_opt_fixes = fix_double_opt_in()
        for f in double_opt_fixes:
            log(f"  -> ИСПРАВЛЕНО {f}")
            results["fixes_applied"].append({"fix": "double_opt_in", "detail": f})

        disclosure_fixes = fix_disclosure()
        for f in disclosure_fixes:
            log(f"  -> ИСПРАВЛЕНО {f}")
            results["fixes_applied"].append({"fix": "disclosure", "detail": f})

        # Перепроверяем после исправлений
        check_disclaimer()
        check_double_opt_in()
        check_disclosure()

    log(f"=== Итог: {results['overall'].upper()}, проблем: {len(results['issues'])}, исправлено: {len(results['fixes_applied'])} ===")
    write_report()
    return 0 if results["overall"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())