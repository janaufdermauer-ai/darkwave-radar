import re
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from common import (
    HEADERS,
    check_match,
    extract_date,
    extract_time,
    is_valid_event_date,
    log,
)

URL = "https://www.blue-shell.de/programm"

_MONTHS = {
    "jan": "01", "januar": "01",
    "feb": "02", "februar": "02",
    "mär": "03", "maerz": "03", "märz": "03",
    "apr": "04", "april": "04",
    "mai": "05",
    "jun": "06", "juni": "06",
    "jul": "07", "juli": "07",
    "aug": "08", "august": "08",
    "sep": "09", "sept": "09", "september": "09",
    "okt": "10", "oktober": "10",
    "nov": "11", "november": "11",
    "dez": "12", "dezember": "12",
}

_WIX_DATE_RE = re.compile(
    r"(\d{1,2})\.\s*([A-Za-zäöüÄÖÜ]+)\.?\s*(20\d{2})(?:,\s*(\d{1,2}:\d{2}))?",
    re.I,
)
_PREVIEW_LINE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.\s+(.+)$")


def _parse_wix_date_parts(raw_text, fallback_year=2026):
    m = _WIX_DATE_RE.search(raw_text)
    if m:
        day = int(m.group(1))
        month = _MONTHS.get(m.group(2).lower().rstrip("."))
        year = int(m.group(3))
        if month and 1 <= day <= 31:
            date_str = f"{year}-{month}-{day:02d}"
            if is_valid_event_date(date_str):
                return date_str, (m.group(4) or extract_time(raw_text))

    iso = extract_date(raw_text)
    if is_valid_event_date(iso):
        return iso, extract_time(raw_text)

    # Kurzdatum wie "Fr., 11. Dez." ohne Jahreszahl
    short_m = re.search(r"(\d{1,2})\.\s*([A-Za-zäöüÄÖÜ]+)\.", raw_text)
    if short_m:
        day = int(short_m.group(1))
        month = _MONTHS.get(short_m.group(2).lower().rstrip("."))
        if month and 1 <= day <= 31:
            for yr in (fallback_year, fallback_year + 1):
                candidate = f"{yr}-{month}-{day:02d}"
                if is_valid_event_date(candidate):
                    return candidate, extract_time(raw_text)

    return "", ""


def _enrich_from_event_page(ev_url, current_title, current_desc, current_date, current_time):
    """Liest ergänzende Infos von einer /events/...-Detailseite über Wix data-hook."""
    if not ev_url or ev_url == URL or "/events/" not in ev_url:
        return current_title, current_desc, current_date, current_time

    try:
        r = requests.get(ev_url, headers=HEADERS, timeout=12)
        if not r.ok:
            return current_title, current_desc, current_date, current_time
        r.encoding = "utf-8"
        dsoup = BeautifulSoup(r.text, "html.parser")
    except Exception:
        return current_title, current_desc, current_date, current_time

    h1 = dsoup.select_one('[data-hook="event-title"]')
    desc = dsoup.select_one('[data-hook="event-description"]')
    short_date = dsoup.select_one('[data-hook="event-short-date"]')
    full_date = dsoup.select_one('[data-hook="date"], [data-hook="event-date"]')

    title = " ".join(h1.get_text(" ", strip=True).split()) if h1 else current_title
    detail_desc = " ".join(desc.get_text(" ", strip=True).split()) if desc else ""
    merged_desc = "\n".join(x for x in (current_desc, detail_desc) if x and x != current_desc) or current_desc

    date_source = " ".join(
        x.get_text(" ", strip=True) for x in (full_date, short_date) if x
    )
    parsed_date, parsed_time = _parse_wix_date_parts(date_source)
    final_date = parsed_date or current_date
    final_time = parsed_time or current_time
    return title or current_title, merged_desc, final_date, final_time


def _parse_wix_event_list(soup):
    found = []
    items = soup.select('li[data-hook="event-list-item"]')
    log(f"  [Blue Shell] {len(items)} event-list-item Elemente im HTML gefunden.")

    for item in items:
        title_el = item.select_one('[data-hook="ev-list-item-title"]')
        date_el = item.select_one('[data-hook="date"]') or item.select_one('[data-hook="ev-full-date-location"]')
        desc_el = item.select_one('[data-hook="ev-list-item-description"]')
        link_el = item.select_one('a[data-hook="ev-rsvp-button"][href]') or item.select_one('a[href*="/events/"][href]')

        title = " ".join(title_el.get_text(" ", strip=True).split()) if title_el else ""
        raw_date = " ".join(date_el.get_text(" ", strip=True).split()) if date_el else ""
        desc = " ".join(desc_el.get_text(" ", strip=True).split()) if desc_el else ""
        ev_url = urljoin(URL, link_el["href"].strip()) if link_el else URL

        if not title or not raw_date:
            continue

        if any(w in f"{title} {desc}".lower() for w in ("wird verlegt", "verlegt auf", "abgesagt", "cancelled")):
            continue

        date_str, time_str = _parse_wix_date_parts(raw_date)
        if not is_valid_event_date(date_str):
            continue

        matched, hits = check_match(f"{title}\n{desc}")
        if not matched and ev_url != URL:
            # Falls auf der Liste nur ein knapper Titel steht, Detailseite nachziehen
            title, desc, date_str, time_str = _enrich_from_event_page(
                ev_url, title, desc, date_str, time_str
            )
            if not is_valid_event_date(date_str):
                continue
            matched, hits = check_match(f"{title}\n{desc}")

        if not matched:
            continue

        found.append({
            "date": date_str,
            "time": time_str,
            "title": title[:160],
            "venue": "Blue Shell",
            "city": "Köln",
            "tags": ", ".join(dict.fromkeys(hits))[:120],
            "source": "blue-shell.de",
            "url": ev_url,
        })

    return found


def _parse_preview_list(soup):
    found = []
    lines = [ln.strip() for ln in soup.get_text("\n").splitlines() if ln.strip()]

    in_preview = False
    current_year = 2026

    for ln in lines:
        if "VORSCHAU" in ln.upper():
            in_preview = True
            continue
        if not in_preview:
            continue
        if ln.startswith("Bei uns im Club") or ln.startswith("Gefördert von"):
            break

        if re.fullmatch(r"20\d{2}", ln):
            current_year = int(ln)
            continue

        m = _PREVIEW_LINE_RE.match(ln)
        if not m:
            continue

        day = int(m.group(1))
        month = int(m.group(2))
        title = " ".join(m.group(3).split())
        if not (1 <= day <= 31 and 1 <= month <= 12):
            continue

        date_str = f"{current_year}-{month:02d}-{day:02d}"
        if not is_valid_event_date(date_str):
            continue

        match_blob = title + (" Legendary Pink Dots" if "legendary pink dods" in title.lower() else "")
        matched, hits = check_match(match_blob)
        if not matched:
            continue

        found.append({
            "date": date_str,
            "time": "",
            "title": title[:160],
            "venue": "Blue Shell",
            "city": "Köln",
            "tags": ", ".join(dict.fromkeys(hits))[:120],
            "source": "blue-shell.de",
            "url": URL,
        })

    return found


def scrape():
    log("\n=== BLUE SHELL KÖLN (blue-shell.de) ===")
    try:
        r = requests.get(URL, headers=HEADERS, timeout=15)
        if not r.ok:
            log(f"  [Blue Shell] HTTP {r.status_code} bei {URL}")
            return []
        r.encoding = "utf-8"
    except Exception as e:
        log(f"  [Blue Shell Fehler] {e}")
        return []

    soup = BeautifulSoup(r.text, "html.parser")
    items = _parse_wix_event_list(soup) + _parse_preview_list(soup)

    results = []
    seen = set()
    for ev in items:
        key = (ev["date"], ev["title"].lower())
        if key in seen:
            continue
        seen.add(key)
        log(f"  [Blue Shell] {ev['date']} | {ev['title']} -> TREFFER ({ev['tags']})")
        results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
