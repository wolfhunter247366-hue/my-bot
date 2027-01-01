import datetime as dt
import io
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import matplotlib.dates as mdates
import matplotlib.pyplot as plt

LATEST_URL = "https://api.nbrb.by/exrates/rates?periodicity=0"
DYNAMICS_URL = "https://api.nbrb.by/exrates/rates/dynamics/{cur_id}"
TARGET_CODES = ("USD", "EUR", "RUB")
DAYS_HISTORY = 365
STATE_PATH = "rates_state.json"

MYFIN_URLS = {
    "USD": "https://myfin.by/currency/usd",
    "EUR": "https://myfin.by/currency/eur",
    "RUB": "https://myfin.by/currency/rub",
}


def fetch_json(url: str, timeout: int = 30, retries: int = 4):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (GitHubActionsMonitor/1.0)",
            "Accept": "application/json",
        },
    )
    last_exc = None
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(2 * attempt)
    raise last_exc


def load_forecasts(path: str = "forecasts.json") -> dict:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        print(f"Предупреждение: не удалось прочитать {path}: {exc}", file=sys.stderr)
        return {}


def get_latest_info():
    data = fetch_json(LATEST_URL)
    if not isinstance(data, list) or not data:
        raise ValueError("Неожиданный или пустой ответ API НБ РБ")

    sample_date = ""
    if isinstance(data[0], dict) and data[0].get("Date"):
        sample_date = str(data[0]["Date"])[:10]

    by_code = {
        item.get("Cur_Abbreviation"): item
        for item in data
        if isinstance(item, dict)
    }

    lines = [f"Курсы НБ РБ ({sample_date or 'сегодня'}):"]
    meta = {}
    for code in TARGET_CODES:
        item = by_code.get(code)
        if not item:
            lines.append(f"• {code}: нет данных")
            continue
        scale = item.get("Cur_Scale", 1)
        rate = item.get("Cur_OfficialRate")
        name = item.get("Cur_Name", code)
        cur_id = item.get("Cur_ID")
        meta[code] = {"scale": scale, "rate": rate, "name": name, "cur_id": cur_id}
        lines.append(f"• {code} ({scale} {name}): {rate} BYN")

    lines.extend([
        "",
        "Банки Минска (Myfin):",
        "• USD: https://myfin.by/currency/usd",
        "• EUR: https://myfin.by/currency/eur",
        "• RUB: https://myfin.by/currency/rub",
    ])
    return "\n".join(lines), meta


def fetch_series(cur_id: int, days: int = DAYS_HISTORY):
    end_date = dt.date.today()
    start_date = end_date - dt.timedelta(days=days)
    query = urllib.parse.urlencode(
        {
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat(),
        }
    )
    url = f"{DYNAMICS_URL.format(cur_id=cur_id)}?{query}"
    rows = fetch_json(url)
    dates, values = [], []
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            raw_date = str(row.get("Date", ""))[:10]
            val = row.get("Cur_OfficialRate")
            if raw_date and val is not None:
                dates.append(dt.date.fromisoformat(raw_date))
                values.append(float(val))
    return dates, values


def build_chart_png(meta: dict, forecasts: dict) -> bytes:
    fig, axes = plt.subplots(len(TARGET_CODES), 1, figsize=(9.5, 8.6), sharex=False)
    fig.patch.set_facecolor("#ffffff")

    for ax, code in zip(axes, TARGET_CODES):
        info = meta.get(code)
        if not info or not info.get("cur_id"):
            ax.set_title(f"{code}: no data")
            continue

        dates, values = fetch_series(info["cur_id"], DAYS_HISTORY)
        if not dates:
            ax.set_title(f"{code}: no history")
            continue

        latest_rate = info.get("rate")
        if latest_rate is not None:
            latest_val = float(latest_rate)
            today_date = dt.date.today()
            if dates[-1] < today_date:
                dates.append(today_date)
                values.append(latest_val)
            else:
                values[-1] = latest_val

        delta = values[-1] - values[0] if len(values) > 1 else 0.0
        pct = (delta / values[0] * 100.0) if values[0] else 0.0
        sign = "+" if delta > 0 else ""

        ax.plot(dates, values, linewidth=2, label="NBRB official")

        fc = forecasts.get(code)
        if isinstance(fc, dict) and "consensus" in fc:
            last_date = dates[-1]
            horizon = int(fc.get("horizon_days", 365))
            future_dates = [last_date, last_date + dt.timedelta(days=horizon)]
            consensus = float(fc["consensus"])
            ax.plot(
                future_dates,
                [values[-1], consensus],
                color="#eab308",
                alpha=0.9,
                linewidth=2.2,
