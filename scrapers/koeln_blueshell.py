from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import html
import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
import requests
from common import (
    HEADERS,
    NOW,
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

MONTHS_MAP = {
    "januar": 1, "january": 1, "jan": 1,
    "februar": 2, "february": 2, "feb": 2,
    "märz": 3, "maerz": 3, "march": 3, "mär": 3, "mrz": 3, "mar": 3,
    "april": 4, "apr": 4,
    "mai": 5, "may": 5,
    "juni": 6, "june": 6, "jun": 6,
    "juli": 7, "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9,
    "oktober": 10, "october": 10, "okt": 10, "oct": 10,
    "november": 11, "nov": 11,
    "dezember": 12, "december": 12, "dez": 12, "dec": 12,
}


def _extract_wix_embedded_text(soup):
    chunks = []
    for script in soup.find_all("script"):
        sid = (script.get("id") or "").lower()
        stype = (script.get("type") or "").lower()
        if "wix-warmup-data" in sid or "ld+json" in stype:
            raw = script.string or script.get_text() or ""
            if raw:
                # JSON-Escapes und HTML-Tags aus dem eingebetteten Text bereinigen
                unescaped = html.unescape(raw.replace("\\n", " ").replace("\\/", "/"))
                cleaned = re.sub(r"<[^>]+>", " ", unescaped)
                chunks.append(cleaned)
    return "\n".join(chunks)


def _extract_wix_date_and_time(soup, text, meta_text, raw_html):
    for t in soup.find_all("time"):
        dt_attr = (t.get("datetime") or "").strip()
        m_iso = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[T\s](\d{2}:\d{2}))?", dt_attr)
        if m_iso:
            return m_iso.group(1), (m_iso.group(2) or "")

    combined = f"{text}\n{meta_text}"
    d = extract_date(combined)
    if d:
        return d, ""

    for pat in (
        r'"startDate"\s*:\s*"(\d{4}-\d{2}-\d{2})(?:T(\d{2}:\d{2}))?',
        r'"start"\s*:\s*"(\d{4}-\d{2}-\d{2})(?:T(\d{2}:\d{2}))?',
        r'"date"\s*:\s*"(\d{4}-\d{2}-\d{2})',
        r'"formattedDate"\s*:\s*"([^"]+)"',
    ):
        m = re.search(pat, raw_html)
        if m:
            val = m.group(1)
            if re.match(r"^\d{4}-\d{2}-\d{2}$", val):
                tm = m.group(2) if m.lastindex and m.lastindex >= 2 and m.group(2) else ""
                return val, tm
            parsed = extract_date(val)
            if parsed:
                return parsed, ""

    month_pat = "|".join(MONTHS_MAP.keys())
    low = combined.lower()

    m1 = re.search(rf"\b(\d{{1,2}})\.?\s+({month_pat})\.?,?\s*(20\d{{2}})?\b", low)
    if m1:
        day = int(m1.group(1))
        month = MONTHS_MAP[m1.group(2)]
        year = int(m1.group(3)) if m1.group(3) else (NOW.year + (1 if month < NOW.month - 1 else 0))
        try:
            return datetime(year, month, day).strftime("%Y-%m-%d"), ""
        except ValueError:
            pass

    m2 = re.search(rf"\b({month_pat})\.?\s+(\d{{1,2}}),?\s*(20\d{{2}})?\b", low)
    if m2:
        month = MONTHS_MAP[m2.group(1)]
        day = int(m2.group(2))
        year = int(m2.group(3)) if m2.group(3) else (NOW.year + (1 if month < NOW.month - 1 else 0))
        try:
            return datetime(year, month, day).strftime("%Y-%m-%d"), ""
        except ValueError:
            pass

    return "", ""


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

    wix_embedded = _extract_wix_embedded_text(sub_soup)
    full_text = clean_main_text(sub_soup)
    meta_parts = [
        (m.get("content") or "").strip()
        for m in sub_soup.find_all("meta")
        if m.get("content")
    ]
    meta_text = "\n".join(meta_parts)

    ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)

    h1 = sub_soup.find("h1") or sub_soup.find("h2")
    raw_title = ld_title or (h1.get_text(" ", strip=True) if h1 else "")
    title = re.sub(r"\s+", " ", raw_title).strip()
    if not title or len(title) < 2:
        return None

    searchable = f"{title}\n{full_text}\n{meta_text}\n{wix_embedded}"
    matched, hits = check_match(searchable)
    if not matched:
        return None

    wix_date, wix_time = _extract_wix_date_and_time(sub_soup, searchable, meta_text, raw_html)
    date = ld_date or wix_date
    if not is_valid_event_date(date):
        return None

    time_str = ld_time or wix_time or extract_time(searchable)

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
        log(f"Gefundene Event-Seiten (Blue Shell): {len(event_urls)}")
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
