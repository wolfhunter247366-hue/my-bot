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
        print(f"Предупреждение: не удалось прочитать {path}: {exc}", file=sys.stderr
