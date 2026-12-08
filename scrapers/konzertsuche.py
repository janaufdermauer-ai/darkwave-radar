import json
from pathlib import Path
import random
import re
import time
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from common import (
    HEADERS,
    STRICT_BLACKLIST,
    check_match,
    clean_main_text,
    extract_date,
    extract_json_ld_meta,
    extract_time,
    is_valid_event_date,
    log,
)

BASE_URL = "https://www.konzertsuche.de"
REQUEST_DELAY = (1.8, 2.6)
MAX_NEW_PER_RUN = 35
CACHE_PATH = Path("cache/konzertsuche_checked.json")
CACHE_TTL_SECONDS = 5 * 86400  # 5 Tage Cache-Gültigkeit

TARGETS = [
    ("https://www.konzertsuche.de/koeln/die-kantine", "Die Kantine", "Köln"),
    ("https://www.konzertsuche.de/koeln/yard-club", "Yard Club (Kantine)", "Köln"),
    ("https://www.konzertsuche.de/koeln/stadtgarten", "Stadtgarten", "Köln"),
    ("https://www.konzertsuche.de/koeln/club-bahnhof-ehrenfeld", "Club Bahnhof Ehrenfeld", "Köln"),
]

PREFILTER_SKIP = (
    "soul-weekender", "soul weekender", "funk", "hip-hop", "hiphop", "rap",
    "brass", "jazz", "comedy", "poetry-slam", "poetry slam", "kabarett",
    "karneval", "schlager", "reggea", "reggae", "afrobeat", "k-pop", "kpop",
)

_SESSION = requests.Session()
_SESSION.headers.update(HEADERS)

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


def _load_cache():
    if not CACHE_PATH.exists():
        return {}
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        now = time.time()
        return {
            k: v for k, v in data.items()
            if isinstance(v, dict) and (now - v.get("ts", 0)) < CACHE_TTL_SECONDS
        }
    except Exception:
        return {}


def _save_cache(cache):
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        log(f"  [Konzertsuche Cache-Warnung] {e}")


def _polite_get_soup(url, timeout=12, retries=2):
    for attempt in range(retries + 1):
        time.sleep(random.uniform(*REQUEST_DELAY))
        try:
            r = _SESSION.get(url, timeout=timeout)
            if r.status_code == 429:
                wait = int(r.headers.get("Retry-After", 25))
                log(f"  [Konzertsuche] 429 Rate-Limit bei {url} – pausiere {wait}s...")
                time.sleep(wait)
                continue
            if not r.ok:
                log(f"  [Konzertsuche] HTTP {r.status_code} bei {url}")
                return None
            r.encoding = "utf-8"
            return BeautifulSoup(r.text, "html.parser")
        except Exception as e:
            log(f"  [Konzertsuche Fehler] {url}: {e}")
            if attempt < retries:
                time.sleep(3)
    return None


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
    candidate = f"{year}-{month}-{day:02d}"
    if not is_valid_event_date(candidate) and not m.group(3):
        candidate = f"{year + 1}-{month}-{day:02d}"
    return candidate if is_valid_event_date(candidate) else ""


def _collect_konzert_candidates(soup):
    candidates = []
    seen = set()
    main = soup.find("main") or soup

    for a in main.find_all("a", href=True):
        if a.find_parent(attrs={"data-placement": ["event-recommend", "event-history", "sold-out-timeline"]}):
            continue
        href = a["href"].strip()
        if "/konzert/" not in href:
            continue
        full = urljoin(BASE_URL, href).split("#")[0].split("?")[0].rstrip("/")
        if full in seen:
            continue
        seen.add(full)
        preview = " ".join(a.get_text(" ", strip=True).split())
        candidates.append((full, preview))
    return candidates


def _is_obviously_irrelevant(preview_text, url):
    blob = f"{preview_text} {url}".lower()
    if any(bad in blob for bad in STRICT_BLACKLIST):
        return True
    return any(skip in blob for skip in PREFILTER_SKIP)


def _parse_konzert_detail(url, preview_text, default_venue, default_city):
    soup = _polite_get_soup(url, timeout=12)
    if not soup:
        return "ERROR"

    json_title, json_date, json_time = extract_json_ld_meta(soup)
    info_box = soup.find(attrs={"data-placement": "event-info"})
    info_text = " ".join(info_box.get_text(" ", strip=True).split()) if info_box else ""
    main_text = clean_main_text(soup)

    if info_text and default_city.lower() not in info_text.lower() and "koeln" not in info_text.lower():
        return None

    date_str = (
        json_date
        if is_valid_event_date(json_date)
        else (extract_date(info_text or main_text) or _date_from_konzert_slug(url))
    )
    if not is_valid_event_date(date_str):
        return None

    artists_box = soup.find(attrs={"data-placement": "event-artists"})
    artists = []
    if artists_box:
        for a in artists_box.select('a[href^="/kuenstler/"]'):
            name = " ".join(a.get_text(" ", strip=True).split())
            if name and name not in artists:
                artists.append(name)

    h1 = soup.select_one("h1.page-title") or soup.find("h1")
    h1_text = " ".join(h1.get_text(" ", strip=True).split()) if h1 else (json_title or preview_text)

    if artists and h1_text and artists[0].lower() not in h1_text.lower():
        title = f"{', '.join(artists)} – {h1_text}"
    else:
        title = ", ".join(artists) or h1_text

    if not title or any(w in title.lower() for w in ("abgesagt", "fällt aus", "cancelled", "verlegt")):
        return None

    desc_box = soup.find(attrs={"data-placement": "event-description"})
    desc_text = " ".join(desc_box.get_text(" ", strip=True).split()) if desc_box else ""

    searchable = f"{title}\n{info_text}\n{desc_text}\n{main_text}"
    matched, hits = check_match(searchable)
    if not matched:
        return None

    time_str = json_time if (json_time and json_time != "--:--") else extract_time(info_text or main_text)
    venue = "Yard Club (Kantine)" if "yard club" in f"{info_text}\n{url}".lower() else default_venue
    tags_str = ", ".join(dict.fromkeys(hits))[:120]

    return {
        "date": date_str,
        "time": time_str,
        "title": title[:160],
        "venue": venue,
        "city": default_city,
        "tags": tags_str,
        "source": "konzertsuche.de",
        "url": url,
    }


def scrape():
    log("\n=== KONZERTSUCHE.DE (Köln Venues) ===")
    cache = _load_cache()
    per_venue = []
    seen_urls = set()

    for page_url, venue_name, city_name in TARGETS:
        soup = _polite_get_soup(page_url, timeout=12)
        if not soup:
            continue
        venue_items = []
        for k_url, preview in _collect_konzert_candidates(soup):
            if k_url in seen_urls:
                continue
            seen_urls.add(k_url)
            if _is_obviously_irrelevant(preview, k_url):
                continue
            venue_items.append((k_url, preview, venue_name, city_name))
        per_venue.append(venue_items)

    # Round-Robin: abwechselnd aus jeder Venue nehmen (Kantine, Yard Club, Stadtgarten, CBE)
    all_targets = []
    max_len = max((len(v) for v in per_venue), default=0)
    for i in range(max_len):
        for v in per_venue:
            if i < len(v):
                all_targets.append(v[i])

    if not all_targets:
        log("  [Konzertsuche] Keine /konzert/-Links gefunden.")
        return []

    results = []
    seen = set()
    to_fetch = []

    for k_url, preview, venue_name, city_name in all_targets:
        cached = cache.get(k_url)
        if cached:
            ev = cached.get("event")
            if ev and is_valid_event_date(ev.get("date", "")):
                key = (ev["date"], ev["title"].lower())
                if key not in seen:
                    seen.add(key)
                    results.append(ev)
            continue
        to_fetch.append((k_url, preview, venue_name, city_name))

    # Potenzielle Whitelist-/Keyword-Treffer aus dem Linktitel zuerst prüfen
    to_fetch.sort(key=lambda item: 0 if check_match(item[1])[0] else 1)

    batch = to_fetch[:MAX_NEW_PER_RUN]
    log(
        f"  [Konzertsuche] {len(all_targets)} Links | {len(results)} aus Cache | "
        f"prüfe {len(batch)} von {len(to_fetch)} neuen..."
    )

    consecutive_errors = 0
    for k_url, preview, venue_name, city_name in batch:
        ev = _parse_konzert_detail(k_url, preview, venue_name, city_name)
        if ev == "ERROR":
            consecutive_errors += 1
            if consecutive_errors >= 3:
                log("  [Konzertsuche] Mehrfach 429 – beende Batch sauber, Rest folgt im nächsten Lauf.")
                break
            continue

        consecutive_errors = 0
        cache[k_url] = {"ts": time.time(), "event": ev}
        _save_cache(cache)

        if not ev:
            continue

        key = (ev["date"], ev["title"].lower())
        if key in seen:
            continue
        seen.add(key)
        log(f"  [Konzertsuche] {ev['date']} | {ev['title']} ({ev['venue']}) -> TREFFER ({ev['tags']})")
        results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
