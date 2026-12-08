from datetime import datetime
import re
from common import (
    check_match,
    extract_date,
    extract_time,
    fetch_soup,
    is_valid_event_date,
    log,
)

URL = "https://rhine.askapunk.de/"

EN_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_EN_DATE_RE = re.compile(
    r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*,\s*([A-Za-z]+)\s+(\d{1,2})(?:,\s*(20\d{2}))?",
    flags=re.IGNORECASE,
)
_TIME_12H_RE = re.compile(r"\b(\d{1,2}):(\d{2})\s*(AM|PM)\b", flags=re.IGNORECASE)
_CITY_PLZ_RE = re.compile(r"\b\d{5}\s+([A-ZÄÖÜ][a-zäöüß\-]+(?:\s+[A-ZÄÖÜ][a-zäöüß\-]+)?)\b")


def _parse_askapunk_date(text):
    d = extract_date(text)
    if d and is_valid_event_date(d):
        return d

    m = _EN_DATE_RE.search(text)
    if not m:
        return ""

    month_key = m.group(1).lower()
    if month_key not in EN_MONTHS:
        return ""

    month = EN_MONTHS[month_key]
    day = int(m.group(2))
    if m.group(3):
        year = int(m.group(3))
    else:
        now = datetime.now()
        year = now.year + (1 if month < now.month - 2 else 0)

    try:
        iso = datetime(year, month, day).strftime("%Y-%m-%d")
        return iso if is_valid_event_date(iso) else ""
    except ValueError:
        return ""


def _parse_askapunk_time(text):
    m = _TIME_12H_RE.search(text)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2))
        period = m.group(3).upper()
        if period == "PM" and hour != 12:
            hour += 12
        elif period == "AM" and hour == 12:
            hour = 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return f"{hour:02d}:{minute:02d}"

    t = extract_time(text)
    return t if t else "--:--"


def _extract_venue_and_city(lines):
    venue = "AskaPunk Rheinland"
    city = "Rheinland"

    for line in lines:
        m_city = _CITY_PLZ_RE.search(line)
        if m_city:
            city = m_city.group(1).strip()

    # In Gancio-Blöcken steht die Venue meist direkt vor der PLZ/Straßenzeile
    for idx, line in enumerate(lines):
        if _CITY_PLZ_RE.search(line) and idx > 0:
            candidate = lines[idx - 1].strip()
            if (
                candidate
                and len(candidate) <= 80
                and not _EN_DATE_RE.search(candidate)
                and not _TIME_12H_RE.search(candidate)
            ):
                venue = candidate
                break

    return venue, city


def _extract_title(lines, date_str):
    for line in lines:
        cleaned = re.sub(r"\s+", " ", line).strip()
        if not cleaned or len(cleaned) < 2:
            continue
        if cleaned.lower() in {"undefined", "add event", "share"}:
            continue
        if _EN_DATE_RE.search(cleaned) or _TIME_12H_RE.search(cleaned):
            continue
        if _CITY_PLZ_RE.search(cleaned):
            continue
        if re.match(r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*\s+\d{1,2}\s+[A-Za-z]+", cleaned, re.I):
            continue
        return cleaned[:160]
    return ""


def scrape():
    log(f"\n=== ASKAPUNK RHEINLAND ({URL}) ===")
    soup = fetch_soup(URL, timeout=12)
    if not soup:
        return []

    root = soup.find(["main", "section"]) or soup.body or soup
    raw_lines = [
        " ".join(ln.split())
        for ln in root.get_text("\n", strip=True).splitlines()
        if " ".join(ln.split())
    ]

    # Event-Blöcke an Datumszeilen ("Tuesday, Dec 08, 08:00 PM" etc.) auftrennen
    blocks = []
    current = []
    for line in raw_lines:
        if _EN_DATE_RE.search(line) and len(line) < 90:
            if current:
                blocks.append(current)
            current = [line]
        elif current:
            if re.match(r"^(?:Home|About|Follow me|Gancio)\b", line, re.I):
                blocks.append(current)
                current = []
                break
            current.append(line)
    if current:
        blocks.append(current)

    results = []
    seen = set()

    for lines in blocks:
        block_text = "\n".join(lines)
        date = _parse_askapunk_date(block_text)
        if not date:
            continue

        title = _extract_title(lines, date)
        if not title:
            continue

        if any(w in title.lower() for w in ("cancelled", "canceled", "abgesagt", "fällt aus")):
            continue

        matched, hits = check_match(f"{title}\n{block_text}")
        if not matched:
            continue

        venue, city = _extract_venue_and_city(lines)
        time_str = _parse_askapunk_time(block_text)

        key = (date, title.lower(), venue.lower())
        if key in seen:
            continue
        seen.add(key)

        tags_str = ", ".join(dict.fromkeys(hits))[:120]
        log(f"  [AskaPunk] {date} | {title} ({venue}, {city}) -> TREFFER ({tags_str})")
        results.append({
            "date": date,
            "time": time_str,
            "title": title,
            "venue": venue,
            "city": city,
            "tags": tags_str,
            "source": "rhine.askapunk.de",
        })

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
