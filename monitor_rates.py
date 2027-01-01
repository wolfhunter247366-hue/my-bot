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
        f"• USD: {MYFIN_URLS['USD']}",
        f"• EUR: {MYFIN_URLS['EUR']}",
        f"• RUB: {MYFIN_URLS['RUB']}",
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
                linestyle="--",
                label=str(fc.get("label", "Forecast")),
            )
            if "low" in fc and "high" in fc:
                low_val = float(fc["low"])
                high_val = float(fc["high"])
                ax.fill_between(
                    future_dates,
                    [values[-1], low_val],
                    [values[-1], high_val],
                    color="#facc15",
                    alpha=0.22,
                )

        ax.legend(loc="upper left", fontsize=8)
        ax.set_title(
            f"{code} (scale {info['scale']}) — {values[-1]:.4f} BYN ({sign}{delta:.4f}, {sign}{pct:.2f}%)",
            fontsize=10,
            loc="left",
        )
        ax.grid(True, linestyle="--", alpha=0.4)
        ax.xaxis.set_major_locator(mdates.MonthLocator(interval=2))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%m.%Y"))

    fig.suptitle(f"NBRB Exchange Rates — {DAYS_HISTORY} days", fontsize=12)
    fig.tight_layout(rect=[0, 0, 1, 0.96])

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150)
    plt.close(fig)
    buf.seek(0)
    return buf.read()


def build_range_chart_png(meta: dict, forecasts: dict) -> bytes:
    fig, ax = plt.subplots(figsize=(9.2, 4.2))
    fig.patch.set_facecolor("#ffffff")

    labels = []
    y_pos = []
    for idx, code in enumerate(TARGET_CODES):
        info = meta.get(code) or {}
        cur_id = info.get("cur_id")
        latest_rate = info.get("rate")
        if not cur_id or latest_rate is None:
            continue
        _, values = fetch_series(cur_id, DAYS_HISTORY)
        if not values:
            continue
        cur_val = float(latest_rate)
        low_365 = min(values)
        high_365 = max(values)

        y_pos.append(idx)
        labels.append(f"{code} (x{info.get('scale', 1)})")

        ax.hlines(
            idx,
            low_365,
            high_365,
            color="#94a3b8",
            linewidth=6,
            label="365d min–max" if idx == 0 else "",
        )
        ax.scatter(
            [cur_val],
            [idx],
            color="#2563eb",
            s=75,
            zorder=4,
            label="Current NBRB" if idx == 0 else "",
        )

        fc = forecasts.get(code)
        if isinstance(fc, dict) and "low" in fc and "high" in fc:
            fc_low = float(fc["low"])
            fc_high = float(fc["high"])
            ax.hlines(
                idx + 0.14,
                fc_low,
                fc_high,
                color="#eab308",
                linewidth=4,
                linestyles="--",
                label="Forecast corridor" if idx == 0 else "",
            )

    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels)
    ax.set_xlabel("BYN")
    ax.set_title("365-day Range vs Forecast Corridor (NBRB)")
    ax.grid(True, axis="x", linestyle="--", alpha=0.4)
    ax.legend(loc="best", fontsize=8)
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150)
    plt.close(fig)
    buf.seek(0)
    return buf.read()
def send_telegram_photo(token: str, chat_id: str, png_bytes: bytes, caption: str) -> None:
    boundary = "----WebKitFormBoundaryMonitorRates"
    body = bytearray()

    def add_field(name: str, value: str):
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8")
        )
        body.extend(value.encode("utf-8"))
        body.extend(b"\r\n")

    add_field("chat_id", chat_id)
    add_field("caption", caption)

    body.extend(f"--{boundary}\r\n".encode("utf-8"))
    body.extend(
        b'Content-Disposition: form-data; name="photo"; filename="rates.png"\r\n'
        b"Content-Type: image/png\r\n\r\n"
    )
    body.extend(png_bytes)
    body.extend(f"\r\n--{boundary}--\r\n".encode("utf-8"))

    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    req = urllib.request.Request(
        url,
        data=bytes(body),
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        result = json.loads(resp.read().decode("utf-8"))
        if not result.get("ok"):
            raise RuntimeError(f"Ошибка Telegram API: {result}")


def save_state(meta: dict) -> None:
    try:
        state = {}
        if os.path.exists(STATE_PATH):
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    state = loaded
        history = state.get("nbrb_history")
        if not isinstance(history, dict):
            history = {}
        day_key = dt.date.today().isoformat()
        history[day_key] = {
            code: info.get("rate")
            for code, info in meta.items()
            if isinstance(info, dict) and info.get("rate") is not None
        }
        state["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        state["nbrb_history"] = dict(sorted(history.items())[-365:])
        tmp = f"{STATE_PATH}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, STATE_PATH)
    except Exception as exc:
        print(f"[WARN] Не удалось обновить {STATE_PATH}: {exc}", file=sys.stderr)


def main() -> int:
    token = os.environ.get("BOT_TOKEN", "").strip()
    chat_id = os.environ.get("CHAT_ID", "").strip()
    include_range = os.environ.get("INCLUDE_RANGE_CHART", "false").strip().lower() == "true"
    if not token or not chat_id:
        print("Не заданы BOT_TOKEN или CHAT_ID", file=sys.stderr)
        return 1

    caption, meta = get_latest_info()
    forecasts = load_forecasts()
    print(caption)

    png_bytes = build_chart_png(meta, forecasts)
    send_telegram_photo(token, chat_id, png_bytes, caption[:1024])

    if include_range:
        try:
            range_png = build_range_chart_png(meta, forecasts)
            send_telegram_photo(token, chat_id, range_png, "Годовой коридор НБ РБ vs прогноз")
        except Exception as exc:
            print(f"[WARN] Не удалось отправить вторую диаграмму: {exc}", file=sys.stderr)

    save_state(meta)
    print("Годовой график и ссылки отправлены в Telegram.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
