#!/usr/bin/env python3
"""Копирайтер / контент-менеджер kredato.com.

Генерирует идеи и черновики статей на основе:
- существующего контента в site/ (что уже написано, даты публикации)
- отчёта SEO-аналитика (репорты в reports/agents/seo/)
- запросов конкурентов (если есть отчёт монитора конкурентов)

Пишет черновики в content/drafts/ (не трогает live-сайт).
Если NVIDIA_API_KEY есть в окружении — генерирует через NIM (nemotron).
Если ключа нет — пишет шаблонные черновики без ИИ.
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
except ImportError as e:
    print(f"Missing dep: {e}. Run: pip install requests")
    sys.exit(2)

REPO = Path(__file__).resolve().parents[2]
SITE = REPO / "site"
DRAFTS = REPO / "content" / "drafts"
REPORTS_SEO = REPO / "reports" / "agents" / "seo"
REPORTS = REPO / "reports" / "agents" / "copywriter"
REPORTS.mkdir(parents=True, exist_ok=True)
DRAFTS.mkdir(parents=True, exist_ok=True)

HEADERS = {"User-Agent": "Mozilla/5.0 (Kredato Copywriter Agent; +https://kredato.com)"}
TIMEOUT = 30

NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY")
NVIDIA_BASE = "https://integrate.api.nvidia.com/v1"
NVIDIA_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"  # бесплатная модель в NIM


def log(msg: str):
    print(msg, flush=True)


def nvidia_generate(prompt: str, system: str = None) -> str | None:
    """Генерация через NVIDIA NIM. Возвращает текст или None при ошибке/отсутствии ключа."""
    if not NVIDIA_API_KEY:
        log("NVIDIA_API_KEY не найден — генерирую шаблонный черновик без ИИ")
        return None

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    try:
        r = requests.post(
            f"{NVIDIA_BASE}/chat/completions",
            headers={
                "Authorization": f"Bearer {NVIDIA_API_KEY}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            json={
                "model": NVIDIA_MODEL,
                "messages": messages,
                "temperature": 0.7,
                "max_tokens": 2000,
            },
            timeout=60,
        )
        if r.status_code == 200:
            data = r.json()
            return data["choices"][0]["message"]["content"]
        else:
            log(f"NVIDIA API error {r.status_code}: {r.text[:200]}")
            return None
    except Exception as e:
        log(f"NVIDIA API exception: {e}")
        return None


def scan_existing_content() -> list[dict]:
    """Собирает список существующих статей с датами и заголовками."""
    articles = []
    for html_file in SITE.rglob("*.html"):
        try:
            content = html_file.read_text(encoding="utf-8")
        except Exception:
            continue

        # Titel
        m_title = re.search(r"<title>(.*?)</title>", content, re.S | re.I)
        title = m_title.group(1).strip() if m_title else ""

        # description
        m_desc = re.search(r'<meta name="description"[^>]*content="([^"]*)"', content, re.I)
        desc = m_desc.group(1).strip() if m_desc else ""

        # datePublished из JSON-LD
        m_date = re.search(r'"datePublished"\s*:\s*"([^"]+)"', content)
        date_pub = m_date.group(1) if m_date else ""

        # категория из пути
        rel = html_file.relative_to(SITE)
        parts = rel.parts
        category = parts[0] if len(parts) > 1 else "root"

        articles.append({
            "path": str(rel),
            "category": category,
            "title": title,
            "description": desc,
            "date_published": date_pub,
        })

    return articles


def load_latest_seo_report() -> dict | None:
    """Берёт последний отчёт SEO-аналитика, если есть."""
    if not REPORTS_SEO.exists():
        return None
    files = sorted(REPORTS_SEO.glob("seo_*.json"))
    if not files:
        return None
    latest = files[-1]
    try:
        return json.loads(latest.read_text(encoding="utf-8"))
    except Exception:
        return None


def generate_idea_prompt(existing: list[dict], seo: dict | None) -> str:
    """Формирует промпт для генерации идей статей."""
    titles = "\n".join(f"- {a['title']} ({a['category']}, {a['date_published']})" for a in existing[:30])

    seo_info = ""
    if seo:
        seo_info += "\n\nОтчёт SEO-аналитика:\n"
        for page, data in list(seo.get("pages", {}).items())[:10]:
            if isinstance(data, dict) and "title" in data:
                issues = []
                if not data.get("title"):
                    issues.append("нет title")
                if not data.get("meta_description"):
                    issues.append("нет description")
                if not data.get("canonical"):
                    issues.append("нет canonical")
                if not data.get("h1"):
                    issues.append("нет h1")
                if issues:
                    seo_info += f"- {page}: {', '.join(issues)}\n"

    return f"""Ты — финансовый редактор сайта kredato.com (кредиты, вклады, страхование, заработок).

Существующие статьи на сайте:
{titles}

{seo_info}

Задача: предложи 5 новых тем для статей, которых ещё нет на сайте, которые востребованы пользователями в РУнете и подходят под монетизацию через партнёрские офферы (кредитные карты, вклады, ипотека, страхование, МФО).

Для каждой темы укажи:
1. Название статьи (H1)
2. Краткое описание (2–3 предложения)
3. Категория (fin / strah / earning / learn)
4. Ключевые слова для SEO (3–5 шт.)
5. Какая партнёрская ссылка (/go/*) может быть встроена
6. План статьи (5–7 пунктов)

Пиши на русском, без воды, только конкретные финансовые темы для российской аудитории."""


def generate_article_prompt(idea: dict) -> str:
    """Промпт для генерации черновика статьи."""
    return f"""Напиши черновик статьи для сайта kredato.com.

Тема: {idea.get('title', '')}
Категория: {idea.get('category', 'fin')}
Описание: {idea.get('description', '')}
Ключевые слова: {idea.get('keywords', '')}
Партнёрская ссылка: {idea.get('affiliate_link', '')}
План: {idea.get('outline', '')}

Требования:
- H1 заголовок,導入 (лид) 2–3 предложения
- Минимум 5 разделов с H2
- В каждом разделе 2–4 абзаца
- Блок "Коротко" (callout) в начале
- Блок "Важно" с дисклеймером "не является финансовой рекомендацией" в конце
- В тексте естественная вставка партнёрской ссылки /go/* (1–2 раза)
- Meta description 150–160 символов
- Дата публикации: сегодня
- Формат: Markdown

Пиши на русском, для российской аудитории, финансовый стиль, без воды."""


def template_idea(existing: list[dict], seo: dict | None) -> list[dict]:
    """Генерирует шаблонные идеи без ИИ."""
    ideas = [
        {
            "title": "Как выбрать дебетовую карту с кэшбэком 2026: сравнение условий топ-5 банков",
            "category": "fin",
            "description": "Сравнение дебетовых карт с кэшбэком: проценты, условия начисления, лимиты, комиссии.",
            "keywords": "дебетовая карта кэшбэк 2026 сравнение банки",
            "affiliate_link": "/go/debetovye-karty",
            "outline": "Что такое кэшбэк и как он работает\nТоп-5 банков с лучшими условиями\nНа что смотреть при выборе\nСкрытые комиссии\nКак оформить карту онлайн",
        },
        {
            "title": "Ипотека для молодой семьи в 2026: программы, ставки, условия",
            "category": "fin",
            "description": "Обзор ипотечных программ для молодых семей: государственная поддержка, ставки, первоначальный взнос.",
            "keywords": "ипотека молодая семья 2026 ставка программа",
            "affiliate_link": "/go/ipoteka",
            "outline": "Государственные программы поддержки\nСтавки по ипотеке в 2026\nПервоначальный взнос\nТребования к заемщику\nКак оформить ипотеку",
        },
        {
            "title": "Страхование имущества и ответственности: что выбрать в 2026",
            "category": "strah",
            "description": "Обзор видов страхования имущества: квартира, дом, гражданская ответственность, сравнение условий.",
            "keywords": "страхование имущества 2026 сравнение страховые компании",
            "affiliate_link": "/go/strahovanie",
            "outline": "Виды страхования имущества\nЧто покрывает страховка\nКак выбрать страховую компанию\nСравнение условий и цен\nКак оформить полис онлайн",
        },
        {
            "title": "Заработок на маркетплейсах с нуля: пошаговая инструкция 2026",
            "category": "earning",
            "description": "Как начать продавать на Wildberries, Ozon и других маркетплейсах: от регистрации до первых продаж.",
            "keywords": "заработок маркетплейсы с нуля 2026 инструкция",
            "affiliate_link": "/go/earning",
            "outline": "Выбор маркетплейса\nРегистрация и документы\nПодбор товара и логистика\nЗапуск продаж\nОптимизация и масштабирование",
        },
        {
            "title": "Кредитная карта с льготным периодом: как пользоваться и не переплатить",
            "category": "fin",
            "description": "Практические советы по использованию кредитных карт с грейс-периодом: как не попасть на проценты.",
            "keywords": "кредитная карта льготный период грейс 2026",
            "affiliate_link": "/go/kreditnye-karty",
            "outline": "Что такое грейс-период\nКак правильно пользоваться картой\nЧастые ошибки заемщиков\nСравнение условий банков\nКак закрыть кредитную карту",
        },
    ]
    return ideas


def template_article(idea: dict) -> str:
    """Генерирует шаблонную статью без ИИ."""
    return f"""# {idea['title']}

> **Коротко:** {idea['description']}

## Введение

В 2026 году рынок финансовых услуг в России продолжает меняться. Ставки, условия и программы обновляются регулярно, и без актуальной информации легко ошибиться при выборе продукта. В этом материале разберем ключевые моменты, чтобы вы могли принять взвешенное решение.

{idea.get('description', '')}

## Основные разделы

### Что важно знать

Прежде чем оформлять любой финансовый продукт, стоит внимательно изучить условия договора, комиссии и скрытые платежи. Это поможет избежать лишних расходов в будущем.

### Сравнение условий

Разные банки и страховые компании предлагают разные условия. Мы собрали основные параметры, на которые стоит обратить внимание при выборе.

### Как оформить онлайн

Большинство продуктов можно оформить онлайн за 10–15 минут. Необходим только паспорт и доступ к интернету.

### Риски и нюансы

Каждый финансовый продукт имеет свои риски. Важно понимать их заранее и быть готовым к различным сценариям.

## Альтернативы и партнёрские предложения

Если вы готовы перейти к оформлению, ознакомьтесь с актуальными предложениями наших партнёров: {idea.get('affiliate_link', '')}

## Важно

Материалы носят информационный характер и не являются финансовой рекомендацией. Перед принятием решения консультируйтесь со специалистом.

---

*Ориентировочная дата публикации: {datetime.now(timezone.utc).strftime('%Y-%m-%d')}*"""


def write_draft(article: dict, content: str) -> Path:
    """Пишет черновик статьи в content/drafts/."""
    slug = re.sub(r"[^\w\s-]", "", article["title"]).strip().lower()
    slug = re.sub(r"[-\s]+", "-", slug)
    fname = DRAFTS / f"{slug}.md"
    frontmatter = f"""---
title: {article['title']}
category: {article['category']}
keywords: {article.get('keywords', '')}
affiliate_link: {article.get('affiliate_link', '')}
created_at: {datetime.now(timezone.utc).isoformat()}
status: draft
---

"""
    fname.write_text(frontmatter + content, encoding="utf-8")
    return fname


def load_latest_legal_report() -> dict | None:
    """Берёт последний отчёт юриста, чтобы проверить, прошли ли проверку правовые элементы."""
    legal_dir = REPORTS.parent / "legal"
    if not legal_dir.exists():
        return None
    files = sorted(legal_dir.glob("legal_*.json"))
    if not files:
        return None
    latest = files[-1]
    try:
        return json.loads(latest.read_text(encoding="utf-8"))
    except Exception:
        return None


def is_legal_ok() -> bool:
    """Проверяет, прошёл ли последний отчёт юриста со статусом OK."""
    report = load_latest_legal_report()
    if not report:
        return False
    return report.get("overall") == "ok"


def publish_draft_to_site(draft: dict, content: str) -> bool:
    """Публикует одобренный черновик на сайт как HTML-страницу."""
    slug = re.sub(r"[^\w\s-]", "", draft["title"]).strip().lower()
    slug = re.sub(r"[-\s]+", "-", slug)
    category = draft.get("category", "fin")

    target_dir = SITE / category / slug
    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = target_dir / "index.html"

    title = draft.get("title", "")
    desc = draft.get("description", "")
    keywords = draft.get("keywords", "")
    affiliate_link = draft.get("affiliate_link", "")
    canonical_url = f"https://kredato.com/{category}/{slug}/"

    html = f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{canonical_url}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<link rel="stylesheet" href="../../../assets/css/style.css?v=10">
<script src="../../../assets/js/site.js" defer></script>
<script src="../../../assets/js/analytics.js" defer></script>
<script src="../../../assets/js/consent.js" defer></script>
</head>
<body>
<header class="site">
  <div class="wrap">
    <div class="logo">Kred<span>ato</span> · Финансы</div>
    <nav><a href="../../../">Хаб</a> <a href="../../../fin/">Финансы</a> <a href="../../../strah/">Страхование</a> <a href="../../../earning/">Заработок</a> <a href="../../../privacy.html">ПДн</a></nav>
  </div>
</header>
<section class="hero">
  <div class="wrap">
    <h1>{title}</h1>
    <p class="lead">{desc}</p>
  </div>
</section>
<main class="prose">
<div class="callout ok">
<strong>Коротко:</strong> {desc}
</div>
{content}
<div class="callout warn">
<strong>Важно:</strong> материалы носят информационный характер и не являются финансовой рекомендацией.
</div>
</main>
<footer class="site">
<div class="wrap">
<div class="disclaimer">
<p>© 2026 Kredato. Материалы носят информационный характер и не являются финансовой рекомендацией.</p>
<p><a href="../../../privacy.html">Политика ПДн</a> · <a href="../../../">Главная</a></p>
</div>
</div>
</footer>
</body>
</html>"""

    target_file.write_text(html, encoding="utf-8")
    return True


def write_report(results: dict):
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"copywriter_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Копирайтер kredato.com")
    parser.add_argument("--fix", action="store_true", help="Публиковать одобренные черновики на сайт после проверки юриста")
    args = parser.parse_args()

    results = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "fix_mode": args.fix,
        "existing_articles": 0,
        "ideas_generated": 0,
        "drafts_written": [],
        "drafts_published": [],
        "ai_used": bool(NVIDIA_API_KEY),
        "overall": "ok",
    }
    mode_text = "с автопубликацией" if args.fix else "только черновики"
    log(f"=== Копирайтер kredato.com started: {results['checked_at']} ({mode_text}) ===")

    existing = scan_existing_content()
    results["existing_articles"] = len(existing)
    log(f"Найдено существующих статей: {len(existing)}")

    seo = load_latest_seo_report()

    ideas = []
    prompt = generate_idea_prompt(existing, seo)
    system = "Ты — опытный финансовый редактор и контент-стратег. Пиши только на русском, без воды, только практика."

    ai_text = nvidia_generate(prompt, system)
    if ai_text:
        blocks = re.split(r"\n\s*\n", ai_text.strip())
        for block in blocks:
            if re.search(r"^(1\.|2\.|3\.|4\.|5\.)", block.strip()):
                ideas.append({
                    "title": block.strip()[:100],
                    "category": "fin",
                    "description": block.strip(),
                    "keywords": "",
                    "affiliate_link": "",
                    "outline": "",
                })
    if not ideas:
        ideas = template_idea(existing, seo)
        log(f"Использую шаблонные идеи: {len(ideas)} шт.")
    else:
        log(f"ИИ сгенерировал идей: {len(ideas)} шт.")

    results["ideas_generated"] = len(ideas)
    drafts_written = []
    drafts_published = []

    legal_ok = is_legal_ok() if args.fix else False
    if args.fix and not legal_ok:
        log("Юрист ещё не подтвердил правовую чистоту сайта — публикация черновиков отложена")

    for idea in ideas:
        article_prompt = generate_article_prompt(idea)
        ai_article = nvidia_generate(article_prompt, system)

        if ai_article:
            content = ai_article
            log(f"Черновик через ИИ: {idea['title'][:60]}...")
        else:
            content = template_article(idea)
            log(f"Черновик шаблонный: {idea['title'][:60]}...")

        fname = write_draft(idea, content)
        drafts_written.append({"title": idea["title"], "file": str(fname.relative_to(REPO))})

        # Публикуем на сайт, если --fix и юрист одобрил
        if args.fix and legal_ok:
            if publish_draft_to_site(idea, content):
                drafts_published.append({"title": idea["title"], "category": idea.get("category", "fin")})
                log(f"  -> ОПУБЛИКОВАНО на сайт: {idea['title'][:60]}...")

    results["drafts_written"] = drafts_written
    results["drafts_published"] = drafts_published
    results["ai_used"] = bool(NVIDIA_API_KEY)
    results["overall"] = "ok"

    log(f"=== Итог: идей {len(ideas)}, черновиков {len(drafts_written)}, опубликовано {len(drafts_published)} ===")
    write_report(results)
    return 0


if __name__ == "__main__":
    sys.exit(main())