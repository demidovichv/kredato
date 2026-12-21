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
    "privacy_page": False,
    "disclaimer_present": False,
    "double_opt_in": False,
    "disclosure_present": False,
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


def write_report():
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"legal_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    log(f"=== Юрист/комплаенс kredato.com started: {results['checked_at']} ===")
    check_privacy_page()
    check_disclaimer()
    check_double_opt_in()
    check_disclosure()
    log(f"=== Итог: {results['overall'].upper()}, проблем: {len(results['issues'])} ===")
    write_report()
    return 0 if results["overall"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())