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
