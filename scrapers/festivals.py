import json
import re
from datetime import datetime
from urllib.parse import urljoin, urlparse
from common import (
    extract_date,
    fetch_soup,
    is_valid_event_date,
    log,
)

# True = weitere auf go-goth.eu als "Festival" gelistete Szene-Festivals mitnehmen
# False = nur Festivals aus deiner kuratierten FESTIVALS-Liste unten
INCLUDE_ALL_GOGOTH_FESTIVALS = False

# Kuratierte Festival-Liste: keine Genre-/Line-up-Prüfung, feste Tags werden direkt übernommen
FESTIVALS = [
    {
        "name": "Amphi Festival",
        "aliases": ("amphi",),
        "venue": "Tanzbrunnen",
        "city": "Köln",
        "url": "https://www.amphi-festival.de/",
        "tags": "festival, gothic, ebm, darkwave",
    },
    {
        "name": "Grauzone Festival",
        "aliases": ("grauzone",),
        "venue": "Paard & Innenstadt",
        "city": "Den Haag",
        "url": "https://www.grauzonefestival.nl/",
        "tags": "festival, post-punk, darkwave, coldwave",
    },
    {
        "name": "Wave-Gotik-Treffen (WGT)",
        "aliases": ("wave-gotik-treffen", "wave gotik treffen", "wgt"),
        "venue": "Diverse Locations",
        "city": "Leipzig",
        "url": "https://www.wave-gotik-treffen.de/",
        "tags": "festival, gothic, darkwave, ebm, post-punk",
    },
    {
        "name": "E-Tropolis Festival",
        "aliases": ("e-tropolis", "etropolis"),
        "venue": "Turbinenhalle",
        "city": "Oberhausen",
        "url": "https://www.etropolis-festival.de/",
        "tags": "festival, ebm, industrial, dark electro",
    },
    {
        "name": "Plage Noire",
        "aliases": ("plage noire",),
        "venue": "Weissenhäuser Strand",
        "city": "Wangels",
        "url": "https://www.plagenoire.de/",
        "tags": "festival, gothic, darkwave, ebm",
    },
    {
        "name": "Stella Nomine Festival",
        "aliases": ("stella nomine",),
        "venue": "Freilichtbühne",
        "city": "Torgau",
        "url": "https://www.stella-nomine-festival.com/",
        "tags": "festival, gothic, dark folk, darkwave",
    },
    {
        "name": "Synästhesie Festival",
        "aliases": ("synästhesie", "synaesthesie"),
        "venue": "Kulturbrauerei",
        "city": "Berlin",
        "url": "https://synaesthesie.berlin/",
        "tags": "festival, post-punk, shoegaze, krautrock",
    },
    {
        "name": "BIMFEST",
        "aliases": ("bimfest",),
        "venue": "De Casino",
        "city": "Sint-Niklaas",
        "url": "https://www.bimfest.be/",
        "tags": "festival, ebm, industrial, minimal synth",
    },
    {
        "name": "Dark Storm Festival",
        "aliases": ("dark storm",),
        "venue": "Stadthalle",
        "city": "Chemnitz",
        "url": "https://www.darkstorm-festival.de/",
        "tags": "festival, dark electro, ebm, gothic",
    },
    {
        "name": "M'era Luna",
        "aliases": ("m'era luna", "mera luna"),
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

# go-goth.eu Datumszeilen: "11 Feb 2027 — 14 Feb" oder "20 Mar 2027 — Invalid date"
_GOGOTH_DATE_RE = re.compile(
    r"\b(\d{1,2})\s+([A-Za-z]{3,9})\s+(202[5-9])(?:\s*[—–-]\s*(?:(\d{1,2})\s+([A-Za-z]{3,9})(?:\s+(202[5-9]))?|Invalid date))?\b",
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


def _match_curated_festival(raw_title):
    low = raw_title.lower()
    for fest in FESTIVALS:
        if any(alias in low for alias in fest["aliases"]):
            return fest
    return None


def _scrape_gogoth_festivals(max_pages=3):
    """Liest Festival-Termine von go-goth.eu (nur Typ 'Festival')."""
    found_by_name = {}
    extra_events = []

    for page_num in range(1, max_pages + 1):
        page_url = "https://go-goth.eu/" if page_num == 1 else f"https://go-goth.eu/?page={page_num}"
        soup = fetch_soup(page_url, timeout=12)
        if not soup:
            break

        cards = soup.select("article, [class*='event'], [class*='card'], li")
        if not cards:
            cards = [soup]

        page_hits = 0
        for card in cards:
            lines = [" ".join(l.split()) for l in card.get_text("\n").splitlines() if l.strip()]
            if not lines or "Festival" not in lines:
                continue

            fest_idx = lines.index("Festival")
            if fest_idx == 0:
                continue

            raw_title = lines[fest_idx - 1]
            if raw_title.lower() in ("all events", "festivals", "concerts", "tour dates"):
                continue

            tail = " | ".join(lines[fest_idx + 1 : fest_idx + 6])
            m = _GOGOTH_DATE_RE.search(tail)
            if not m:
                continue

            d1, mo1_s, y1_s, d2, mo2_s, y2_s = m.groups()
            mo1 = _ALL_MONTHS.get(mo1_s.lower())
            if not mo1:
                continue

            start_iso = f"{int(y1_s):04d}-{mo1:02d}-{int(d1):02d}"
            if not is_valid_event_date(start_iso):
                continue

            end_iso = ""
            if d2 and mo2_s:
                mo2 = _ALL_MONTHS.get(mo2_s.lower())
                if mo2:
                    y2 = int(y2_s) if y2_s else (int(y1_s) + (1 if mo2 < mo1 else 0))
                    end_iso = f"{y2:04d}-{mo2:02d}-{int(d2):02d}"

            link_el = card.find("a", href=True)
            detail_url = urljoin("https://go-goth.eu/", link_el["href"]) if link_el else "https://go-goth.eu/"

            curated = _match_curated_festival(raw_title)
            if curated:
                if curated["name"] not in found_by_name:
                    duration_label = _format_duration_label(start_iso, end_iso)
                    full_title = f"{curated['name']} ({duration_label})" if duration_label else curated["name"]
                    found_by_name[curated["name"]] = {
                        "date": start_iso,
                        "time": "12:00",
                        "title": full_title[:160],
                        "venue": curated["venue"],
                        "city": curated["city"],
                        "tags": curated["tags"],
                        "source": "go-goth.eu",
                        "url": curated["url"],
                    }
                    page_hits += 1
            elif INCLUDE_ALL_GOGOTH_FESTIVALS:
                clean_name = re.sub(r"\s+202[5-9]\b", "", raw_title).strip()
                duration_label = _format_duration_label(start_iso, end_iso)
                full_title = f"{clean_name} ({duration_label})" if duration_label else clean_name
                city = ""
                if fest_idx + 2 < len(lines):
                    city_part = lines[fest_idx + 2].split(",")[0].strip()
                    if not _GOGOTH_DATE_RE.search(city_part):
                        city = city_part
                extra_events.append({
                    "date": start_iso,
                    "time": "12:00",
                    "title": full_title[:160],
                    "venue": clean_name,
                    "city": city or "Europa",
                    "tags": "festival, gothic, darkwave",
                    "source": "go-goth.eu",
                    "url": detail_url,
                })
                page_hits += 1

        if page_hits == 0 and page_num > 1:
            break

    return found_by_name, extra_events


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

    # 1. Primärquelle für Festivals: go-goth.eu
    gogoth_found, extra_events = _scrape_gogoth_festivals(max_pages=3)
    for ev in gogoth_found.values():
        log(f"  [Festival | go-goth] {ev['date']} | {ev['title']} -> TREFFER ({ev['tags']})")
        results.append(ev)

    # 2. Fallback für kuratierte Festivals, die noch nicht auf go-goth.eu stehen
    for fest in FESTIVALS:
        if fest["name"] in gogoth_found:
            continue

        soup = fetch_soup(fest["url"], timeout=12)
        if not soup:
            continue

        text = _build_searchable_text(soup)
        start_iso, end_iso = _extract_direct_festival_dates(soup, text)
        if not start_iso:
            log(f"  [Festival | direkt] {fest['name']}: Noch kein zukünftiges Datum gefunden.")
            continue

        duration_label = _format_duration_label(start_iso, end_iso)
        full_title = f"{fest['name']} ({duration_label})" if duration_label else fest["name"]
        domain = urlparse(fest["url"]).netloc.removeprefix("www.")

        log(f"  [Festival | direkt] {start_iso} | {full_title} -> TREFFER ({fest['tags']})")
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

    for ev in extra_events:
        log(f"  [Festival | go-goth+] {ev['date']} | {ev['title']} -> TREFFER")
        results.append(ev)

    results.sort(key=lambda x: x["date"])
    return results
