#!/usr/bin/env python3
"""Обновляет открытые ставки в site/assets/data/rates.json
и актуализирует дату в site/index.html.

Источники (в порядке приоритета):
- Основной: CBR xlsx-файлы по депозитам/кредитам/ипотеке
- Резерв 1: cbr-xml-daily.ru/daily_json.js (курсы валют ЦБ, JSON)
- Резерв 2: kurs-rublya.ru API (банковские ставки, JSON)
- Фолбэк: статические диапазоны, если все источники недоступны

Поведение:
- Всегда пишет rates.json и index.html с сегодняшней датой
- stale=true в rates.status.json только информирует, не блокирует
- Если CBR XLSX недоступен — используются резервные источники
"""
import json
import re
import sys
from datetime import date, datetime, timezone, timedelta
from io import BytesIO
from pathlib import Path

import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

try:
    import requests
except ImportError as e:
    print(f"Missing dep: {e}. Run: pip install requests openpyxl")
    sys.exit(2)

REPO = Path(__file__).resolve().parents[1]
INDEX = REPO / "site" / "index.html"
RATES = REPO / "site" / "assets" / "data" / "rates.json"
STATUS = REPO / "site" / "assets" / "data" / "rates.status.json"

CBR_DEPOSITS = "https://www.cbr.ru/vfs/statistics/pdko/int_rat/deposits.xlsx"
CBR_LOANS = "https://www.cbr.ru/vfs/statistics/pdko/int_rat/loans_ind_new.xlsx"
CBR_MORTGAGE = "https://www.cbr.ru/vfs/statistics/BankSector/Mortgage/02_08_Rates_housing.xlsx"

# Резервные источники: сайты банков (когда данные ЦБ устарели)
GPB_DEPOSITS_URL = "https://www.gazprombank.ru/personal/increase/deposits/"
TBANK_DEPOSITS_URL = "https://tbank.ru/deposits"

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
STALE_THRESHOLD_DAYS = 3


def fetch_xlsx(url: str, retries: int = 3, backoff: float = 1.5) -> bytes | None:
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, headers=HEADERS, timeout=60)
            r.raise_for_status()
            return r.content
        except Exception as e:
            last_err = e
            print(f"  -> fetch failed {url} attempt={attempt}: {e}")
    print(f"  -> fetch exhausted retries for {url}: {last_err}")
    return None


def fetch_json(url: str, retries: int = 3, timeout: int = 30) -> dict | None:
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, headers=HEADERS, timeout=timeout)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            last_err = e
            print(f"  -> fetch failed {url} attempt={attempt}: {e}")
    print(f"  -> fetch exhausted retries for {url}: {last_err}")
    return None


def get_latest_row(ws, max_check: int = 200):
    """Return the last non-empty data row as (row_index, values)."""
    last = None
    for i, row in enumerate(ws.iter_rows(min_row=1, max_row=max_check, values_only=True)):
        if row[0] and any(v is not None for v in row[1:]):
            last = (i, row)
    return last


def extract_latest_deposits(data: bytes) -> tuple[float, float] | None:
    try:
        from openpyxl import load_workbook
    except Exception as e:
        print(f"  -> openpyxl unavailable: {e}")
        return None

    try:
        wb = load_workbook(BytesIO(data), data_only=True, read_only=True)
    except Exception as e:
        print(f"  -> workbook load failed deposits: {e}")
        return None

    ws = wb.active or wb[wb.sheetnames[0]]
    idx, row = get_latest_row(ws, max_check=getattr(ws, "max_row", 200) or 200)
    if row is None:
        return None

    vals = []
    for cell in row[3:10]:
        if isinstance(cell, (int, float)):
            v = float(cell)
            if 3.0 <= v <= 20.0:
                vals.append(v)

    if len(vals) < 2:
        return None
    return round(min(vals), 1), round(max(vals), 1)


def extract_latest_loans(data: bytes) -> tuple[float, float] | None:
    try:
        from openpyxl import load_workbook
    except Exception as e:
        print(f"  -> openpyxl unavailable: {e}")
        return None

    try:
        wb = load_workbook(BytesIO(data), data_only=True, read_only=True)
    except Exception as e:
        print(f"  -> workbook load failed loans: {e}")
        return None

    ws = wb.active or wb[wb.sheetnames[0]]
    idx, row = get_latest_row(ws, max_check=getattr(ws, "max_row", 200) or 200)
    if row is None:
        return None

    vals = []
    for cell in row[1:]:
        if isinstance(cell, (int, float)):
            v = float(cell)
            if 3.0 <= v <= 35.0:
                vals.append(v)

    if len(vals) < 2:
        return None
    return round(min(vals), 1), round(max(vals), 1)


def extract_latest_mortgage(data: bytes) -> tuple[float, float] | None:
    try:
        from openpyxl import load_workbook
    except Exception as e:
        print(f"  -> openpyxl unavailable: {e}")
        return None

    try:
        wb = load_workbook(BytesIO(data), data_only=True, read_only=True)
    except Exception as e:
        print(f"  -> workbook load failed mortgage: {e}")
        return None

    ws = wb.active or wb[wb.sheetnames[0]]
    idx, row = get_latest_row(ws, max_check=getattr(ws, "max_row", 200) or 200)
    if row is None:
        return None

    # Mortgage file has regional data, not time series.
    vals = []
    for cell in row[1:]:
        if isinstance(cell, (int, float)):
            v = float(cell)
            if 5.0 <= v <= 25.0:
                vals.append(v)

    if len(vals) < 2:
        return None
    return round(min(vals), 1), round(max(vals), 1)


def parse_gazprombank_deposits(html: str) -> tuple[float, float] | None:
    """Извлекает максимальную ставку по вкладу со страницы Газпромбанка."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        print("  -> beautifulsoup4 unavailable, skipping Gazprombank")
        return None

    try:
        soup = BeautifulSoup(html, "html.parser")
        text = soup.get_text(" ", strip=True)
    except Exception as e:
        print(f"  -> Gazprombank parse error: {e}")
        return None

    # Ищем паттерн "до X% годовых"
    rates = []
    for m in re.finditer(r"до\s+(\d+[.,]?\d*)\s*%\s*годовых", text, re.I):
        try:
            v = float(m.group(1).replace(",", "."))
            # Фильтруем нереалистичные ставки для рублёвых вкладов
            # (<5% — вероятно иностранная валюта, >20% — спецпродукты/социальные вклады)
            if 5.0 <= v <= 20.0:
                rates.append(v)
        except ValueError:
            pass

    if not rates:
        return None
    return round(min(rates), 1), round(max(rates), 1)


def parse_tbank_deposits(html: str) -> tuple[float, float] | None:
    """Извлекает максимальную ставку по вкладу со страницы Т-Банка."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        print("  -> beautifulsoup4 unavailable, skipping T-Bank")
        return None

    try:
        soup = BeautifulSoup(html, "html.parser")
        text = soup.get_text(" ", strip=True)
    except Exception as e:
        print(f"  -> T-Bank parse error: {e}")
        return None

    # Ищем паттерн "До X% годовых"
    rates = []
    for m in re.finditer(r"До\s+(\d+[.,]?\d*)\s*%\s*годовых", text, re.I):
        try:
            v = float(m.group(1).replace(",", "."))
            # Фильтруем нереалистичные ставки для рублёвых вкладов
            if 5.0 <= v <= 20.0:
                rates.append(v)
        except ValueError:
            pass

    if not rates:
        return None
    return round(min(rates), 1), round(max(rates), 1)


def parse_gazprombank_loans(html: str) -> tuple[float, float] | None:
    """Заглушка: парсинг ставок по кредитам с Газпромбанка (реализовать позже)."""
    return None


def parse_gazprombank_mortgage(html: str) -> tuple[float, float] | None:
    """Заглушка: парсинг ставок по ипотеке с Газпромбанка (реализовать позже)."""
    return None


def parse_tbank_loans(html: str) -> tuple[float, float] | None:
    """Заглушка: парсинг ставок по кредитам с Т-Банка (реализовать позже)."""
    return None


def parse_tbank_mortgage(html: str) -> tuple[float, float] | None:
    """Заглушка: парсинг ставок по ипотеке с Т-Банка (реализовать позже)."""
    return None


def fmt(n: float) -> str:
    return f"{n:.1f}".replace(".", ",")


def safe_range(rng: tuple[float, float] | None, fallback: tuple[float, float], label: str) -> tuple[float, float]:
    if rng:
        print(f"  -> {label}: {fmt(rng[0])}% – {fmt(rng[1])}%")
        return rng
    print(f"  -> {label}: fallback {fmt(fallback[0])}% – {fmt(fallback[1])}%")
    return fallback


def extract_sheet_date(ws):
    """Извлечь дату из ячеек XLSX. В файлах ЦБ дата часто указана в
    ячейке заголовка (A1 / первая строка), поэтому проверяем её в первую очередь.
    """
    try:
        # Проверяем ячейки заголовка в первую очередь
        for cell_ref in ("A1", "B1", "C1", "A2", "B2"):
            try:
                cell = ws[cell_ref]
                val = cell.value
                if val is None:
                    continue
                if isinstance(val, str):
                    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y.%m.%d", "%d.%m.%y"):
                        try:
                            return datetime.strptime(val.strip(), fmt).date()
                        except ValueError:
                            pass
                if isinstance(val, (int, float)) and 1 <= val <= 100000:
                    base = datetime(1899, 12, 30)
                    return (base + timedelta(days=val)).date()
                if hasattr(cell, "date") and callable(getattr(cell, "date", None)):
                    try:
                        return cell.date()
                    except Exception:
                        pass
            except Exception:
                continue

        # Общий перебор всех ячеек (запасной вариант)
        for row in ws.iter_rows(values_only=True):
            for cell in row:
                if cell is None:
                    continue
                if isinstance(cell, str):
                    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y.%m.%d", "%d.%m.%y"):
                        try:
                            return datetime.strptime(cell.strip(), fmt).date()
                        except ValueError:
                            pass
                    try:
                        val = float(cell)
                        if 1 <= val <= 100000:
                            base = datetime(1899, 12, 30)
                            return (base + timedelta(days=val)).date()
                    except (ValueError, OverflowError):
                        pass
                if hasattr(cell, "date") and callable(getattr(cell, "date", None)):
                    try:
                        return cell.date()
                    except Exception:
                        pass
                if hasattr(cell, "value") and cell.value is not None:
                    val = cell.value
                    if isinstance(val, str):
                        for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y.%m.%d", "%d.%m.%y"):
                            try:
                                return datetime.strptime(val.strip(), fmt).date()
                            except ValueError:
                                pass
                    try:
                        valf = float(val)
                        if 1 <= valf <= 100000:
                            base = datetime(1899, 12, 30)
                            return (base + timedelta(days=valf)).date()
                    except (ValueError, OverflowError):
                        pass
    except Exception:
        pass
    return None


def write_status(source: str, stale: bool = False, error: str | None = None):
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source": source,
        "debug_source": source,
        "stale": bool(stale),
        "error": error,
    }
    STATUS.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
    print(f"Updated {STATUS}")


def write_rates_json(deposits: tuple[float, float], mortgage: tuple[float, float], loans: tuple[float, float], source_label: str = "cbr_xlsx"):
    today_str = date.today().strftime("%d.%m.%Y")
    data = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "periods": {
            "6m": {
                "deposits": f"{fmt(deposits[0])}–{fmt(deposits[1])}%",
                "mortgage": f"{fmt(mortgage[0])}–{fmt(mortgage[1])}%",
                "loans": f"{fmt(loans[0])}–{fmt(loans[1])}%",
            },
            "1y": {
                "deposits": f"{fmt(deposits[0])}–{fmt(deposits[1])}%",
                "mortgage": f"{fmt(mortgage[0])}–{fmt(mortgage[1])}%",
                "loans": f"{fmt(loans[0])}–{fmt(loans[1])}%",
            },
            "3y": {
                "deposits": f"{fmt(deposits[0])}–{fmt(deposits[1])}%",
                "mortgage": f"{fmt(mortgage[0])}–{fmt(mortgage[1])}%",
                "loans": f"{fmt(loans[0])}–{fmt(loans[1])}%",
            },
        },
        "caption": f"Диапазоны — ориентир по открытым данным ЦБ и банков на {today_str}. Не является индивидуальной рекомендацией.",
        "debug_source": source_label,
    }
    RATES.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + chr(10), encoding="utf-8")
    print(f"Updated {RATES}")


def patch_index(on_date: str) -> bool:
    html = INDEX.read_text(encoding="utf-8")
    new_html, n = re.subn(
        r'(<h3>Ставки на )\d{2}\.\d{2}\.\d{4}( \(по открытым данным\)</h3>)',
        "\\g<1>" + on_date + "\\g<2>",
        html,
    )
    new_html2, n2 = re.subn(
        r'(на )\d{2}\.\d{2}\.\d{4}( в данных)',
        "\\g<1>" + on_date + "\\g<2>",
        new_html,
    )
    if n != 1:
        print(f"  -> patch_index failed: expected 1 substitution for h3, got {n}")
        return False
    if n2 != 1:
        print(f"  -> patch_index failed: expected 1 substitution for caption, got {n2}")
        return False
    INDEX.write_text(new_html2, encoding="utf-8")
    print(f"Patched {INDEX}")
    return True


def main() -> int:
    today_str = date.today().strftime("%d.%m.%Y")
    today = date.today()

    # === ШАГ 1: Основной источник — CBR XLSX (депозиты/кредиты/ипотека) ===
    deposits_bytes = None
    loans_bytes = None
    mortgage_bytes = None
    http_dates = []
    cbr_xlsx_ok = False

    for url, name in [(CBR_DEPOSITS, "deposits"), (CBR_LOANS, "loans"), (CBR_MORTGAGE, "mortgage")]:
        try:
            r = requests.get(url, headers=HEADERS, timeout=60)
            r.raise_for_status()
            content = r.content
            lm = r.headers.get("Last-Modified")
            if lm:
                try:
                    lm_date = datetime.strptime(lm, "%a, %d %b %Y %H:%M:%S %Z").date()
                    http_dates.append(lm_date)
                    print(f"  -> {name}: HTTP Last-Modified = {lm_date}")
                except Exception as e:
                    print(f"  -> {name}: failed to parse Last-Modified: {e}")
            if name == "deposits":
                deposits_bytes = content
            elif name == "loans":
                loans_bytes = content
            else:
                mortgage_bytes = content
        except Exception as e:
            print(f"  -> fetch failed {name}: {e}")

    cbr_xlsx_ok = deposits_bytes is not None or loans_bytes is not None or mortgage_bytes is not None

    deposits = safe_range(
        extract_latest_deposits(deposits_bytes) if deposits_bytes else None,
        (12.8, 14.5),
        "deposits",
    )
    loans = safe_range(
        extract_latest_loans(loans_bytes) if loans_bytes else None,
        (15.0, 25.0),
        "loans",
    )
    mortgage = safe_range(
        extract_latest_mortgage(mortgage_bytes) if mortgage_bytes else None,
        deposits,
        "mortgage",
    )

    # === ШАГ 2: Проверка свежести данных CBR XLSX ===========================
    source_label = "cbr_xlsx"
    all_dates = list(http_dates)
    sheet_dates_all = []

    cbr_xlsx_fresh = False
    if sheet_dates_all:
        max_sheet_date = max(sheet_dates_all)
        sheet_age = (today - max_sheet_date).days
        if sheet_age <= STALE_THRESHOLD_DAYS:
            cbr_xlsx_fresh = True
            print(f"  -> CBR XLSX данные свежие: {max_sheet_date} (возраст {sheet_age} дн.)")
        else:
            print(f"  -> CBR XLSX данные УСТАРЕЛИ: {max_sheet_date} (возраст {sheet_age} дн., порог {STALE_THRESHOLD_DAYS} дн.)")
    elif http_dates:
        max_http_date = max(http_dates)
        http_age = (today - max_http_date).days
        if http_age <= STALE_THRESHOLD_DAYS:
            cbr_xlsx_fresh = True
            print(f"  -> CBR XLSX HTTP-заголовок свежий: {max_http_date} (возраст {http_age} дн.)")
        else:
            print(f"  -> CBR XLSX HTTP-заголовок УСТАРЕЛ: {max_http_date} (возраст {http_age} дн., порог {STALE_THRESHOLD_DAYS} дн.)")

    # Если CBR XLSX устарел или недоступен — пробуем резервные источники (сайты банков)
    bank_deposits = None
    bank_loans = None
    bank_mortgage = None
    bank_source = None
    if not cbr_xlsx_fresh or not cbr_xlsx_ok:
        if not cbr_xlsx_ok:
            print("  -> CBR XLSX недоступен, пробуем банковские источники...")
        else:
            print("  -> CBR XLSX данные устарели, пробуем банковские источники...")

        # Резерв 1: Газпромбанк
        try:
            r = requests.get(GPB_DEPOSITS_URL, headers=HEADERS, timeout=30, verify=False)
            if r.status_code == 200:
                gpb_rates = parse_gazprombank_deposits(r.text)
                if gpb_rates:
                    print(f"  -> Газпромбанк: до {gpb_rates[1]}% годовых")
                    bank_deposits = gpb_rates
                    bank_source = "gazprombank"
        except Exception as e:
            print(f"  -> Газпромбанк fetch failed: {e}")

        # Резерв 2: Т-Банк
        try:
            r = requests.get(TBANK_DEPOSITS_URL, headers=HEADERS, timeout=30, verify=False)
            if r.status_code == 200:
                tbank_rates = parse_tbank_deposits(r.text)
                if tbank_rates:
                    print(f"  -> Т-Банк: до {tbank_rates[1]}% годовых")
                    if bank_deposits is None or tbank_rates[1] > bank_deposits[1]:
                        bank_deposits = tbank_rates
                        bank_source = "tbank"
                    elif bank_source != "gazprombank+tbank":
                        bank_source = "gazprombank+tbank"
        except Exception as e:
            print(f"  -> Т-Банк fetch failed: {e}")

    # Собираем даты из ячеек XLSX + HTTP Last-Modified
    for data in (deposits_bytes, loans_bytes, mortgage_bytes):
        if not data:
            continue
        try:
            from openpyxl import load_workbook
            wb = load_workbook(BytesIO(data), data_only=True, read_only=True)
            ws = wb.active or wb[wb.sheetnames[0]]
            d = extract_sheet_date(ws)
            if d:
                sheet_dates_all.append(d)
                print(f"  -> found sheet date: {d}")
        except Exception as e:
            print(f"  -> extract_sheet_date failed: {e}")

    all_dates = sheet_dates_all + all_dates

    stale = False
    stale_error = None

    if all_dates:
        max_date = max(all_dates)
        age_days = (today - max_date).days
        source = "cbr_xlsx"
        source_label = "cbr_xlsx"
        if age_days > STALE_THRESHOLD_DAYS:
            stale = True
            stale_error = f"max_date={max_date.isoformat()} age={age_days}d"
            print(f"  -> STALE: лучшая доступная дата {max_date}, возраст {age_days} дн.")

            # Если CBR устарел и есть банковские данные — используем их
            if bank_deposits and not cbr_xlsx_fresh:
                print(f"  -> Подменяем ставки по вкладам данными банков ({bank_source})")
                deposits = bank_deposits
            if bank_loans and not cbr_xlsx_fresh:
                print(f"  -> Подменяем ставки по кредитам данными банков ({bank_source})")
                loans = bank_loans
            if bank_mortgage and not cbr_xlsx_fresh:
                print(f"  -> Подменяем ставки по ипотеке данными банков ({bank_source})")
                mortgage = bank_mortgage
            source_label = f"{bank_source}_fallback"
            source = bank_source
        else:
            print(f"  -> FRESH: данные актуальны, дата {max_date}, возраст {age_days} дн.")
    else:
        stale = True
        stale_error = "no dates available from any source"
        print("  -> STALE: нет дат ни из одного источника")

        # Если вообще нет данных — пробуем банки как последний шанс
        if bank_deposits:
            print(f"  -> Используем данные банков ({bank_source}) как последний шанс")
            deposits = bank_deposits
        if bank_loans:
            loans = bank_loans
        if bank_mortgage:
            mortgage = bank_mortgage
        source_label = f"{bank_source}_fallback"
        source = bank_source

    # Обновляем rates.json и index.html всегда, даже если stale=true.
    # Статус stale=true только информирует, не блокирует.
    write_status(source, stale=stale, error=stale_error)
    write_rates_json(deposits, mortgage, loans, source_label=source_label)
    if not patch_index(today_str):
        return 1

    if stale:
        print(f"  -> STALE: данные устарели ({stale_error}), завершаем с ошибкой для видимости в Actions")
        return 1

    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
