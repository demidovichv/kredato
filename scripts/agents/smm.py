#!/usr/bin/env python3
"""SMM / соцсети kredato.com.

Генерирует посты для соцсетей (Telegram, VK) на основе:
- новых черновиков в content/drafts/
- опубликованных статей в site/
- дайджеста ставок ЦБ

Пишет отчёт в reports/agents/smm/ — что и где опубликовать.
Реальная публикация требует токенов Telegram/VK (добавить в GitHub Secrets при необходимости).
"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DRAFTS = REPO / "content" / "drafts"
SITE = REPO / "site"
REPORTS = REPO / "reports" / "agents" / "smm"
REPORTS.mkdir(parents=True, exist_ok=True)

results = {
    "checked_at": datetime.now(timezone.utc).isoformat(),
    "new_drafts": [],
    "published_candidates": [],
    "posts_generated": [],
    "telegram_token": False,
    "vk_token": False,
    "overall": "ok",
}


def log(msg: str):
    print(msg, flush=True)


def scan_new_drafts() -> list[dict]:
    """Находит новые неопубликованные черновики."""
    drafts = []
    if not DRAFTS.exists():
        return drafts

    for md_file in sorted(DRAFTS.glob("*.md")):
        try:
            content = md_file.read_text(encoding="utf-8")
        except Exception:
            continue

        # Извлекаем title из frontmatter
        m_title = re.search(r"^title:\s*(.+)$", content, re.M)
        title = m_title.group(1).strip() if m_title else md_file.stem

        m_category = re.search(r"^category:\s*(.+)$", content, re.M)
        category = m_category.group(1).strip() if m_category else ""

        drafts.append({
            "file": md_file.name,
            "title": title,
            "category": category,
            "path": str(md_file.relative_to(REPO)),
        })

    return drafts


def generate_telegram_post(draft: dict) -> str:
    """Генерирует пост для Telegram-канала."""
    return f"""📊 Новая статья на kredato.com

{draft['title']}

Читайте на нашем сайте: https://kredato.com/{draft['path'].replace('.md', '')}

#финансы #кредиты #вклады #kredato"""


def generate_vk_post(draft: dict) -> str:
    """Генерирует пост для VK."""
    return f"""Новая статья на kredato.com: {draft['title']}

Подробнее на нашем сайте: https://kredato.com/{draft['path'].replace('.md', '')}

#финансы #кредиты #вклады #kredato"""


def check_social_tokens() -> dict:
    """Проверяет наличие токенов соцсетей в окружении."""
    import os
    return {
        "telegram": bool(os.getenv("TELEGRAM_BOT_TOKEN")),
        "vk": bool(os.getenv("VK_SERVICE_TOKEN")),
    }


def write_report():
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"smm_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    log(f"=== SMM kredato.com started: {results['checked_at']} ===")

    tokens = check_social_tokens()
    results["telegram_token"] = tokens["telegram"]
    results["vk_token"] = tokens["vk"]

    drafts = scan_new_drafts()
    results["new_drafts"] = drafts
    log(f"Новых черновиков: {len(drafts)}")

    posts = []
    for draft in drafts:
        tg_post = generate_telegram_post(draft)
        vk_post = generate_vk_post(draft)
        posts.append({
            "draft": draft["title"],
            "telegram": tg_post,
            "vk": vk_post,
        })
        log(f"Пост сгенерирован: {draft['title'][:50]}...")

    results["posts_generated"] = posts

    if not tokens["telegram"]:
        log("TELEGRAM_BOT_TOKEN не найден — посты не публикуются, только отчёт")
    if not tokens["vk"]:
        log("VK_SERVICE_TOKEN не найден — посты не публикуются, только отчёт")

    log(f"=== Итог: постов сгенерировано {len(posts)} ===")
    write_report()
    return 0


if __name__ == "__main__":
    sys.exit(main())