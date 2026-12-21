import re
from urllib.parse import urljoin
from common import (
    MONTHS,
    NOW,
    STRICT_BLACKLIST,
    check_match,
    extract_time,
    fetch_soup,
    is_valid_event_date,
    log,
)

URL = "https://www.buergerhaus-stollwerck.de/grosser-saal/"

_TIME_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_DATE_RE = re.compile(r"\b(\d{1,2})\.\s*([a-zäöü]+)\b", re.I)
_YEAR_RE = re.compile(r"\b(202\d|203\d)\b")


def _clean(text):
    text = (text or "").replace("\u00ad", "").replace("\xa0", " ")
    return " ".join(text.split())


def _parse_date(date_text, fallback_year):
    m = _DATE_RE.search(_clean(date_text))
    if not m:
        return ""
    day = int(m.group(1))
    month = MONTHS.get(m.group(2).lower().rstrip("."))
    if not month or not (1 <= day <= 31):
        return ""
    year = fallback_year
    if year is None:
        year = NOW.year + (1 if month < NOW.month else 0)
    return f"{year:04d}-{month:02d}-{day:02d}"


def _extract_time(meta_text):
    cleaned = _clean(meta_text)
    m = _TIME_RE.search(cleaned)
    if m:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    return extract_time(cleaned)


def scrape():
    log("\n=== BÜRGERHAUS STOLLWERCK KÖLN (buergerhaus-stollwerck.de) ===")
    soup = fetch_soup(URL, timeout=15)
    if not soup:
        return []

    container = soup.select_one(".em-events-list") or soup
    current_year = None
    results = []
    seen = set()

    for node in container.find_all(["h2", "div"], recursive=False):
        if node.name == "h2":
            ym = _YEAR_RE.search(_clean(node.get_text(" ", strip=True)))
            if ym:
                current_year = int(ym.group(1))
            continue

        if "em-event" not in (node.get("class") or []):
            continue

        title_el = node.select_one(".em-item-title a[href]")
        title = _clean(title_el.get_text(" ", strip=True)) if title_el else ""
        href = title_el["href"].strip() if title_el and title_el.has_attr("href") else ""
        if not title:
            continue

        if node.select_one(".em-status-ausverkauft"):
            continue

        date_el = node.select_one(".em-event-date")
        date_str = _parse_date(date_el.get_text(" ", strip=True) if date_el else "", current_year)
        if not is_valid_event_date(date_str):
            continue

        time_el = node.select_one(".em-event-time")
        time_str = _extract_time(time_el.get_text(" ", strip=True) if time_el else "")

        cats = [_clean(li.get_text(" ", strip=True)) for li in node.select(".em-event-categories li")]
        tag_el = node.select_one(".em-event-tags")
        raw_tag = _clean(tag_el.get_text(" ", strip=True)) if tag_el else ""
        desc_el = node.select_one(".em-item-desc")
        desc = _clean(desc_el.get_text(" ", strip=True)) if desc_el else ""

        blob = "\n".join(x for x in (title, raw_tag, ", ".join(cats), desc) if x)
        low_blob = blob.lower()

        if any(w in low_blob for w in ("abgesagt", "cancelled", "ausverkauft", "sold out")):
            continue
        if any(bad in low_blob for bad in STRICT_BLACKLIST):
            continue

        matched, hits = check_match(blob, title=title)
        if not matched:
            continue

        tags_list = list(dict.fromkeys(hits))
        for t in [raw_tag] + cats:
            t_low = t.lower()
            if t_low and t_low not in ("großer saal", "konzert", "karnevalssitzung"):
                if t_low not in [x.lower() for x in tags_list]:
                    tags_list.append(t_low)

        ev_url = urljoin(URL, href) if href else URL
        key = (date_str, title.lower())
        if key in seen:
            continue
        seen.add(key)

        entry = {
            "date": date_str,
            "time": time_str,
            "title": title[:160],
            "venue": "Bürgerhaus Stollwerck",
            "city": "Köln",
            "tags": ", ".join(tags_list)[:120],
            "source": "buergerhaus-stollwerck.de",
            "url": ev_url,
        }
        log(f"  [Stollwerck] {entry['date']} | {entry['title']} -> TREFFER ({entry['tags']})")
        results.append(entry)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
