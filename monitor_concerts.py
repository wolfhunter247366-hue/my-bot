import datetime as dt
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

STATE_PATH = "concerts_state.json"
ARTISTS_PATH = "artists.json"

# Каталоги билетных операторов для автопоиска новых концертов
CATALOG_URLS = [
    "https://ticketpro.by/ru/bilety-na-koncert",
    "https://bezkassira.by/afisha/koncerty/",
    "https://bezkassira.by/",
]

# Варианты написания имён артистов для более точного поиска в ссылках и заголовках
ARTIST_KEYWORDS = {
    "Ханна": ["ханна", "hanna"],
    "Мот": [" мот ", "мот ", " мот", "mot ", "koncert-mota", "mota"],
    "Мари Краймбрери": ["мари краймбрери", "краймбрери", "krajmbreri", "kraimbreri"],
    "ANNA ASTI": ["anna asti", "анна асти", "anna-asti"],
    "МакSим": ["макsим", "максим", "maksim", "maxim"],
}


def load_json(path: str, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: str, data) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def fetch_html(url: str, timeout: int = 20) -> tuple[int, str]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="ignore")
    except urllib.error.HTTPError as exc:
        print(f"[WARN] HTTP {exc.code} при запросе {url}")
        return exc.code, ""
    except Exception as exc:
        print(f"[WARN] Ошибка запроса {url}: {exc}")
        return 0, ""


def extract_links_from_html(base_url: str, raw_html: str) -> list[tuple[str, str]]:
    """Возвращает список (absolute_url, anchor_text)."""
    results = []
    seen = set()
    for match in re.finditer(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', raw_html, re.S | re.I):
        href = html.unescape(match.group(1)).strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        full_url = urllib.parse.urljoin(base_url, href)
        if full_url in seen:
            continue
        if "ticketpro.by" not in full_url and "bezkassira.by" not in full_url:
            continue
        text = re.sub(r"<[^>]+>", " ", match.group(2))
        text = re.sub(r"\s+", " ", html.unescape(text)).strip()
        seen.add(full_url)
        results.append((full_url, text))
    return results


def is_event_link(url: str) -> bool:
    """Фильтруем общие разделы, оставляя ссылки, похожие на конкретные события/артистов."""
    path = urllib.parse.urlparse(url).path.lower().strip("/")
    if not path:
        return False
    ignore_paths = {
        "ru",
        "ru/bilety-na-koncert",
        "afisha",
        "afisha/koncerty",
        "events",
        "koncerty",
    }
    return path not in ignore_paths


def discover_artist_links(artists_data: dict) -> dict[str, list[str]]:
    """Ищет новые ссылки на Ticketpro и BezKassira по именам артистов."""
    found: dict[str, list[str]] = {}
    all_links: list[tuple[str, str]] = []

    for cat_url in CATALOG_URLS:
        status, raw = fetch_html(cat_url)
        print(f"[INFO] Проверка каталога {cat_url} -> статус {status}")
        if 200 <= status < 400 and raw:
            all_links.extend(extract_links_from_html(cat_url, raw))

    print(f"[INFO] Всего собрано ссылок: {len(all_links)}")

    for item in artists_data.get("artists", []):
        if not isinstance(item, dict):
            continue
        name = item.get("name", "")
        if not name:
            continue
        keywords = ARTIST_KEYWORDS.get(name, [name.lower()])
        matched = []
        seen_urls = set()

        for url, text in all_links:
            if not is_event_link(url):
                continue
            haystack = f" {text.lower()} {url.lower()} "
            if any(kw in haystack for kw in keywords):
                if url not in seen_urls:
                    seen_urls.add(url)
                    matched.append(url)
        if matched:
            found[name] = matched[:5]
    return found


def build_snapshot(artists_data: dict, discovered: dict[str, list[str]]) -> dict:
    snapshot = {}
    for item in artists_data.get("artists", []):
        if not isinstance(item, dict):
            continue
        name = item.get("name", "Без имени")
        sources = item.get("sources") or []
        snapshot[name] = {
            "status": item.get("status"),
            "date": item.get("date"),
            "time": item.get("time"),
            "venue": item.get("venue"),
            "price_byn": item.get("price_byn"),
            "primary_url": sources[0] if sources else "",
            "discovered_links": discovered.get(name, []),
        }
    return snapshot


def detect_changes(prev: dict, curr: dict) -> list[str]:
    alerts = []
    for name, cur in curr.items():
        old = prev.get(name, {})

        # 1. Новые ссылки, найденные автопоиском на Ticketpro / BezKassira
        old_links = set(old.get("discovered_links") or [])
        new_links = [u for u in (cur.get("discovered_links") or []) if u not in old_links]
        for url in new_links:
            label = "Ticketpro" if "ticketpro.by" in url else "BezKassira"
            alerts.append(
                f"🆕 <b>{html.escape(name)}</b> — найдена новая ссылка на {label}: "
                f'<a href="{html.escape(url)}">открыть страницу</a>'
            )

        # 2. Ручные обновления статуса или даты в artists.json
        if old and (old.get("status") != cur.get("status") or old.get("date") != cur.get("date")):
            if cur.get("status") == "announced" and cur.get("date"):
                venue = html.escape(str(cur.get("venue") or ""))
                url = html.escape(str(cur.get("primary_url") or ""))
                link = f' — <a href="{url}">{venue}</a>' if (venue and url) else (f" — {venue}" if venue else "")
                alerts.append(
                    f"🎟 <b>{html.escape(name)}</b>: обновление даты → <b>{cur.get('date')}</b>{link}"
                )
    return alerts


def format_full_digest(city: str, artists_data: dict, discovered: dict[str, list[str]]) -> str:
    lines = [f"Концерты и билеты ({html.escape(city)}):"]
    for item in artists_data.get("artists", []):
        if not isinstance(item, dict):
            continue
        name = html.escape(str(item.get("name", "Без имени")))
        status = item.get("status", "unknown")
        date = item.get("date")
        time_str = item.get("time")
        venue = item.get("venue")
        price = item.get("price_byn")
        sources = item.get("sources") or []
        auto_links = discovered.get(item.get("name", ""), [])
        best_url = auto_links[0] if auto_links else (sources[0] if sources else "")

        venue_label = html.escape(str(venue)) if venue else ""
        if venue and best_url:
            venue_part = f', <a href="{html.escape(str(best_url))}">{venue_label}</a>'
        elif venue:
            venue_part = f", {venue_label}"
        else:
            venue_part = ""

        if status == "announced" and date:
            dt_part = html.escape(f"{date} {time_str}".strip() if time_str else str(date))
            price_part = f" ({price[0]}–{price[1]} BYN)" if isinstance(price, list) and len(price) == 2 else ""
            lines.append(f"• {name}: {dt_part}{venue_part}{price_part}")
        elif status == "check_schedule":
            venue_txt = (
                f' (<a href="{html.escape(str(best_url))}">{venue_label}</a>)'
                if (venue and best_url)
                else (f" ({venue_label})" if venue else "")
            )
            lines.append(f"• {name}: уточнить дату на площадке{venue_txt}")
        else:
            if auto_links:
                lines.append(f'• {name}: <a href="{html.escape(auto_links[0])}">проверить билеты</a>')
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
    force_notify = os.environ.get("FORCE_NOTIFY", "false").lower() == "true"
    if not token or not chat_id:
        print("Не заданы BOT_TOKEN или CHAT_ID", file=sys.stderr)
        return 1

    artists_data = load_json(ARTISTS_PATH, {"city": "Минск", "artists": []})
    state = load_json(STATE_PATH, {"updated_at": None, "artists": {}})
    prev_snapshot = state.get("artists", {})

    discovered = discover_artist_links(artists_data)
    curr_snapshot = build_snapshot(artists_data, discovered)
    alerts = detect_changes(prev_snapshot, curr_snapshot)

    city = artists_data.get("city", "Минск")
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

    if alerts:
        msg = f"Обнаружены изменения по концертам ({html.escape(city)}):\n" + "\n".join(alerts)
        send_telegram_message(token, chat_id, msg)
        print("Отправлено уведомление о новых ссылках/изменениях.")
    elif force_notify or not prev_snapshot:
        msg = format_full_digest(city, artists_data, discovered)
        send_telegram_message(token, chat_id, msg)
        print("Отправлена базовая сводка.")
    else:
        print("Новых ссылок и изменений не обнаружено.")

    save_json(STATE_PATH, {"updated_at": now_iso, "artists": curr_snapshot})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
