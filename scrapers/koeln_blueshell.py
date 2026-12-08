from concurrent.futures import ThreadPoolExecutor, as_completed
import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
import requests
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

PROGRAMM_URL = "https://www.blue-shell.de/programm"
SITEMAP_URLS = [
    "https://www.blue-shell.de/event-pages-sitemap.xml",
    "https://www.blue-shell.de/sitemap.xml",
]
MAX_WORKERS = 8


def _collect_event_urls(session):
    urls = set()

    for sm_url in SITEMAP_URLS:
        try:
            r = session.get(sm_url, headers=HEADERS, timeout=8)
            if r.status_code != 200:
                continue
            for loc in re.findall(r"<loc>(https?://[^<]+)</loc>", r.text, flags=re.IGNORECASE):
                clean = loc.split("#")[0].split("?")[0].rstrip("/")
                if "blue-shell.de/events/" in clean:
                    slug = clean.split("/events/")[-1]
                    if slug and "/" not in slug:
                        urls.add(clean)
            if urls:
                break
        except Exception:
            continue

    if not urls:
        soup = fetch_soup(PROGRAMM_URL)
        if soup:
            for a in soup.find_all("a", href=True):
                clean = urljoin(PROGRAMM_URL, a["href"]).split("#")[0].split("?")[0].rstrip("/")
                if "blue-shell.de/events/" in clean:
                    slug = clean.split("/events/")[-1]
                    if slug and "/" not in slug:
                        urls.add(clean)

    return sorted(urls)


def _fetch_event_detail(session, url):
    try:
        r = session.get(url, headers=HEADERS, timeout=6)
        r.raise_for_status()
        r.encoding = "utf-8"
        raw_html = r.text
        sub_soup = BeautifulSoup(raw_html, "html.parser")
    except Exception:
        return None

    full_text = clean_main_text(sub_soup)
    ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)

    h1 = sub_soup.find("h1") or sub_soup.find("h2")
    raw_title = ld_title or (h1.get_text(" ", strip=True) if h1 else "")
    title = re.sub(r"\s+", " ", raw_title).strip()
    if not title or len(title) < 2:
        return None

    iso_m = re.search(r'"startDate"\s*:\s*"(\d{4}-\d{2}-\d{2})', raw_html)
    iso_date = iso_m.group(1) if iso_m else ""

    date = ld_date or iso_date or extract_date(full_text) or extract_date(url)
    if not is_valid_event_date(date):
        return None

    time_str = ld_time or extract_time(full_text)
    matched, hits = check_match(f"{title}\n{full_text}")
    if not matched:
        return None

    return {
        "date": date,
        "time": time_str,
        "title": title,
        "venue": "Blue Shell",
        "city": "Köln",
        "tags": ", ".join(hits[:4]),
        "source": "blue-shell.de",
        "_hits_preview": ", ".join(hits[:3]),
    }


def scrape():
    log(f"\n=== BLUE SHELL KÖLN ({PROGRAMM_URL}) ===")
    results = []

    with requests.Session() as session:
        event_urls = _collect_event_urls(session)
        log(f"Gefundene Event-Seiten (Blue Shell Sitemap): {len(event_urls)}")
        if not event_urls:
            return []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = [
                executor.submit(_fetch_event_detail, session, url)
                for url in event_urls
            ]
            for future in as_completed(futures):
                item = future.result()
                if item:
                    preview = item.pop("_hits_preview", "")
                    log(f"  [Blue Shell] {item['date']} | {item['title']} -> TREFFER ({preview})")
                    results.append(item)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
