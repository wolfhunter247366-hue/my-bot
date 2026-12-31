import html
import json
import os
import sys
import urllib.parse
import urllib.request


def load_artists(path: str = "artists.json") -> dict:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("Некорректный формат artists.json")
    return data


def format_message(data: dict) -> str:
    city = html.escape(str(data.get("city", "Минск")))
    artists = data.get("artists", [])
    lines = [f"Концерты и билеты ({city}):"]

    for item in artists:
        if not isinstance(item, dict):
            continue
        name = html.escape(str(item.get("name", "Без имени")))
        status = item.get("status", "unknown")
        date = item.get("date")
        time_str = item.get("time")
        venue = item.get("venue")
        price = item.get("price_byn")
        sources = item.get("sources") or []
        first_url = sources[0] if isinstance(sources, list) and sources else ""

        venue_label = html.escape(str(venue)) if venue else ""
        if venue and first_url:
            venue_part = f', <a href="{html.escape(str(first_url))}">{venue_label}</a>'
        elif venue:
            venue_part = f", {venue_label}"
        else:
            venue_part = ""

        if status == "announced" and date:
            dt_part = f"{date} {time_str}".strip() if time_str else str(date)
            dt_part = html.escape(dt_part)
            price_part = ""
            if isinstance(price, list) and len(price) == 2:
                price_part = f" ({price[0]}–{price[1]} BYN)"
            lines.append(f"• {name}: {dt_part}{venue_part}{price_part}")
        elif status == "check_schedule":
            if venue and first_url:
                venue_txt = f' (<a href="{html.escape(str(first_url))}">{venue_label}</a>)'
            elif venue:
                venue_txt = f" ({venue_label})"
            else:
                venue_txt = ""
            lines.append(f"• {name}: уточнить дату на площадке{venue_txt}")
        else:
            lines.append(f"• {name}: подтверждённых дат на 2027 год нет")

    return "\n".join(lines)


def send_telegram_message(token: str, chat_id: str, text: str) -> None:
    payload = urllib.parse.urlencode(
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    req = urllib.request.Request(url, data=payload, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        result = json.loads(resp.read().decode("utf-8"))
        if not result.get("ok"):
            raise RuntimeError(f"Ошибка Telegram API: {result}")


def main() -> int:
    token = os.environ.get("BOT_TOKEN", "").strip()
    chat_id = os.environ.get("CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Не заданы BOT_TOKEN или CHAT_ID", file=sys.stderr)
        return 1

    data = load_artists()
    text = format_message(data)
    print(text)
    send_telegram_message(token, chat_id, text)
    print("Уведомление по концертам отправлено.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
