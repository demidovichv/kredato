#!/usr/bin/env python3
"""
Google Search Console API — автоматическое отслеживание позиций kredato.com.

Требует:
  - GOOGLE_CLIENT_ID и GOOGLE_CLIENT_SECRET из Google Cloud Console
  - OAuth-доступ от владельца сайта (read-only к свойствам в GSC)

Режимы:
  --auth       Пройти OAuth-авторизацию (получить код → ввести в скрипт)
  --list       Список свойств (сайтов) в GSC
  --positions  Выгрузить позиции по запросам за период (по умолчанию 28 дней)

Отчёт пишется в reports/agents/gsc/
"""

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import requests
except ImportError:
    print("Нужно: pip install requests")
    sys.exit(2)

try:
    from google.oauth2.service_account import Credentials as SACredentials
    HAS_GOOGLE_AUTH = True
except ImportError:
    HAS_GOOGLE_AUTH = False

REPO = Path(__file__).resolve().parents[2]
REPORTS = REPO / "reports" / "agents" / "gsc"
REPORTS.mkdir(parents=True, exist_ok=True)

GSC_BASE = "https://searchconsole.googleapis.com/webmasters/v3"
OAUTH_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
OAUTH_TOKEN = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"

CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET")
SERVICE_ACCOUNT_JSON = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
TOKEN_FILE = REPO / "config" / "gsc_token.json"

CONFIG_DIR = REPO / "config"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)


def log(msg: str):
    print(msg, flush=True)


def load_token() -> dict | None:
    if TOKEN_FILE.exists():
        try:
            return json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def save_token(token: dict):
    TOKEN_FILE.write_text(json.dumps(token, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"Токен сохранён: {TOKEN_FILE}")


def auth_url() -> str:
    params = {
        "client_id": CLIENT_ID,
        "redirect_uri": "urn:ietf:wg:oauth:2.0:oob",
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
    }
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    return f"{OAUTH_AUTH}?{qs}"


def exchange_code(code: str) -> dict:
    data = {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": "urn:ietf:wg:oauth:2.0:oob",
    }
    r = requests.post(OAUTH_TOKEN, data=data, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"OAuth error {r.status_code}: {r.text[:300]}")
    token = r.json()
    save_token(token)
    return token


def refresh_access_token(token: dict) -> dict:
    data = {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "refresh_token": token["refresh_token"],
        "grant_type": "refresh_token",
    }
    r = requests.post(OAUTH_TOKEN, data=data, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"Token refresh error {r.status_code}: {r.text[:300]}")
    new_token = r.json()
    # Сохраняем обновлённый access_token, оставляя старый refresh_token
    merged = {**token, **new_token}
    if "refresh_token" not in merged:
        merged["refresh_token"] = token["refresh_token"]
    save_token(merged)
    return merged


def get_service_account_access_token() -> str:
    """Получает access token через Service Account JSON ключ (для CI/CD)."""
    if not HAS_GOOGLE_AUTH:
        raise RuntimeError(
            "google-auth не установлен. Нужно: pip install google-auth google-auth-oauthlib"
        )
    if not SERVICE_ACCOUNT_JSON:
        raise RuntimeError(
            "GOOGLE_SERVICE_ACCOUNT_JSON не задан. Установите переменную с JSON ключом сервисного аккаунта."
        )
    try:
        sa_info = json.loads(SERVICE_ACCOUNT_JSON)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Неверный JSON в GOOGLE_SERVICE_ACCOUNT_JSON: {e}")

    credentials = SACredentials.from_service_account_info(sa_info, scopes=[SCOPE])
    # Принудительно получаем свежий токен
    credentials.refresh(requests.Request())
    return credentials.token


def get_access_token() -> str:
    # Если задан Service Account JSON — используем его (приоритет для CI)
    if SERVICE_ACCOUNT_JSON:
        return get_service_account_access_token()

    token = load_token()
    if not token:
        raise RuntimeError("Токен не найден. Запустите --auth для авторизации.")
    access = token.get("access_token")
    expiry = token.get("expiry")
    # Если истекает через менее 5 минут — обновляем
    if expiry:
        exp = datetime.fromisoformat(expiry.replace("Z", "+00:00")) if isinstance(expiry, str) else datetime.fromtimestamp(expiry, tz=timezone.utc)
        if exp <= datetime.now(timezone.utc) + timedelta(minutes=5):
            token = refresh_access_token(token)
            access = token["access_token"]
    return access


def gsc_request(method: str, path: str, payload: dict | None = None) -> dict:
    token = get_access_token()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    url = f"{GSC_BASE}{path}"
    r = requests.request(method, url, headers=headers, json=payload, timeout=60)
    if r.status_code == 401:
        # Пробуем обновить токен и повторить
        token = refresh_access_token(load_token())
        headers["Authorization"] = f"Bearer {token}"
        r = requests.request(method, url, headers=headers, json=payload, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"GSC API error {r.status_code}: {r.text[:500]}")
    return r.json()


def list_properties() -> list[dict]:
    data = gsc_request("GET", "/sites/list")
    return data.get("siteEntry", [])


def search_analytics(site_url: str, days: int = 28, row_limit: int = 1000) -> dict:
    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=days - 1)

    payload = {
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "dimensions": ["query", "page", "country", "device"],
        "rowLimit": row_limit,
        "dataState": ["all"],
    }
    data = gsc_request("POST", f"/sites/{site_url}/searchAnalytics/query", payload)
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="Google Search Console — позиции kredato.com")
    parser.add_argument("--auth", action="store_true", help="Пройти OAuth-авторизацию")
    parser.add_argument("--list", action="store_true", help="Список свойств в GSC")
    parser.add_argument("--positions", action="store_true", help="Выгрузить позиции по запросам")
    parser.add_argument("--days", type=int, default=28, help="Период в днях (по умолчанию 28)")
    parser.add_argument("--site", type=str, default=None, help="URL сайта в GSC (например, https://kredato.com/)")
    parser.add_argument("--limit", type=int, default=1000, help="Максимум строк в отчёте")
    args = parser.parse_args()

    if not CLIENT_ID or not CLIENT_SECRET:
        print("Нужно задать GOOGLE_CLIENT_ID и GOOGLE_CLIENT_SECRET в окружении или .env")
        print("Получить можно в Google Cloud Console → APIs & Services → Credentials")
        return 2

    if args.auth:
        if not CLIENT_ID or not CLIENT_SECRET:
            print("Нужен GOOGLE_CLIENT_ID и GOOGLE_CLIENT_SECRET для --auth")
            return 2
        url = auth_url()
        print("\n" + "=" * 70)
        print("Шаг 1: Перейдите по этой ссылке в браузере:")
        print(url)
        print("\nШаг 2: Разрешите доступ к данным Search Console (только чтение).")
        print("Шаг 3: Скопируйте полученный код и вставьте его ниже.\n")
        code = input("Введите код авторизации: ").strip()
        try:
            token = exchange_code(code)
            print("\n✓ Авторизация успешна. Токен сохранён.")
            print("Теперь запустите: python scripts/agents/gsc_positions.py --list")
        except Exception as e:
            print(f"\n✗ Ошибка авторизации: {e}")
            return 1
        return 0

    if args.list:
        try:
            sites = list_properties()
            print(f"\nНайдено свойств в GSC: {len(sites)}")
            for s in sites:
                print(f"  {s.get('siteUrl')} — разрешение: {s.get('permissionLevel')}")
        except Exception as e:
            print(f"✗ Ошибка: {e}")
            return 1
        return 0

    if args.positions:
        token = load_token()
        if not token:
            print("✗ Сначала пройдите авторизацию: --auth")
            return 1

        # Определяем сайт
        site_url = args.site
        if not site_url:
            try:
                sites = list_properties()
                kredato = [s for s in sites if "kredato.com" in s.get("siteUrl", "")]
                if kredato:
                    site_url = kredato[0]["siteUrl"]
                    print(f"Использую свойство: {site_url}")
                elif sites:
                    site_url = sites[0]["siteUrl"]
                    print(f"Использую первое свойство: {site_url}")
                else:
                    print("✗ Нет свойств в GSC. Добавьте сайт в Search Console.")
                    return 1
            except Exception as e:
                print(f"✗ Ошибка при получении списка свойств: {e}")
                return 1

        try:
            data = search_analytics(site_url, days=args.days, row_limit=args.limit)
        except Exception as e:
            print(f"✗ Ошибка выгрузки аналитики: {e}")
            return 1

        rows = data.get("rows", [])
        print(f"\nВыгружено строк: {len(rows)} за {args.days} дней")
        print(f"Сайт: {site_url}")

        # Сохраняем полный отчёт
        report = {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "site": site_url,
            "period_days": args.days,
            "rows": rows,
            "total": data.get("responseAggregationType", "byProperty"),
        }
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        fname = REPORTS / f"gsc_positions_{ts}.json"
        fname.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Отчёт сохранён: {fname}")

        # Выводим топ-20 по показам
        print("\nТоп-20 запросов по показам:")
        sorted_rows = sorted(rows, key=lambda r: r.get("impressions", 0), reverse=True)
        print(f"{'Запрос':<45} {'Страница':<40} {'Позиция':>9} {'Показы':>8} {'Клики':>7} {'CTR':>6}")
        print("-" * 120)
        for r in sorted_rows[:20]:
            query = r.get("keys", [""])[0][:45]
            page = r.get("keys", ["", ""])[1][:40] if len(r.get("keys", [])) > 1 else ""
            pos = r.get("position", 0)
            impr = r.get("impressions", 0)
            clicks = r.get("clicks", 0)
            ctr = r.get("ctr", 0)
            print(f"{query:<45} {page:<40} {pos:>9.1f} {impr:>8} {clicks:>7} {ctr:>6.1%}")

        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
