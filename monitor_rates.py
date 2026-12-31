import json
import os
import sys
import time
import urllib.error
import urllib.parse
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
        if isinstance(item, dict)
    }

    lines = [f"Курсы НБ РБ ({sample_date or 'сегодня'}):"]
    for code in TARGET_CODES:
        item = by_code.get(code)
        if not item:
            lines.append(f"• {code}: нет данных")
            continue
        scale = item.get("Cur_Scale", 1)
        rate = item.get("Cur_OfficialRate")
        name = item.get("Cur_Name", code)
        lines.append(f"• {code} ({scale} {name}): {rate} BYN")

    return "\n".join(lines)


def send_telegram_message(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urllib.parse.urlencode(
        {
            "chat_id": chat_id,
            "text": text,
        }
    ).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode("utf-8"))
        if not body.get("ok"):
            raise RuntimeError(f"Ошибка Telegram API: {body}")


def main() -> int:
    token = os.environ.get("BOT_TOKEN", "").strip()
    chat_id = os.environ.get("CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Не заданы BOT_TOKEN или CHAT_ID", file=sys.stderr)
        return 1

    message = get_rates_message()
    print(message)
    send_telegram_message(token, chat_id, message)
    print("Сообщение отправлено в Telegram.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
