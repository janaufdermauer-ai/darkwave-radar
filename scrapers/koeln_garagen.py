import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from common import (
    MONTHS,
    NOW,
    STRICT_BLACKLIST,
    check_match,
    extract_time,
    is_valid_event_date,
    log,
)

URL = "https://www.garagenclub.de/club"

_DATE_TIME_RE = re.compile(
    r"\b(\d{1,2})\.\s*([a-zäöü]+)\.?\s+(202\d|203\d)(?:,\s*([01]?\d:[0-5]\d))?",
    re.I,
)
_PARTY_RE = re.compile(r"\b(party|dj|clubnacht|disco|rave|aftershow)\b", re.I)


def _clean(text):
    return " ".join((text or "").replace("\xa0", " ").split())


def _parse_date_and_time(raw_date, fallback_text):
    txt = _clean(raw_date)
    m = _DATE_TIME_RE.search(txt)
    if m:
        day = int(m.group(1))
        month = MONTHS.get(m.group(2).lower().rstrip("."))
        year = int(m.group(3))
        time_str = m.group(4)
        if time_str:
            hh, mm = time_str.split(":")
            time_str = f"{int(hh):02d}:{mm}"
        else:
            time_str = extract_time(fallback_text)
        if month and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}", time_str

    # Fallback falls Jahr fehlt
    m_short = re.search(r"\b(\d{1,2})\.\s*([a-zäöü]+)\.?", txt.lower())
    if m_short:
        day = int(m_short.group(1))
        month = MONTHS.get(m_short.group(2).rstrip("."))
        if month and 1 <= day <= 31:
            year = NOW.year + (1 if month < NOW.month else 0)
            return f"{year:04d}-{month:02d}-{day:02d}", extract_time(fallback_text)

    return "", extract_time(fallback_text)


def _fetch_rendered_html(url, max_clicks=4):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        ))
        page.goto(url, wait_until="networkidle", timeout=30000)
        page.wait_for_selector('[data-hook="event-list-item"]', timeout=15000)

        for _ in range(max_clicks):
            btn = page.locator('[data-hook="load-more-button"]')
            if btn.count() == 0 or not btn.first.is_visible():
                break
            prev_count = page.locator('[data-hook="event-list-item"]').count()
            try:
                btn.first.click(timeout=4000)
                page.wait_for_timeout(1200)
                if page.locator('[data-hook="event-list-item"]').count() <= prev_count:
                    break
            except Exception:
                break

        html = page.content()
        browser.close()
        return html


def scrape():
    log("\n=== GARAGEN CLUB KÖLN (garagenclub.de) ===")
    try:
        html = _fetch_rendered_html(URL)
    except Exception as e:
        log(f"  [Garagen Club Fehler] {e}")
        return []

    soup = BeautifulSoup(html, "html.parser")
    items = soup.select('li[data-hook="event-list-item"]')
    log(f"  [Garagen Club] {len(items)} Events im DOM gefunden.")

    results = []
    seen = set()

    for item in items:
        title_el = item.select_one('[data-hook="ev-list-item-title"]')
        title = _clean(title_el.get_text(" ", strip=True)) if title_el else ""
        if not title:
            continue

        link_el = item.select_one('a[data-hook="ev-rsvp-button"][href]')
        ev_url = urljoin(URL, link_el["href"].strip()) if link_el else URL

        date_el = item.select_one('[data-hook="date"]')
        desc_el = item.select_one('[data-hook="ev-list-item-description"]')
        date_raw = date_el.get_text(" ", strip=True) if date_el else ""
        desc = _clean(desc_el.get_text(" ", strip=True)) if desc_el else ""

        date_str, time_str = _parse_date_and_time(date_raw, desc)
        if not is_valid_event_date(date_str):
            log(f"  [Garagen Datum-Skip] {title} | raw='{date_raw}' -> '{date_str}'")
            continue

        blob = "\n".join(x for x in (title, desc) if x)
        low_blob = blob.lower()

        if any(w in low_blob for w in ("abgesagt", "cancelled", "ausverkauft", "sold out")):
            log(f"  [Garagen Status-Skip] {date_str} | {title}")
            continue
        if any(bad in low_blob for bad in STRICT_BLACKLIST):
            log(f"  [Garagen Blacklist-Skip] {date_str} | {title}")
            continue

        matched, hits = check_match(blob, title=title)
        if not matched:
            log(f"  [Garagen Match-Skip] {date_str} | {title}")
            continue

        tags_list = list(dict.fromkeys(hits))
        is_party = bool(_PARTY_RE.search(title))
        if is_party and "party" not in [t.lower() for t in tags_list]:
            tags_list.append("party")

        key = (date_str, title.lower())
        if key in seen:
            continue
        seen.add(key)

        entry = {
            "date": date_str,
            "time": time_str,
            "title": title[:160],
            "venue": "Garagen Club",
            "city": "Köln",
            "tags": ", ".join(tags_list)[:120],
            "source": "garagenclub.de",
            "url": ev_url,
        }
        if is_party:
            entry["type"] = "PARTY"

        log(f"  [Garagen Club] {entry['date']} | {entry['title']} -> TREFFER ({entry['tags']})")
        results.append(entry)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
