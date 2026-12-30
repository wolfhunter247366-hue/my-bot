import json
import os
import sys
import time
import urllib.error
import urllib.request

API_URL = "https://api.nbrb.by/exrates/rates?periodicity=0"
TARGET_CODES = ("USD", "EUR", "RUB")


def fetch_json(url: str, timeout: int = 20, retries: int = 3):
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


def get_rates_message() -> str:
    data = fetch_json(API_URL)
    if not isinstance(data, list) or not data:
        raise ValueError("Неожиданный или пустой ответ API НБ РБ")

    sample_date = ""
    if isinstance(data[0], dict) and data[0].get("Date"):
        sample_date = str(data[0]["Date"])[:10]

    by_code = {
        item.get("Cur_Abbreviation"): item
        for item in data
        if isinstance(item
