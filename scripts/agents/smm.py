#!/usr/bin/env python3
"""SMM / соцсети kredato.com.

Генерирует посты для соцсетей (Telegram, VK) на основе:
- новых черновиков в content/drafts/
- опубликованных статей в site/
- дайджеста ставок ЦБ

Пишет отчёт в reports/agents/smm/ — что и где опубликовать.
Реальная публикация требует токенов Telegram/VK (добавить в GitHub Secrets при необходимости).
"""
import argparse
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
    "fix_mode": False,
    "new_drafts": [],
    "published_candidates": [],
    "posts_generated": [],
    "posts_published": [],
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


def publish_telegram(draft: dict, text: str) -> dict:
    """Публикует пост в Telegram-канал через Bot API."""
    import os
    import requests

    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return {"ok": False, "error": "TELEGRAM_BOT_TOKEN или TELEGRAM_CHAT_ID не заданы"}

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


def publish_vk(draft: dict, text: str) -> dict:
    """Публикует пост в VK через API."""
    import os
    import requests

    token = os.getenv("VK_SERVICE_TOKEN")
    group_id = os.getenv("VK_GROUP_ID")
    if not token or not group_id:
        return {"ok": False, "error": "VK_SERVICE_TOKEN или VK_GROUP_ID не заданы"}

    try:
        r = requests.post(
            "https://api.vk.com/method/wall.post",
            data={
                "access_token": token,
                "v": "5.199",
                "owner_id": f"-{group_id}",
                "message": text,
                "from_group": 1,
            },
            timeout=30,
        )
        if r.status_code == 200:
            data = r.json()
            if "error" in data:
                return {"ok": False, "error": str(data["error"])[:200]}
            return {"ok": True}
        else:
            return {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:200]}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def write_report():
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"smm_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    parser = argparse.ArgumentParser(description="SMM kredato.com")
    parser.add_argument("--fix", action="store_true", help="Публиковать посты в Telegram и VK (если есть токены)")
    args = parser.parse_args()

    results["fix_mode"] = args.fix
    mode_text = "с публикацией" if args.fix else "только отчёт"
    log(f"=== SMM kredato.com started: {results['checked_at']} ({mode_text}) ===")

    tokens = check_social_tokens()
    results["telegram_token"] = tokens["telegram"]
    results["vk_token"] = tokens["vk"]

    drafts = scan_new_drafts()
    results["new_drafts"] = drafts
    log(f"Новых черновиков: {len(drafts)}")

    posts = []
    posts_published = []
    for draft in drafts:
        tg_post = generate_telegram_post(draft)
        vk_post = generate_vk_post(draft)
        post = {
            "draft": draft["title"],
            "telegram": tg_post,
            "vk": vk_post,
            "published": {},
        }
        log(f"Пост сгенерирован: {draft['title'][:50]}...")

        if args.fix:
            # Публикуем в Telegram
            tg_result = publish_telegram(draft, tg_post)
            post["published"]["telegram"] = tg_result
            if tg_result["ok"]:
                log(f"  -> ОПУБЛИКОВАНО в Telegram: {draft['title'][:40]}...")
            else:
                log(f"  -> ОШИБКА Telegram: {tg_result.get('error', 'неизвестно')}")

            # Публикуем в VK
            vk_result = publish_vk(draft, vk_post)
            post["published"]["vk"] = vk_result
            if vk_result["ok"]:
                log(f"  -> ОПУБЛИКОВАНО в VK: {draft['title'][:40]}...")
            else:
                log(f"  -> ОШИБКА VK: {vk_result.get('error', 'неизвестно')}")

        posts.append(post)
        if post["published"]:
            posts_published.append(post)

    results["posts_generated"] = posts
    results["posts_published"] = posts_published

    if args.fix:
        if not tokens["telegram"]:
            log("TELEGRAM_BOT_TOKEN не найден — публикация в Telegram пропущена")
        if not tokens["vk"]:
            log("VK_SERVICE_TOKEN не найден — публикация в VK пропущена")
    else:
        if not tokens["telegram"]:
            log("TELEGRAM_BOT_TOKEN не найден — посты не публикуются, только отчёт")
        if not tokens["vk"]:
            log("VK_SERVICE_TOKEN не найден — посты не публикуются, только отчёт")

    log(f"=== Итог: постов сгенерировано {len(posts)}, опубликовано {len(posts_published)} ===")
    write_report()
    return 0


if __name__ == "__main__":
    sys.exit(main())