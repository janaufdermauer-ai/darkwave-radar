from concurrent.futures import ThreadPoolExecutor, as_completed
import re
from urllib.parse import urljoin
from common import (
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
    candidate = f"{year}-{month}-{day:02d}"
    if not is_valid_event_date(candidate) and not m.group(3):
        candidate = f"{year + 1}-{month}-{day:02d}"
    return candidate if is_valid_event_date(candidate) else ""


def _collect_konzert_links(soup):
    links = []
    seen = set()
    main = soup.find("main") or soup

    for a in main.find_all("a", href=True):
        if a.find_parent(attrs={"data-placement": ["event-recommend", "event-history"]}):
            continue
        href = a["href"].strip()
        if "/konzert/" not in href:
            continue
        full = urljoin(BASE_URL, href).split("#")[0].split("?")[0].rstrip("/")
        if full not in seen:
            seen.add(full)
            links.append(full)
    return links


def _extract_city(info_text, url, default_city):
    combined = f"{info_text} {url}".lower()
    for city_name, needles in (
        ("Köln", ("köln", "koeln")),
        ("Bonn", ("bonn",)),
        ("Düsseldorf", ("düsseldorf", "duesseldorf")),
        ("Oberhausen", ("oberhausen",)),
        ("Bochum", ("bochum",)),
        ("Dortmund", ("dortmund",)),
        ("Essen", ("essen",)),
        ("Münster", ("münster", "muenster")),
        ("Wuppertal", ("wuppertal",)),
        ("Aachen", ("aachen",)),
    ):
        if any(n in combined for n in needles):
            return city_name
    return default_city


def _parse_konzert_detail(url, default_venue, default_city):
    soup = fetch_soup(url, timeout=10)
    if not soup:
        return None

    json_title, json_date, json_time = extract_json_ld_meta(soup)
    info_box = soup.find(attrs={"data-placement": "event-info"})
    info_text = " ".join(info_box.get_text(" ", strip=True).split()) if info_box else ""
    main_text = clean_main_text(soup)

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
    h1_text = " ".join(h1.get_text(" ", strip=True).split()) if h1 else json_title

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
    city = _extract_city(info_text, url, default_city)
    tags_str = ", ".join(dict.fromkeys(hits))[:120]

    return {
        "date": date_str,
        "time": time_str,
        "title": title[:160],
        "venue": venue,
        "city": city,
        "tags": tags_str,
        "source": "konzertsuche.de",
        "url": url,
    }


def scrape_konzertsuche_targets(targets, header_title, prefix="KS", max_workers=5):
    """
    targets: Liste aus (page_url, default_venue, default_city)
    """
    log(f"\n=== {header_title} (konzertsuche.de) ===")
    all_targets = []
    seen_urls = set()

    for page_url, venue_name, city_name in targets:
        soup = fetch_soup(page_url, timeout=12)
        if not soup:
            continue
        for k_url in _collect_konzert_links(soup):
            if k_url not in seen_urls:
                seen_urls.add(k_url)
                all_targets.append((k_url, venue_name, city_name))

    if not all_targets:
        log(f"  [{prefix}] Keine /konzert/-Links gefunden.")
        return []

    log(f"  [{prefix}] {len(all_targets)} Konzert-Seiten gefunden, prüfe Details...")
    results = []
    seen = set()

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = [ex.submit(_parse_konzert_detail, u, v, c) for u, v, c in all_targets]
        for fut in as_completed(futures):
            ev = fut.result()
            if not ev:
                continue
            key = (ev["date"], ev["title"].lower())
            if key in seen:
                continue
            seen.add(key)
            log(f"  [{prefix}] {ev['date']} | {ev['title']} ({ev['venue']}, {ev['city']}) -> TREFFER ({ev['tags']})")
            results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
