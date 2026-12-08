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
URL = "https://www.konzertsuche.de/koeln/blue-shell"
REQUEST_DELAY = (1.5, 2.3)

PREFILTER_SKIP = (
    "lachmuschel", "comedy", "poetry-slam", "poetry slam", "kabarett",
    "karneval", "schlager", "hip-hop", "hiphop", "rap", "funk", "jazz",
    "brass", "reggae", "afrobeat", "k-pop", "kpop",
)

_SESSION = requests.Session()
_SESSION.headers.update(HEADERS)

_MONTH_MAP = {
    "januar": "01", "jan": "01",
    "februar": "02", "feb": "02",
    "maerz": "03", "märz": "03",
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


def _get_soup(url, timeout=12, retries=2):
    for attempt in range(retries + 1):
        time.sleep(random.uniform(*REQUEST_DELAY))
        try:
            r = _SESSION.get(url, timeout=timeout)
            if r.status_code == 429:
                wait = int(r.headers.get("Retry-After", 25))
                log(f"  [Blue Shell] 429 Rate-Limit bei {url} – pausiere {wait}s...")
                time.sleep(wait)
                continue
            if not r.ok:
                log(f"  [Blue Shell] HTTP {r.status_code} bei {url}")
                return None
            r.encoding = "utf-8"
            return BeautifulSoup(r.text, "html.parser")
        except Exception as e:
            log(f"  [Blue Shell Fehler] {url}: {e}")
            if attempt < retries:
                time.sleep(3)
    return None


def _date_from_slug(url, ref_year=2026):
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


def _collect_candidates(soup):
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
        blob = f"{preview} {full}".lower()
        if any(bad in blob for bad in STRICT_BLACKLIST) or any(skip in blob for skip in PREFILTER_SKIP):
            continue
        candidates.append((full, preview))
    return candidates


def _parse_detail(url, preview):
    soup = _get_soup(url, timeout=12)
    if not soup:
        return None

    json_title, json_date, json_time = extract_json_ld_meta(soup)
    info_box = soup.find(attrs={"data-placement": "event-info"})
    info_text = " ".join(info_box.get_text(" ", strip=True).split()) if info_box else ""
    main_text = clean_main_text(soup)

    date_str = (
        json_date
        if is_valid_event_date(json_date)
        else (extract_date(info_text or main_text) or _date_from_slug(url))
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
    h1_text = " ".join(h1.get_text(" ", strip=True).split()) if h1 else (json_title or preview)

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

    return {
        "date": date_str,
        "time": time_str,
        "title": title[:160],
        "venue": "Blue Shell",
        "city": "Köln",
        "tags": ", ".join(dict.fromkeys(hits))[:120],
        "source": "konzertsuche.de",
        "url": url,
    }


def scrape():
    log("\n=== BLUE SHELL KÖLN (konzertsuche.de) ===")
    soup = _get_soup(URL, timeout=12)
    if not soup:
        return []

    candidates = _collect_candidates(soup)
    # Whitelist-/Keyword-Treffer aus dem Linktitel zuerst prüfen
    candidates.sort(key=lambda item: 0 if check_match(item[1])[0] else 1)
    log(f"  [Blue Shell] {len(candidates)} Konzerte auf konzertsuche.de gefunden, prüfe...")

    results = []
    seen = set()
    for k_url, preview in candidates:
        ev = _parse_detail(k_url, preview)
        if not ev:
            continue
        key = (ev["date"], ev["title"].lower())
        if key in seen:
            continue
        seen.add(key)
        log(f"  [Blue Shell] {ev['date']} | {ev['title']} -> TREFFER ({ev['tags']})")
        results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
