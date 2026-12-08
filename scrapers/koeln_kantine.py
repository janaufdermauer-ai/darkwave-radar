from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import re
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from common import (
    HEADERS,
    check_match,
    clean_main_text,
    extract_date,
    extract_json_ld_meta,
    extract_time,
    fetch_soup,
    is_valid_event_date,
    log,
)

BASE_URL = "https://www.konzertsuche.de"
URLS = [
    ("https://www.konzertsuche.de/koeln/die-kantine", "Die Kantine"),
    ("https://www.konzertsuche.de/koeln/yard-club", "Yard Club (Kantine)"),
]
MAX_WORKERS = 5

_MONTH_MAP = {
    "januar": "01", "jan": "01",
    "februar": "02", "feb": "02",
    "maerz": "03", "märz": "03", "maer": "03", "mär": "03",
    "april": "04", "apr": "04",
    "mai": "05",
    "juni": "06", "jun": "06",
    "juli": "07", "jul": "07",
    "august": "08", "aug": "08",
    "september": "09", "sep": "09", "sept": "09",
    "oktober": "10", "okt": "10",
    "november": "11", "nov": "11",
    "dezember": "12", "dez": "12",
}

_SLUG_DATE_RE = re.compile(r"-(\d{1,2})-([a-zäöüß]+)(?:-(\d{4}))?$", re.I)


def _date_from_konzert_slug(url, ref_year=2026):
    slug = url.rstrip("/").rsplit("/", 1)[-1].lower()
    m = _SLUG_DATE_RE.search(slug)
    if not m:
        return ""
    day = int(m.group(1))
    month = _MONTH_MAP.get(m.group(2))
    if not month or not (1 <= day <= 31):
        return ""
    year = int(m.group(3)) if m.group(3) else ref_year
    # Wenn z. B. im Dezember ein "15-januar"-Slug ohne Jahr auftaucht, ins Folgejahr schieben
    candidate = f"{year}-{month}-{day:02d}"
    if not is_valid_event_date(candidate) and not m.group(3):
        candidate = f"{year + 1}-{month}-{day:02d}"
    return candidate if is_valid_event_date(candidate) else ""


def _collect_konzert_links(soup):
    links = []
    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "/konzert/" not in href:
            continue
        full = urljoin(BASE_URL, href).split("#")[0].split("?")[0].rstrip("/")
        if full not in seen:
            seen.add(full)
            links.append(full)
    return links


def _parse_konzert_detail(url, default_venue):
    soup = fetch_soup(url, timeout=10)
    if not soup:
        return None

    json_title, json_date, json_time = extract_json_ld_meta(soup)
    main_text = clean_main_text(soup)

    date_str = (
        json_date
        if is_valid_event_date(json_date)
        else (extract_date(main_text) or _date_from_konzert_slug(url))
    )
    if not is_valid_event_date(date_str):
        return None

    h1 = soup.find("h1")
    title = json_title or (" ".join(h1.get_text(" ", strip=True).split()) if h1 else "")
    if not title or any(w in title.lower() for w in ("abgesagt", "fällt aus", "cancelled", "verlegt")):
        return None

    searchable = f"{title}\n{main_text}"
    matched, hits = check_match(searchable)
    if not matched:
        return None

    time_str = json_time if (json_time and json_time != "--:--") else extract_time(main_text)
    venue = "Yard Club (Kantine)" if "yard club" in main_text.lower() else default_venue
    tags_str = ", ".join(dict.fromkeys(hits))[:120]

    return {
        "date": date_str,
        "time": time_str,
        "title": title[:160],
        "venue": venue,
        "city": "Köln",
        "tags": tags_str,
        "source": "konzertsuche.de",
        "url": url,
    }


def scrape():
    log("\n=== KANTINE / YARD CLUB KÖLN (konzertsuche.de) ===")
    all_targets = []
    seen_urls = set()

    for page_url, venue_name in URLS:
        soup = fetch_soup(page_url, timeout=12)
        if not soup:
            continue
        for k_url in _collect_konzert_links(soup):
            if k_url not in seen_urls:
                seen_urls.add(k_url)
                all_targets.append((k_url, venue_name))

    if not all_targets:
        log("  [Kantine] Keine /konzert/-Links gefunden.")
        return []

    log(f"  [Kantine] {len(all_targets)} Konzert-Seiten gefunden, prüfe Details...")
    results = []
    seen = set()

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = [ex.submit(_parse_konzert_detail, u, v) for u, v in all_targets]
        for fut in as_completed(futures):
            ev = fut.result()
            if not ev:
                continue
            key = (ev["date"], ev["title"].lower())
            if key in seen:
                continue
            seen.add(key)
            log(f"  [Kantine] {ev['date']} | {ev['title']} ({ev['venue']}) -> TREFFER ({ev['tags']})")
            results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
