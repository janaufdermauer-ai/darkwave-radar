from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import re
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from common import (
    HEADERS,
    check_match,
    classify_event_type,
    clean_main_text,
    extract_date,
    extract_json_ld_meta,
    extract_time,
    fetch_soup,
    is_valid_event_date,
    log,
)

BASE_URL = "https://tsunami-club.de/"
MAX_WORKERS = 6


def _date_from_slug(url):
    """Extrahiert YYMMDD aus URLs wie https://tsunami-club.de/90s-kid-lite/261209/ -> '2026-12-09'."""
    m = re.search(r"/(\d{2})(\d{2})(\d{2})/?$", url)
    if not m:
        return ""
    yy, mm, dd = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return datetime(2000 + yy, mm, dd).strftime("%Y-%m-%d")
    except ValueError:
        return ""


def _collect_event_urls(soup):
    urls = []
    seen = set()

    for a in soup.find_all("a", href=True):
        full = urljoin(BASE_URL, a["href"]).split("#")[0].split("?")[0]
        if not full.startswith(BASE_URL):
            continue
        if not full.endswith("/"):
            full += "/"

        slug_date = _date_from_slug(full)
        if not slug_date:
            continue
        if not is_valid_event_date(slug_date):
            continue
        if full in seen:
            continue

        seen.add(full)
        urls.append((full, slug_date))

    return urls


def _fetch_event_detail(session, url, slug_date):
    try:
        r = session.get(url, headers=HEADERS, timeout=8)
        r.raise_for_status()
        r.encoding = "utf-8"
        sub_soup = BeautifulSoup(r.text, "html.parser")
    except Exception:
        return None

    full_text = clean_main_text(sub_soup)
    meta_text = "\n".join(
        (m.get("content") or "").strip()
        for m in sub_soup.find_all("meta")
        if m.content
    )
    ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)

    h1 = sub_soup.find("h1") or sub_soup.find("h2")
    raw_title = ld_title or (h1.get_text(" ", strip=True) if h1 else "")
    title = re.sub(r"\s+", " ", raw_title).strip()
    if not title or len(title) < 2:
        return None

    if any(w in title.lower() for w in ("fällt aus", "abgesagt", "cancelled")):
        return None

    date = slug_date or ld_date or extract_date(full_text)
    if not is_valid_event_date(date):
        return None

    searchable = f"{title}\n{full_text}\n{meta_text}"
    matched, hits = check_match(searchable, title=title)
    if not matched:
        return None

    filtered_hits = [h for h in hits if h.lower() != "noise"]
    if not filtered_hits:
        return None

    time_str = ld_time if (ld_time and ld_time != "--:--") else extract_time(searchable)
    ev_type = classify_event_type(title, text=full_text, tags=filtered_hits, source="tsunami-club.de")

    return {
        "date": date,
        "time": time_str,
        "title": title,
        "venue": "Tsunami Club",
        "city": "Köln",
        "type": ev_type,
        "tags": ", ".join(filtered_hits[:4]),
        "source": "tsunami-club.de",
        "url": url,
        "_hits_preview": ", ".join(filtered_hits[:3]),
    }


def scrape():
    log(f"\n=== TSUNAMI CLUB KÖLN ({BASE_URL}) ===")
    soup = fetch_soup(BASE_URL, timeout=10)
    if not soup:
        return []

    event_links = _collect_event_urls(soup)
    log(f"Gefundene gültige Event-Seiten (Tsunami Club): {len(event_links)}")
    if not event_links:
        return []

    results = []
    with requests.Session() as session:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = [
                executor.submit(_fetch_event_detail, session, url, slug_date)
                for url, slug_date in event_links
            ]
            for future in as_completed(futures):
                item = future.result()
                if item:
                    preview = item.pop("_hits_preview", "")
                    log(f"  [Tsunami Club] {item['date']} | {item['title']} -> TREFFER ({preview})")
                    results.append(item)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
