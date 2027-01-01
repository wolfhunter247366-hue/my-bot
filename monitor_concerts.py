import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

STATE_PATH = "concerts_state.json"
ARTISTS_PATH = "artists.json"

CATALOG_URLS = [
    "https://ticketpro.by/ru/bilety-na-koncert",
    "https://bezkassira.by/",
]

ARTIST_PATTERNS = {
    "Ханна": [r"\bханна\b", r"\bhanna\b"],
    "Мот": [r"\bмот\b", r"\bmot\b", r"koncert-mota", r"\bmota\b"],
    "Мари Краймбрери": [r"мари\s*краймбрери", r"\bкраймбрери\b", r"krajmbreri", r"kraimbreri"],
    "ANNA ASTI": [r"anna\s*asti", r"анна\s*асти", r"anna-asti"],
    "МакSим": [r"макsим", r"\bмаксим\b", r"\bmaksim\b", r"\bmaxim\b"],
}

TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
    "yclid",
}


def load_json(path: str, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: str, data) -> None:
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp_path, path)


def normalize_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url.strip())
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = re.sub(r"/+$", "", parsed.path) or "/"
    query_pairs = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in TRACKING_PARAMS
    ]
    query = urllib.parse.urlencode(sorted(query_pairs))
    return urllib.parse.urlunsplit((scheme, netloc, path, query, ""))


def fetch_html(url: str, timeout: int = 20, retries: int = 2) -> tuple[int, str]:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
    }
    last_status = 0
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", errors="ignore")
                return resp.status, body
        except urllib.error.HTTPError as exc:
            last_status = exc.code
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
            print(f"[WARN] HTTP {exc.code} при запросе {url}")
            return exc.code, ""
        except Exception as exc:
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
            print(f"[WARN] Ошибка запроса {url}: {exc}")
            return 0, ""
    return last_status, ""


def extract_links_from_html(base_url: str, raw_html: str) -> list[tuple[str, str]]:
    results = []
    seen = set()
    for match in re.finditer(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', raw_html, re.S | re.I):
        href = html.unescape(match.group(1)).strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        full_url = normalize_url(urllib.parse.urljoin(base_url, href))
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
    path = urllib.parse.urlsplit(url).path.lower().strip("/")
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
    def discover_artist_links(artists_data: dict) -> tuple[dict[str, list[str]], dict[str, int]]:
    found: dict[str, list[str]] = {}
    statuses: dict[str, int] = {}
    all_links: list[tuple[str, str]] = []

    for cat_url in CATALOG_URLS:
        status, raw = fetch_html(cat_url)
        statuses[cat_url] = status
        print(f"[INFO] Проверка каталога {cat_url} -> статус {status}")
        if 200 <= status < 400 and raw:
            all_links.extend(extract_links_from_html(cat_url, raw))

    print(f"[INFO] Всего собрано уникальных ссылок: {len(all_links)}")

    for item in artists_data.get("artists", []):
        if not isinstance(item, dict):
            continue
        name = item.get("name", "")
        if not name:
            continue
        patterns = ARTIST_PATTERNS.get(name) or [re.escape(name.lower())]
        compiled = [re.compile(p, re.I) for p in patterns]
        matched = []
        seen_urls = set()

        for url, text in all_links:
            if not is_event_link(url):
                continue
            haystack = f"{text.lower()} {urllib.parse.unquote(url).lower()}"
            if any(rx.search(haystack) for rx in compiled):
                if url not in seen_urls:
                    seen_urls.add(url)
                    matched.append(url)
        if matched:
            found[name] = matched[:5]
    return found, statuses


def build_snapshot(artists_data: dict, discovered: dict[str, list[str]]) -> dict:
    snapshot = {}
    for item in artists_data.get("artists", []):
        if not isinstance(item, dict):
            continue
        name = item.get("name", "Без имени")
        sources = item.get("sources") or []
        primary_url = normalize_url(sources[0]) if sources else ""
        snapshot[name] = {
            "status": item.get("status"),
            "date": item.get("date"),
            "time": item.get("time"),
            "venue": item.get("venue"),
            "price_byn": item.get("price_byn"),
            "primary_url": primary_url,
            "discovered_links": discovered.get(name, []),
        }
    return snapshot


def detect_changes(prev: dict, curr: dict) -> list[str]:
    alerts = []
    for name, cur in curr.items():
        old = prev.get(name, {})

        old_links = {normalize_url(u) for u in (old.get("discovered_links") or [])}
        new_links = [u for u in (cur.get("discovered_links") or []) if normalize_url(u) not in old_links]
        for url in new_links:
            label = "Ticketpro" if "ticketpro.by" in url else "BezKassira"
            alerts.append(
                f"🆕 <b>{html.escape(name)}</b> — новая ссылка на {label}: "
                f'<a href="{html.escape(url)}">открыть страницу</a>'
            )

        if old and (old.get("status") != cur.get("status") or old.get("date") != cur.get("date")):
            if cur.get("status") == "announced" and cur.get("date"):
                venue = html.escape(str(cur.get("venue") or ""))
                url = html.escape(str(cur.get("primary_url") or ""))
                link = f' — <a href="{url}">{venue}</a>' if (venue and url) else (f" — {venue}" if venue else "")
                alerts.append(
                    f"🎟 <b>{html.escape(name)}</b>: обновление даты → <b>{html.escape(str(cur.get('date')))}</b>{link}"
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
        best_url = auto_links[0] if auto_links else (normalize_url(sources[0]) if sources else "")

        venue_label = html.escape(str(venue)) if venue else ""
        if venue and best_url:
            venue_part = f', <a href="{html.escape(best_url)}">{venue_label}</a>'
        elif venue:
            venue_part = f", {venue_label}"
        else:
            venue_part = ""

        if status == "announced" and date:
            dt_part = html.escape(f"{date} {time_str}".strip() if time_str else str(date))
            price_part = f" ({price[0]}–{price[1]} BYN)" if isinstance(price, list) and len(price) == 2 else ""
            lines.append(f"• {name}: {dt_part}{venue_part}{price_part}")
        elif status == "check_schedule":
            venue
                        venue_txt = (
                f' (<a href="{html.escape(best_url)}">{venue_label}</a>)'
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


def split_message(text: str, limit: int = 4000) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks = []
    current = ""
    for line in text.splitlines(keepends=True):
        if len(current) + len(line) > limit:
            if current:
                chunks.append(current.rstrip())
            current = line
        else:
            current += line
    if current:
        chunks.append(current.rstrip())
    return chunks


def send_telegram_message(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for part in split_message(text):
        payload = urllib.parse.urlencode(
            {
                "chat_id": chat_id,
                "text": part,
                "parse_mode": "HTML",
                "disable_web_page_preview": "true",
            }
        ).encode("utf-8")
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
    state = load_json(STATE_PATH, {"updated_at": None, "artists": {}, "last_health_alert": None})
    prev_snapshot = state.get("artists", {})

    discovered, statuses = discover_artist_links(artists_data)
    curr_snapshot = build_snapshot(artists_data, discovered)
    alerts = detect_changes(prev_snapshot, curr_snapshot)

    city = artists_data.get("city", "Минск")
    now_dt = dt.datetime.now(dt.timezone.utc)
    now_iso = now_dt.isoformat(timespec="seconds")

    all_failed = bool(statuses) and all(code < 200 or code >= 400 for code in statuses.values())
    last_health_alert = state.get("last_health_alert")
    health_cooldown_ok = True
    if last_health_alert:
        try:
            prev_dt = dt.datetime.fromisoformat(last_health_alert)
            health_cooldown_ok = (now_dt - prev_dt).total_seconds() >= 86400
        except ValueError:
            health_cooldown_ok = True

    if alerts:
        msg = f"Обнаружены изменения по концертам ({html.escape(city)}):\n" + "\n".join(alerts)
        send_telegram_message(token, chat_id, msg)
        print("Отправлено уведомление о новых ссылках/изменениях.")
    elif force_notify or not prev_snapshot:
        msg = format_full_digest(city, artists_data, discovered)
        send_telegram_message(token, chat_id, msg)
        print("Отправлена базовая сводка.")
    elif all_failed and health_cooldown_ok:
        details = ", ".join(f"{urllib.parse.urlsplit(u).netloc}: {c}" for u, c in statuses.items())
        send_telegram_message(
            token,
            chat_id,
            f"⚠️ Мониторинг концертов: каталоги временно недоступны ({html.escape(details)}).",
        )
        last_health_alert = now_iso
        print("Отправлен тех-алерт о недоступности каталогов.")
    else:
        print("Новых ссылок и изменений не обнаружено.")

    save_json(
        STATE_PATH,
        {
            "updated_at": now_iso,
            "last_health_alert": last_health_alert,
            "artists": curr_snapshot,
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
