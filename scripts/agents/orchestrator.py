#!/usr/bin/env python3
"""Оркестрант kredato.com.

Руководит всеми агентами:
- Проверяет статус последних отчётов всех агентов
- Алертит при сбоях (overall != ok)
- Координирует передачу данных между агентами (например, конкурент → копирайтер)

Пишет отчёт в reports/agents/orchestrator/.
НЕ вносит изменений в код сайта — только мониторит другие агентов.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REPORTS_BASE = REPO / "reports" / "agents"
REPORTS = REPORTS_BASE / "orchestrator"
REPORTS.mkdir(parents=True, exist_ok=True)

AGENTS = [
    "health",
    "seo",
    "copywriter",
    "competitor",
    "designer",
    "smm",
    "email",
    "affiliate",
    "legal",
]

results = {
    "checked_at": datetime.now(timezone.utc).isoformat(),
    "fix_mode": False,
    "agents": {},
    "failed_agents": [],
    "data_flow_issues": [],
    "recommendations": [],
    "fixes_applied": [],
    "overall": "ok",
}


def log(msg: str):
    print(msg, flush=True)


def get_latest_report(agent: str) -> dict | None:
    """Возвращает последний отчёт агента, если есть."""
    agent_dir = REPORTS_BASE / agent
    if not agent_dir.exists():
        return None
    files = sorted(agent_dir.glob("*.json"))
    if not files:
        return None
    latest = files[-1]
    try:
        return json.loads(latest.read_text(encoding="utf-8"))
    except Exception:
        return None


def check_all_agents():
    """Проверяет статус всех агентов."""
    now = datetime.now(timezone.utc)

    for agent in AGENTS:
        report = get_latest_report(agent)
        if report is None:
            results["agents"][agent] = {
                "status": "no_reports",
                "last_run": None,
                "overall": "unknown",
            }
            results["failed_agents"].append(agent)
            results["overall"] = "fail"
            log(f"[{agent}] НЕТ ОТЧЁТОВ — агент nunca не запускался")
            continue

        last_run = report.get("checked_at", "unknown")
        overall = report.get("overall", "unknown")

        # Проверяем давность отчёта (старше 25 часов — тревога)
        try:
            last_run_dt = datetime.fromisoformat(last_run.replace("Z", "+00:00"))
            age_hours = (now - last_run_dt).total_seconds() / 3600
        except Exception:
            age_hours = -1

        stale = age_hours > 25
        failed = overall != "ok"

        results["agents"][agent] = {
            "status": "ok" if not failed and not stale else "issue",
            "last_run": last_run,
            "overall": overall,
            "age_hours": round(age_hours, 1) if age_hours >= 0 else None,
            "stale": stale,
        }

        if failed:
            results["failed_agents"].append(agent)
            results["overall"] = "fail"
            log(f"[{agent}] ОШИБКА: overall={overall}, последний запуск {last_run}")
        elif stale:
            log(f"[{agent}] УСТАРЕЛ: последний запуск {age_hours:.1f} ч назад")
        else:
            log(f"[{agent}] OK: overall={overall}, последний запуск {last_run}")


def check_data_flow():
    """Проверяет цепочки данных между агентами."""
    # Конкурент → копирайтер: идеи из competitor должны попасть в copywriter
    comp_report = get_latest_report("competitor")
    copy_report = get_latest_report("copywriter")

    if comp_report and copy_report:
        comp_ideas = comp_report.get("ideas_for_copywriter", [])
        if comp_ideas:
            results["data_flow_issues"].append({
                "from": "competitor",
                "to": "copywriter",
                "detail": f"{len(comp_ideas)} идей от монитора конкурентов готовы для копирайтера",
            })
            log(f"[DATA FLOW] competitor → copywriter: {len(comp_ideas)} идей")

    # SEO → копирайтер: проблемы SEO должны стать темами для статей
    seo_report = get_latest_report("seo")
    if seo_report and copy_report:
        seo_pages = seo_report.get("pages", {})
        broken_pages = [
            p for p, d in seo_pages.items()
            if isinstance(d, dict) and (not d.get("title") or not d.get("meta_description"))
        ]
        if broken_pages:
            results["data_flow_issues"].append({
                "from": "seo",
                "to": "copywriter",
                "detail": f"{len(broken_pages)} страниц с SEO-проблемами нуждаются в обновлении",
            })
            log(f"[DATA FLOW] seo → copywriter: {len(broken_pages)} страниц с проблемами")


def generate_recommendations():
    """Генерирует рекомендации на основе состояния агентов."""
    if results["failed_agents"]:
        results["recommendations"].append(
            f"Агенты с ошибками: {', '.join(results['failed_agents'])} — проверить логи в GitHub Actions"
        )

    stale = [a for a, d in results["agents"].items() if d.get("stale")]
    if stale:
        results["recommendations"].append(
            f"Агенты не запускались >25 ч: {', '.join(stale)} — проверить расписание кронов"
        )

    if results["data_flow_issues"]:
        results["recommendations"].append(
            "Есть необработанные данные между агентами — запустить копирайтера для обработки идей"
        )

    if not results["failed_agents"] and not stale:
        results["recommendations"].append("Все агенты работают в штатном режиме")


def trigger_github_workflow(workflow_name: str = "site-agents.yml") -> dict:
    """Запускает workflow через GitHub Actions API для перезапуска упавших агентов."""
    import os
    import requests

    token = os.getenv("PAT_TOKEN") or os.getenv("GITHUB_TOKEN")
    repo = os.getenv("GITHUB_REPOSITORY", "demidovichv/kredato")
    if not token:
        return {"ok": False, "error": "PAT_TOKEN или GITHUB_TOKEN не заданы"}

    try:
        r = requests.post(
            f"https://api.github.com/repos/{repo}/actions/workflows/{workflow_name}/dispatches",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            },
            json={"ref": "master"},
            timeout=30,
        )
        if r.status_code == 204:
            return {"ok": True}
        else:
            return {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:200]}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def write_report():
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fname = REPORTS / f"orchestrator_{ts}.json"
    fname.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Отчёт записан: {fname}")
    return fname


def main() -> int:
    parser = argparse.ArgumentParser(description="Оркестрант kredato.com")
    parser.add_argument("--fix", action="store_true", help="Перезапускать упавших агентов через GitHub Actions")
    args = parser.parse_args()

    results["fix_mode"] = args.fix
    mode_text = "с автоперезапуском агентов" if args.fix else "только мониторинг"
    log(f"=== Оркестрант kredato.com started: {results['checked_at']} ({mode_text}) ===")
    check_all_agents()
    check_data_flow()

    # Автоперезапуск упавших агентов
    if args.fix and results["failed_agents"]:
        log(f"Обнаружены упавшие агенты: {', '.join(results['failed_agents'])} — запускаю workflow для перезапуска")
        result = trigger_github_workflow()
        if result["ok"]:
            log("✅ GitHub Actions workflow запущен для перезапуска агентов")
            results["fixes_applied"].append({
                "fix": "workflow_restart",
                "detail": f"Запущен workflow site-agents.yml для перезапуска: {', '.join(results['failed_agents'])}",
            })
        else:
            log(f"⚠️ Не удалось запустить workflow: {result.get('error', 'неизвестно')}")
            results["fixes_applied"].append({
                "fix": "workflow_restart_failed",
                "detail": result.get("error", "неизвестно"),
            })

    generate_recommendations()
    log(f"=== Итог: {results['overall'].upper()}, упавших агентов {len(results['failed_agents'])}, исправлено {len(results['fixes_applied'])} ===")
    write_report()
    return 0 if results["overall"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())