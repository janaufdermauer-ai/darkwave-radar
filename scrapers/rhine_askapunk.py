from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import re
from urllib.parse import urljoin
import requests
from common import (
    HEADERS,
    check_match,
    extract_date,
    extract_time,
    fetch_soup,
    is_valid_event_date,
    log,
)

BASE_URL = "https://rhine.askapunk.de/"
API_URL = "https://rhine.askapunk.de/api/events"
MAX_WORKERS = 5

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

_ISO_DT_RE = re.compile(r"\b(202[5-9]-\d{2}-\d{2})T(\d{2}:\d{2})\b")
_EN_DATE_RE = re.compile(
    r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*,\s*([A-Za-z]+)\s+(\d{1,2})(?:,\s*(20\d{2}))?",
    flags=re.IGNORECASE,
)
_TIME_12H_RE = re.compile(r"\b(\d{1,2}):(\d{2})\s*(AM|PM)\b", flags=re.IGNORECASE)
_CITY_PLZ_RE = re.compile(r"\b\d{5}\s+([A-ZÄÖÜ][a-zäöüß\-]+(?:\s+[A-ZÄÖÜ][a-zäöüß\-]+)?)\b")


def _parse_date_and_time(text):
    m_iso = _ISO_DT_RE.search(text)
    if m_iso:
        d_str, t_str = m_iso.group(1), m_iso.group(2)
        if is_valid_event_date(d_str):
            return d_str, t_str

    date_str = extract_date(text)
    if not date_str or not is_valid_event_date(date_str):
        m_en = _EN_DATE_RE.search(text)
        if m_en and m_en.group(1).lower() in EN_MONTHS:
            month = EN_MONTHS[m_en.group(1).lower()]
            day = int(m_en.group(2))
            year = int(m_en.group(3)) if m_en.group(3) else datetime.now().year + (1 if month < datetime.now().month - 2 else 0)
            try:
                cand = datetime(year, month, day).strftime("%Y-%m-%d")
                date_str = cand if is_valid_event_date(cand) else ""
            except ValueError:
                date_str = ""

    time_str = "--:--"
    m_12 = _TIME_12H_RE.search(text)
    if m_12:
        hour = int(m_12.group(1))
        minute = int(m_12.group(2))
        period = m_12.group(3).upper()
        if period == "PM" and hour != 12:
            hour += 12
        elif period == "AM" and hour == 12:
            hour = 0
        time_str = f"{hour:02d}:{minute:02d}"
    else:
        t_ext = extract_time(text)
        if t_ext and t_ext != "--:--":
            time_str = t_ext

    return date_str, time_str


def _extract_location(lines):
    venue = "AskaPunk Rheinland"
    city = "Rheinland"

    for line in lines:
        m_city = _CITY_PLZ_RE.search(line)
        if m_city:
            city = m_city.group(1).strip()

    for idx, line in enumerate(lines):
        if _CITY_PLZ_RE.search(line) and idx > 0:
            cand = lines[idx - 1].strip()
            if cand and len(cand) <= 80 and not _EN_DATE_RE.search(cand) and not _ISO_DT_RE.search(cand):
                venue = cand
                break

    return venue, city


def _parse_event_page(url):
    soup = fetch_soup(url, timeout=10)
    if not soup:
        return None

    root = soup.find(["main", "section"]) or soup.body or soup
    lines = [
        " ".join(ln.split())
        for ln in root.get_text("\n", strip=True).splitlines()
        if " ".join(ln.split())
    ]

    full_text = "\n".join(lines)
    date_str, time_str = _parse_date_and_time(full_text)
    if not date_str:
        return None

    # Titel meist in h1/h2 oder der ersten nicht-generischen Zeile
    heading = soup.find(["h1", "h2"])
    title = " ".join(heading.get_text(" ", strip=True).split()) if heading else ""
    if not title or "askapunk" in title.lower():
        for ln in lines:
            if (
                len(ln) >= 3
                and "askapunk" not in ln.lower()
                and not _EN_DATE_RE.search(ln)
                and not _ISO_DT_RE.search(ln)
                and not _CITY_PLZ_RE.search(ln)
            ):
                title = ln
                break

    if not title or any(w in title.lower() for w in ("cancelled", "canceled", "abgesagt", "fällt aus")):
        return None

    matched, hits = check_match(f"{title}\n{full_text}")
    if not matched:
        return None

    venue, city = _extract_location(lines)
    tags_str = ", ".join(dict.fromkeys(hits))[:120]

    return {
        "date": date_str,
        "time": time_str,
        "title": title[:160],
        "venue": venue,
        "city": city,
        "tags": tags_str,
        "source": "rhine.askapunk.de",
    }


def scrape():
    log(f"\n=== ASKAPUNK RHEINLAND ({BASE_URL}) ===")
    results = []
    seen = set()

    # 1. Versuch über JSON-API
    try:
        r = requests.get(API_URL, headers=HEADERS, timeout=8)
        if r.ok and r.headers.get("content-type", "").startswith("application/json"):
            data = r.json()
            if isinstance(data, list) and data:
                for ev in data:
                    title = re.sub(r"\s+", " ", str(ev.get("title", ""))).strip()
                    ts = ev.get("start_datetime")
                    if not title or not ts:
                        continue
                    dt = datetime.fromtimestamp(int(ts)).astimezone()
                    d_str = dt.strftime("%Y-%m-%d")
                    t_str = dt.strftime("%H:%M")
                    if not is_valid_event_date(d_str):
                        continue
                    place = ev.get("place") or {}
                    venue = str(place.get("name") or "AskaPunk Rheinland").strip()
                    city = _extract_location([venue, str(place.get("address") or "")])[1]
                    tags_list = [t.get("name", "") if isinstance(t, dict) else str(t) for t in (ev.get("tags") or [])]
                    desc = " ".join(str(ev.get("description") or "").split())
                    matched, hits = check_match(f"{title}\n{' '.join(tags_list)}\n{desc}")
                    if matched:
                        key = (d_str, title.lower(), venue.lower())
                        if key not in seen:
                            seen.add(key)
                            tags_str = ", ".join(dict.fromkeys(hits))[:120]
                            log(f"  [AskaPunk] {d_str} | {title} ({venue}, {city}) -> TREFFER ({tags_str})")
                            results.append({
                                "date": d_str, "time": t_str, "title": title[:160],
                                "venue": venue, "city": city, "tags": tags_str,
                                "source": "rhine.askapunk.de",
                            })
                results.sort(key=lambda x: (x["date"], x["time"]))
                return results
    except Exception:
        pass

    # 2. Fallback: Event-Links von der Startseite sammeln und einzeln auslesen
    home_soup = fetch_soup(BASE_URL, timeout=10)
    if not home_soup:
        return []

    event_urls = []
    for a in home_soup.find_all("a", href=True):
        href = a["href"].strip()
        if "/event/" in href:
            full = urljoin(BASE_URL, href).split("#")[0]
            if full not in event_urls:
                event_urls.append(full)

    if not event_urls:
        return []

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = [ex.submit(_parse_event_page, u) for u in event_urls]
        for fut in as_completed(futures):
            ev = fut.result()
            if not ev:
                continue
            key = (ev["date"], ev["title"].lower(), ev["venue"].lower())
            if key not in seen:
                seen.add(key)
                log(f"  [AskaPunk] {ev['date']} | {ev['title']} ({ev['venue']}, {ev['city']}) -> TREFFER ({ev['tags']})")
                results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
