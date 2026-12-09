import json
import re
from datetime import datetime
from urllib.parse import urlparse
from common import (
    extract_date,
    fetch_soup,
    is_valid_event_date,
    log,
)

# Kuratierte Festival-Liste: direkt von den offiziellen Seiten, ohne Genre-/Line-up-Suche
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
        "fallback_urls": [
            "https://www.wave-gotik-treffen.de/news.php",
            "https://www.wave-gotik-treffen.de/info.php",
        ],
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
        "url": "https://www.synaesthesiefestival.de/",
        "tags": "festival, post-punk, shoegaze, krautrock",
    },
    {
        "name": "M'era Luna",
        "venue": "Flugplatz",
        "city": "Hildesheim",
        "url": "https://www.meraluna.de/",
        "tags": "festival, gothic, darkwave, ebm",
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

_SEP = r"(?:\s*(?:[-–—&/|+]|bis|to|,)\s*)"

_RANGE_DMY_RE = re.compile(
    rf"\b(\d{{1,2}})\.?(?:{_SEP}\d{{1,2}}\.?)*{_SEP}(\d{{1,2}})\.?\s+([a-zäöü]{{3,9}})\.?,?\s+(202[5-9])\b",
    re.I,
)
_RANGE_CROSS_MONTH_RE = re.compile(
    rf"\b(\d{{1,2}})\.?\s+([a-zäöü]{{3,9}})\.?\s*(?:[-–—&/]|bis|to)\s*(\d{{1,2}})\.?\s+([a-zäöü]{{3,9}})\.?,?\s+(202[5-9])\b",
    re.I,
)
_RANGE_MDY_RE = re.compile(
    rf"\b([a-z]{{3,9}})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:{_SEP}\d{{1,2}}(?:st|nd|rd|th)?)*{_SEP}(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(202[5-9])\b",
    re.I,
)
_RANGE_NUM_RE = re.compile(
    r"\b(\d{1,2})\.(?:(\d{1,2})\.)?\s*(?:[-–—&/]|bis)\s*(\d{1,2})\.(\d{1,2})\.(202[5-9])\b",
    re.I,
)


def _format_duration_label(start_iso, end_iso):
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


def _build_searchable_text(soup):
    parts = []
    if soup.title and soup.title.string:
        parts.append(soup.title.string.strip())
    for meta in soup.find_all("meta"):
        content = (meta.get("content") or "").strip()
        if content and len(content) < 400:
            parts.append(content)
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    parts.append(" ".join(soup.get_text(" ", strip=True).split()))
    return "\n".join(parts)


def _extract_direct_festival_dates(soup, text):
    start_iso, end_iso = _extract_json_ld_range(soup)
    if start_iso:
        return start_iso, end_iso

    for m in _RANGE_CROSS_MONTH_RE.finditer(text):
        d1, mo1_s, d2, mo2_s, y_s = m.groups()
        mo1 = _ALL_MONTHS.get(mo1_s.lower())
        mo2 = _ALL_MONTHS.get(mo2_s.lower())
        if mo1 and mo2:
            s_cand = f"{int(y_s):04d}-{mo1:02d}-{int(d1):02d}"
            e_cand = f"{int(y_s):04d}-{mo2:02d}-{int(d2):02d}"
            if is_valid_event_date(s_cand):
                return s_cand, e_cand

    for m in _RANGE_DMY_RE.finditer(text):
        d1, d2, mo_s, y_s = m.groups()
        mo = _ALL_MONTHS.get(mo_s.lower())
        if mo:
            s_cand = f"{int(y_s):04d}-{mo:02d}-{int(d1):02d}"
            e_cand = f"{int(y_s):04d}-{mo:02d}-{int(d2):02d}"
            if is_valid_event_date(s_cand):
                return s_cand, e_cand

    for m in _RANGE_MDY_RE.finditer(text):
        mo_s, d1, d2, y_s = m.groups()
        mo = _ALL_MONTHS.get(mo_s.lower())
        if mo:
            s_cand = f"{int(y_s):04d}-{mo:02d}-{int(d1):02d}"
            e_cand = f"{int(y_s):04d}-{mo:02d}-{int(d2):02d}"
            if is_valid_event_date(s_cand):
                return s_cand, e_cand

    for m in _RANGE_NUM_RE.finditer(text):
        d1, mo1_s, d2, mo2_s, y_s = m.groups()
        mo2 = int(mo2_s)
        mo1 = int(mo1_s) if mo1_s else mo2
        s_cand = f"{int(y_s):04d}-{mo1:02d}-{int(d1):02d}"
        e_cand = f"{int(y_s):04d}-{mo2:02d}-{int(d2):02d}"
        if is_valid_event_date(s_cand):
            return s_cand, e_cand

    single = extract_date(text)
    if is_valid_event_date(single):
        return single, ""

    return "", ""


def scrape():
    log("\n=== SZENE-FESTIVALS ===")
    results = []

    for fest in FESTIVALS:
        urls_to_check = [fest["url"]] + fest.get("fallback_urls", [])
        start_iso, end_iso = "", ""

        for check_url in urls_to_check:
            soup = fetch_soup(check_url, timeout=12)
            if not soup:
                continue
            text = _build_searchable_text(soup)
            start_iso, end_iso = _extract_direct_festival_dates(soup, text)
            if start_iso:
                break

        if not start_iso:
            log(f"  [Festival] {fest['name']}: Noch kein zukünftiges Datum gefunden.")
            continue

        duration_label = _format_duration_label(start_iso, end_iso)
        full_title = f"{fest['name']} ({duration_label})" if duration_label else fest["name"]
        domain = urlparse(fest["url"]).netloc.removeprefix("www.")

        log(f"  [Festival] {start_iso} | {full_title} -> TREFFER ({fest['tags']})")
        results.append({
            "date": start_iso,
            "time": "12:00",
            "title": full_title[:160],
            "venue": fest["venue"],
            "city": fest["city"],
            "tags": fest["tags"],
            "source": domain,
            "url": fest["url"],
        })

    results.sort(key=lambda x: x["date"])
    return results
