from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
import requests
from common import (
    HEADERS,
    NOW,
    check_match,
    extract_date,
    extract_time,
    fetch_soup,
    is_valid_event_date,
    log,
)

BASE_URLS = [
    "https://www.sonic-ballroom.de/index.php/konzerte",
    "https://www.sonic-ballroom.de/index.php/parties",
]
MAX_PAGES_PER_SECTION = 4
MAX_WORKERS = 4

MONTHS_DE = {
    "januar": 1, "jan": 1,
    "februar": 2, "feb": 2,
    "märz": 3, "maerz": 3, "mär": 3, "mrz": 3,
    "april": 4, "apr": 4,
    "mai": 5,
    "juni": 6, "jun": 6,
    "juli": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10,
    "november": 11, "nov": 11,
    "dezember": 12, "dez": 12,
}


def _extract_sonic_date(text):
    """Findet DD.MM.YYYY, 'HEUTE' oder deutsche Daten ohne Jahr wie 'Donnerstag, 10. Dezember'."""
    d = extract_date(text)
    if d and is_valid_event_date(d):
        return d

    if re.search(r"\bHEUTE\b", text):
        today_str = NOW.strftime("%Y-%m-%d")
        if is_valid_event_date(today_str):
            return today_str

    month_pat = "|".join(MONTHS_DE.keys())
    m = re.search(
        rf"\b(?:(?:Mo|Di|Mi|Do|Fr|Sa|So)\w*,?\s*)?(\d{{1,2}})\.\s+({month_pat})\b(?:\s+(20\d{{2}}))?",
        text,
        flags=re.IGNORECASE,
    )
    if not m:
        return ""

    day = int(m.group(1))
    month = MONTHS_DE[m.group(2).lower()]
    if m.group(3):
        year = int(m.group(3))
    else:
        year = NOW.year
        # Wenn der Monat mehr als 2 Monate vor dem aktuellen Monat liegt, gehört er zum nächsten Jahr
        if month < NOW.month - 2:
            year += 1

    try:
        candidate = datetime(year, month, day).strftime("%Y-%m-%d")
        return candidate if is_valid_event_date(candidate) else ""
    except ValueError:
        return ""


def _extract_sonic_time(text):
    t = extract_time(text)
    if t and t != "--:--":
        return t

    m = re.search(
        r"(?:Beginn|Einlass)\s*:\s*(\d{1,2})(?:[.:](\d{2}))?\s*(?:h|uhr)?",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2)) if m.group(2) else 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return f"{hour:02d}:{minute:02d}"

    return "--:--"


def _clean_title(raw_title):
    t = raw_title.replace("\ufffd", "")
    t = re.sub(
        r"^(?:HEUTE|(?:Mo|Di|Mi|Do|Fr|Sa|So)\w*,?\s*\d{1,2}\.\s*[A-Za-zäöüÄÖÜ]+)\s*[-–—:|]?\s*",
        "",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"\s+", " ", t).strip(" -–—|:")
    return t


def _collect_pagination_urls(soup, base_url):
    pages = [base_url]
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith("#") or href.lower().startswith("javascript"):
            continue
        full = urljoin(base_url, href)
        if full.startswith(base_url) and full not in pages:
            pages.append(full)
        if len(pages) >= MAX_PAGES_PER_SECTION:
            break
    return pages[:MAX_PAGES_PER_SECTION]


def _parse_sonic_soup(soup):
    events = []
    seen = set()

    # Einzelne Event-Blöcke über Datumsmarker / Überschriften / Artikel greifen
    candidates = soup.find_all(["article", "div", "tr", "li", "p", "h2", "h3", "h4"])
    for el in candidates:
        # Größere Container mit mehreren verschachtelten Datums-Blöcken überspringen
        block_text = " ".join(el.get_text(" ", strip=True).split())
        if len(block_text) < 10 or len(block_text) > 3000:
            continue

        date = _extract_sonic_date(block_text)
        if not date:
            continue

        # Falls es ein reiner Datumskopf ist, nachfolgende Geschwister-Elemente mit einsammeln
        context_parts = [block_text]
        sib = el.find_next_sibling()
        steps = 0
        while sib and steps < 6:
            sib_text = " ".join(sib.get_text(" ", strip=True).split())
            if sib_text and _extract_sonic_date(sib_text) and len(sib_text) < 90:
                break
            if sib_text:
                context_parts.append(sib_text)
            sib = sib.find_next_sibling()
            steps += 1

        full_event_text = "\n".join(context_parts)

        # Titel aus Überschrift oder erster Zeile nach dem Datum extrahieren
        heading = el.find(["h1", "h2", "h3", "h4", "strong", "b", "a"])
        raw_title = heading.get_text(" ", strip=True) if heading else ""
        title = _clean_title(raw_title)

        if not title or len(title) < 2 or _extract_sonic_date(title) == date:
            lines = [ln.strip() for ln in full_event_text.splitlines() if ln.strip()]
            for ln in lines:
                cleaned_ln = _clean_title(ln)
                if (
                    cleaned_ln
                    and len(cleaned_ln) >= 3
                    and not _extract_sonic_date(cleaned_ln)
                    and not re.match(r"^(einlass|beginn|eintritt|links)\b", cleaned_ln, re.I)
                ):
                    title = cleaned_ln[:140]
                    break

        if not title or len(title) < 2:
            continue

        if any(w in title.lower() for w in ("fällt aus", "abgesagt", "cancelled")):
            continue

        matched, hits = check_match(f"{title}\n{full_event_text}")
        if not matched:
            continue

        filtered_hits = [h for h in hits if h.lower() != "noise"]
        if not filtered_hits:
            continue

        key = (date, title.lower())
        if key in seen:
            continue
        seen.add(key)

        time_str = _extract_sonic_time(full_event_text)
        events.append({
            "date": date,
            "time": time_str,
            "title": title,
            "venue": "Sonic Ballroom",
            "city": "Köln",
            "tags": ", ".join(filtered_hits[:4]),
            "source": "sonic-ballroom.de",
        })

    return events


def _fetch_page(session, url):
    try:
        r = session.get(url, headers=HEADERS, timeout=10)
        r.raise_for_status()
        r.encoding = "utf-8"
        return BeautifulSoup(r.text, "html.parser")
    except Exception:
        return fetch_soup(url, timeout=10)


def scrape():
    log("\n=== SONIC BALLROOM KÖLN ===")
    results = []
    seen = set()

    with requests.Session() as session:
        page_urls = []
        for base in BASE_URLS:
            first_soup = _fetch_page(session, base)
            if not first_soup:
                continue
            for p_url in _collect_pagination_urls(first_soup, base):
                if p_url not in page_urls:
                    page_urls.append(p_url)

        if not page_urls:
            return []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = [executor.submit(_fetch_page, session, u) for u in page_urls]
            for fut in as_completed(futures):
                soup = fut.result()
                if not soup:
                    continue
                for item in _parse_sonic_soup(soup):
                    key = (item["date"], item["title"].lower())
                    if key not in seen:
                        seen.add(key)
                        log(f"  [Sonic Ballroom] {item['date']} | {item['title']} -> TREFFER ({item['tags']})")
                        results.append(item)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
