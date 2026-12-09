import json
import re
from datetime import datetime
from urllib.parse import urlparse
from bs4 import BeautifulSoup
from common import (
    HEADERS,
    NOW,
    clean_main_text,
    extract_date,
    fetch_soup,
    is_valid_event_date,
    log,
)

# Kuratierte Festival-Liste: einfach beliebig erweitern oder anpassen
FESTIVALS = [
    {
        "name": "Amphi Festival",
        "venue": "Tanzbrunnen",
        "city": "Köln",
        "url": "https://www.amphi-festival.de/",
        "tags": "festival, gothic, ebm, darkwave",
    },
    {
        "name": "Grauzone Festival",
        "venue": "Paard & Innenstadt",
        "city": "Den Haag",
        "url": "https://www.grauzonefestival.nl/",
        "tags": "festival, post-punk, darkwave, coldwave",
    },
    {
        "name": "Wave-Gotik-Treffen (WGT)",
        "venue": "Diverse Locations",
        "city": "Leipzig",
        "url": "https://www.wave-gotik-treffen.de/",
        "tags": "festival, gothic, darkwave, ebm, post-punk",
    },
    {
        "name": "E-Tropolis Festival",
        "venue": "Turbinenhalle",
        "city": "Oberhausen",
        "url": "https://www.etropolis-festival.de/",
        "tags": "festival, ebm, industrial, dark electro",
    },
    {
        "name": "Plage Noire",
        "venue": "Weissenhäuser Strand",
        "city": "Wangels",
        "url": "https://www.plagenoire.de/",
        "tags": "festival, gothic, darkwave, ebm",
    },
    {
        "name": "Stella Nomine Festival",
        "venue": "Freilichtbühne",
        "city": "Torgau",
        "url": "https://www.stella-nomine-festival.com/",
        "tags": "festival, gothic, dark folk, darkwave",
    },
    {
        "name": "Synästhesie Festival",
        "venue": "Kulturbrauerei",
        "city": "Berlin",
        "url": "https://www.synaesthesie.festival/",
        "tags": "festival, post-punk, shoegaze, krautrock",
    },
]

_ALL_MONTHS = {
    "januar": 1, "january": 1, "jan": 1,
    "februar": 2, "february": 2, "feb": 2,
    "märz": 3, "maerz": 3, "march": 3, "mär": 3, "mar": 3,
    "april": 4, "apr": 4,
    "mai": 5, "may": 5,
    "juni": 6, "june": 6, "jun": 6,
    "juli": 7, "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "october": 10, "okt": 10, "oct": 10,
    "november": 11, "nov": 11,
    "dezember": 12, "december": 12, "dez": 12, "dec": 12,
}

# 1) "24. - 25. Juli 2027" oder "5 - 7 February 2027"
_RANGE_DMY_RE = re.compile(
    r"\b(\d{1,2})\.?\s*[-–—&/]\s*(\d{1,2})\.?\s+([a-zäöü]{3,9})\.?\s+(202[5-9])\b",
    re.I,
)

# 2) "29. Juli - 1. August 2027" (monatsübergreifend)
_RANGE_CROSS_MONTH_RE = re.compile(
    r"\b(\d{1,2})\.?\s+([a-zäöü]{3,9})\.?\s*[-–—&/]\s*(\d{1,2})\.?\s+([a-zäöü]{3,9})\.?\s+(202[5-9])\b",
    re.I,
)

# 3) "February 5 - 7, 2027" (englisches Format)
_RANGE_MDY_RE = re.compile(
    r"\b([a-z]{3,9})\.?\s+(\d{1,2})\s*[-–—&/]\s*(\d{1,2})(?:st|nd|rd|th)?,?\s+(202[5-9])\b",
    re.I,
)

# 4) "24.-25.07.2027" oder "24.07. - 25.07.2027"
_RANGE_NUM_RE = re.compile(
    r"\b(\d{1,2})\.(?:(\d{1,2})\.)?\s*[-–—&/]\s*(\d{1,2})\.(\d{1,2})\.(202[5-9])\b"
)


def _format_duration_label(start_iso, end_iso):
    """Formatiert Start- und Enddatum sauber als Laufzeit-Label (z. B. '24.–25.07.2027')."""
    if not start_iso:
        return ""
    try:
        s = datetime.strptime(start_iso, "%Y-%m-%d")
        if not end_iso or end_iso <= start_iso:
            return s.strftime("%d.%m.%Y")
        e = datetime.strptime(end_iso, "%Y-%m-%d")
        if s.year == e.year and s.month == e.month:
            return f"{s.day:02d}.–{e.day:02d}.{e.month:02d}.{e.year}"
        if s.year == e.year:
            return f"{s.day:02d}.{s.month:02d}.–{e.day:02d}.{e.month:02d}.{e.year}"
        return f"{s.strftime('%d.%m.%Y')}–{e.strftime('%d.%m.%Y')}"
    except ValueError:
        return ""


def _extract_json_ld_range(soup):
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except Exception:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data])
        for item in items:
            if isinstance(item, dict) and "Event" in str(item.get("@type", "")):
                start_iso = extract_date(str(item.get("startDate", "")))
                end_iso = extract_date(str(item.get("endDate", "")))
                if is_valid_event_date(start_iso):
                    return start_iso, end_iso
    return "", ""


def _extract_festival_dates(soup, text):
    """Ermittelt (start_iso, end_iso) aus JSON-LD oder Text-Datumsbereichen."""
    start_iso, end_iso = _extract_json_ld_range(soup)
    if start_iso:
        return start_iso, end_iso

    # Monatsübergreifender Bereich ("29. Juli - 1. August 2027")
    for m in _RANGE_CROSS_MONTH_RE.finditer(text):
        d1, mo1_s, d2, mo2_s, y_s = m.groups()
        mo1 = _ALL_MONTHS.get(mo1_s.lower())
        mo2 = _ALL_MONTHS.get(mo2_s.lower())
        if mo1 and mo2:
            s_cand = f"{int(y_s):04d}-{mo1:02d}-{int(d1):02d}"
            e_cand = f"{int(y_s):04d}-{mo2:02d}-{int(d2):02d}"
            if is_valid_event_date(s_cand):
                return s_cand, e_cand

    # Tagesbereich im selben Monat ("24. - 25. Juli 2027" / "5 - 7 February 2027")
    for m in _RANGE_DMY_RE.finditer(text):
        d1, d2, mo_s, y_s = m.groups()
        mo = _ALL_MONTHS.get(mo_s.lower())
        if mo:
            s_cand = f"{int(y_s):04d}-{mo:02d}-{int(d1):02d}"
            e_cand = f"{int(y_s):04d}-{mo:02d}-{int(d2):02d}"
            if is_valid_event_date(s_cand):
                return s_cand, e_cand

    # Englisches Format ("February 5 - 7, 2027")
    for m in _RANGE_MDY_RE.finditer(text):
        mo_s, d1, d2, y_s = m.groups()
        mo = _ALL_MONTHS.get(mo_s.lower())
        if mo:
            s_cand = f"{int(y_s):04d}-{mo:02d}-{int(d1):02d}"
            e_cand = f"{int(y_s):04d}-{mo:02d}-{int(d2):02d}"
            if is_valid_event_date(s_cand):
                return s_cand, e_cand

    # Numerisches Format ("24.-25.07.2027")
    for m in _RANGE_NUM_RE.finditer(text):
        d1, mo1_s, d2, mo2_s, y_s = m.groups()
        mo2 = int(mo2_s)
        mo1 = int(mo1_s) if mo1_s else mo2
        s_cand = f"{int(y_s):04d}-{mo1:02d}-{int(d1):02d}"
        e_cand = f"{int(y_s):04d}-{mo2:02d}-{int(d2):02d}"
        if is_valid_event_date(s_cand):
            return s_cand, e_cand

    # Fallback: einzelnes Datum auf der Startseite
    single = extract_date(text)
    if is_valid_event_date(single):
        return single, ""

    return "", ""


def scrape():
    log("\n=== SZENE-FESTIVALS ===")
    results = []

    for fest in FESTIVALS:
        name = fest["name"]
        url = fest["url"]
        soup = fetch_soup(url, timeout=12)
        if not soup:
            continue

        text = clean_main_text(soup)
        start_iso, end_iso = _extract_festival_dates(soup, text)
        if not start_iso:
            log(f"  [Festival] {name}: Noch kein zukünftiges Datum gefunden.")
            continue

        duration_label = _format_duration_label(start_iso, end_iso)
        full_title = f"{name} ({duration_label})" if duration_label else name
        domain = urlparse(url).netloc.removeprefix("www.")

        log(f"  [Festival] {start_iso} | {full_title} -> TREFFER ({fest['tags']})")
        results.append({
            "date": start_iso,
            "time": "12:00",
            "title": full_title[:160],
            "venue": fest["venue"],
            "city": fest["city"],
            "tags": fest["tags"],
            "source": domain,
            "url": url,
        })

    results.sort(key=lambda x: x["date"])
    return results
