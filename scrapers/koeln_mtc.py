import re
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from common import (
    HEADERS,
    STRICT_BLACKLIST,
    check_match,
    is_valid_event_date,
    log,
)

LIVE_URL = "https://www.mtc-cologne.de/live-shows"
PARTY_URL = "https://www.mtc-cologne.de/about"

_MONTHS = {
    "jan": "01", "januar": "01", "january": "01",
    "feb": "02", "februar": "02", "february": "02",
    "mär": "03", "maerz": "03", "märz": "03", "mar": "03", "march": "03",
    "apr": "04", "april": "04",
    "mai": "05", "may": "05",
    "jun": "06", "juni": "06", "june": "06",
    "jul": "07", "juli": "07", "july": "07",
    "aug": "08", "august": "08",
    "sep": "09", "sept": "09", "september": "09",
    "okt": "10", "oktober": "10", "oct": "10", "october": "10",
    "nov": "11", "november": "11",
    "dez": "12", "dezember": "12", "dec": "12", "december": "12",
}

_PARTY_KEYWORDS = ("party", "dj", "clubnacht", "dance", "disco", "aftershow")
_YEAR_RE = re.compile(r"\b(202\d)\b")
_TIME_RANGE_RE = re.compile(r"\b(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})\b")
_SINGLE_TIME_RE = re.compile(r"\b(\d{1,2}:\d{2})\b")
_EN_ORDINAL_DATE_RE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-zäöüÄÖÜ]+)\.?\b", re.I)


def _find_widget_frame(page, selector):
    for frame in page.frames:
        try:
            if frame.locator(selector).count() > 0:
                return frame
        except Exception:
            continue
    return page.main_frame


def _wait_for_selector_any_frame(page, selector, retries=15):
    for _ in range(retries):
        for frame in page.frames:
            try:
                if frame.locator(selector).count() > 0:
                    return True
            except Exception:
                continue
        page.wait_for_timeout(300)
    return False


def _dismiss_cookies(page):
    for frame in page.frames:
        for label in ("Alle akzeptieren", "Akzeptieren", "Alle zulassen", "Zustimmen"):
            try:
                cbtn = frame.get_by_role("button", name=re.compile(label, re.I))
                if cbtn.count() > 0 and cbtn.first.is_visible():
                    cbtn.first.click(timeout=1000)
                    page.wait_for_timeout(150)
            except Exception:
                pass


def _resolve_date(day_raw, month_raw, text_blob):
    try:
        day = int(re.sub(r"\D", "", day_raw))
    except ValueError:
        return ""

    month = _MONTHS.get(month_raw.strip().lower().rstrip("."))
    if not month or not (1 <= day <= 31):
        return ""

    years_in_text = [int(y) for y in _YEAR_RE.findall(text_blob)]
    for yr in dict.fromkeys(years_in_text):
        candidate = f"{yr}-{month}-{day:02d}"
        if is_valid_event_date(candidate):
            return candidate

    for yr in (2026, 2027, 2028):
        candidate = f"{yr}-{month}-{day:02d}"
        if is_valid_event_date(candidate):
            return candidate

    return ""


def _parse_time_range(time_raw):
    m_range = _TIME_RANGE_RE.search(time_raw)
    if m_range:
        start_str, end_str = m_range.group(1), m_range.group(2)
        try:
            end_hour = int(end_str.split(":", 1)[0])
            ends_late = 0 <= end_hour <= 6
        except ValueError:
            ends_late = False
        return start_str, ends_late

    m_single = _SINGLE_TIME_RE.search(time_raw)
    return (m_single.group(1) if m_single else ""), False


def _build_tags_str(hits, title, desc, start_time, ends_late, force_party=False):
    tags_list = list(dict.fromkeys(hits))
    start_hour = -1
    if start_time and ":" in start_time:
        try:
            start_hour = int(start_time.split(":", 1)[0])
        except ValueError:
            start_hour = -1

    blob_lower = f"{title} {desc}".lower()
    is_party = (
        force_party
        or (start_hour >= 22 or 0 <= start_hour <= 4)
        or ends_late
        or any(w in blob_lower for w in _PARTY_KEYWORDS)
    )
    if is_party and "party" not in [t.lower() for t in tags_list]:
        tags_list.append("party")

    return ", ".join(tags_list)[:120]


def _scrape_live_on_page(page):
    """Lädt und parst live-shows – klickt NUR relevante zukünftige Kacheln auf."""
    try:
        page.goto(LIVE_URL, wait_until="domcontentloaded", timeout=15000)
    except Exception as nav_err:
        log(f"  [MTC Live] Navigation-Hinweis: {nav_err}")

    if not _wait_for_selector_any_frame(page, ".calendar-list-event__header"):
        log("  [MTC Live] Event-Calendar-Widget nicht gefunden.")
        return []

    _dismiss_cookies(page)
    target_frame = _find_widget_frame(page, ".calendar-list-event__header")

    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    page.wait_for_timeout(300)

    # 1. Erst alle geschlossenen Kacheln blitzschnell per BeautifulSoup vorfiltern
    initial_soup = BeautifulSoup(target_frame.content(), "html.parser")
    initial_headers = initial_soup.select(".calendar-list-event__header")
    log(f"  [MTC Live] {len(initial_headers)} Event-Kacheln gefunden.")

    indices_to_open = []
    for idx, hdr in enumerate(initial_headers):
        cls = " ".join(hdr.get("class") or [])
        if "calendar-list-event__header--open" in cls:
            continue

        name_el = hdr.select_one(".calendar-list-event__name")
        day_el = hdr.select_one(".calendar-list-event__date__day")
        month_el = hdr.select_one(".calendar-list-event__date__month")
        short_el = hdr.select_one(".calendar-list-event__short-description")

        title = " ".join(name_el.get_text(" ", strip=True).split()) if name_el else ""
        day_raw = day_el.get_text(strip=True) if day_el else ""
        month_raw = month_el.get_text(strip=True) if month_el else ""
        short_desc = " ".join(short_el.get_text(" ", strip=True).split()) if short_el else ""

        if not title or not day_raw or not month_raw:
            continue

        preview_low = f"{title} {short_desc}".lower()
        if any(w in preview_low for w in ("abgesagt", "fällt aus", "cancelled", "verlegt")):
            continue
        if any(b in preview_low for b in STRICT_BLACKLIST):
            continue

        # Vergangene Termine sofort überspringen, ohne im Browser zu klicken!
        if not is_valid_event_date(_resolve_date(day_raw, month_raw, f"{title}\n{short_desc}")):
            continue

        indices_to_open.append(idx)

    # 2. Nur noch die gültigen Zukunftstermine im Browser öffnen (mit kurzem Timeout)
    headers = target_frame.locator(".calendar-list-event__header")
    for idx in indices_to_open:
        try:
            headers.nth(idx).click(force=True, timeout=400)
            page.wait_for_timeout(20)
        except Exception:
            continue

    if indices_to_open:
        page.wait_for_timeout(120)

    soup = BeautifulSoup(target_frame.content(), "html.parser")
    found = []

    for hdr in soup.select(".calendar-list-event__header"):
        name_el = hdr.select_one(".calendar-list-event__name")
        day_el = hdr.select_one(".calendar-list-event__date__day")
        month_el = hdr.select_one(".calendar-list-event__date__month")
        short_el = hdr.select_one(".calendar-list-event__short-description")
        time_el = hdr.select_one(".calendar-list-event__time")

        title = " ".join(name_el.get_text(" ", strip=True).split()) if name_el else ""
        day_raw = day_el.get_text(strip=True) if day_el else ""
        month_raw = month_el.get_text(strip=True) if month_el else ""
        short_desc = " ".join(short_el.get_text(" ", strip=True).split()) if short_el else ""
        time_raw = " ".join(time_el.get_text(" ", strip=True).split()) if time_el else ""

        long_desc = ""
        sibling = hdr.find_next_sibling()
        if sibling:
            long_el = sibling.select_one(".calendar-event-details__long-description")
            if long_el:
                long_desc = " ".join(long_el.get_text(" ", strip=True).split())

        full_desc = long_desc or short_desc
        if not title or not day_raw or not month_raw:
            continue

        if any(w in f"{title} {full_desc}".lower() for w in ("abgesagt", "fällt aus", "cancelled", "verlegt")):
            continue

        date_str = _resolve_date(day_raw, month_raw, f"{title}\n{full_desc}")
        if not is_valid_event_date(date_str):
            continue

        start_time, ends_late = _parse_time_range(time_raw)
        matched, hits = check_match(f"{title}\n{full_desc}", title=title)
        if not matched:
            continue

        tags_str = _build_tags_str(hits, title, full_desc, start_time, ends_late, force_party=False)
        ev_type = "party" if "party" in tags_str.lower() else "concert"

        found.append({
            "date": date_str,
            "time": start_time,
            "title": title[:160],
            "venue": "MTC",
            "city": "Köln",
            "type": ev_type,
            "tags": tags_str,
            "source": "mtc-cologne.de",
            "url": LIVE_URL,
        })

    return found


def _scrape_party_on_page(page):
    """Lädt /about und parst die Board-Kacheln direkt aus der Übersicht ohne Klicken."""
    try:
        page.goto(PARTY_URL, wait_until="domcontentloaded", timeout=15000)
    except Exception as nav_err:
        log(f"  [MTC Party] Navigation-Hinweis: {nav_err}")

    if not _wait_for_selector_any_frame(page, ".calendar-board-event__container"):
        log("  [MTC Party] Keine Board-Kacheln auf /about gefunden.")
        return []

    _dismiss_cookies(page)
    target_frame = _find_widget_frame(page, ".calendar-board-event__container")

    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    page.wait_for_timeout(300)

    soup = BeautifulSoup(target_frame.content(), "html.parser")
    cards = soup.select(".calendar-board-event__container")
    log(f"  [MTC Party] {len(cards)} Party-Kacheln auf /about geladen.")

    found = []
    for card in cards:
        h2 = card.select_one(".calendar-board-event__content h2") or card.find("h2")
        sub_p = card.select_one(".calendar-board-event__content p")
        time_span = card.select_one(".calendar-board-event__time span") or card.select_one(".calendar-board-event__time")

        title = " ".join(h2.get_text(" ", strip=True).split()) if h2 else ""
        short_desc = " ".join(sub_p.get_text(" ", strip=True).split()) if sub_p else ""
        time_raw = " ".join(time_span.get_text(" ", strip=True).split()) if time_span else ""

        if not title:
            continue

        preview_blob = f"{title}\n{short_desc}"
        if any(w in preview_blob.lower() for w in ("abgesagt", "fällt aus", "cancelled", "verlegt")):
            continue
        if any(bad in preview_blob.lower() for bad in STRICT_BLACKLIST):
            continue

        # Erst Datum prüfen, bevor teure Bandcamp-Lookups laufen!
        date_str = ""
        m_en = _EN_ORDINAL_DATE_RE.search(time_raw) or _EN_ORDINAL_DATE_RE.search(short_desc)
        if m_en:
            date_str = _resolve_date(m_en.group(1), m_en.group(2), preview_blob)

        if not is_valid_event_date(date_str):
            continue

        matched, hits = check_match(preview_blob, title=title)
        if not matched:
            continue

        start_time, ends_late = _parse_time_range(time_raw)
        found.append({
            "date": date_str,
            "time": start_time,
            "title": title[:160],
            "venue": "MTC",
            "city": "Köln",
            "type": "party",
            "tags": _build_tags_str(hits, title, short_desc, start_time, ends_late, force_party=True),
            "source": "mtc-cologne.de",
            "url": PARTY_URL,
        })

    return found


def scrape():
    log("\n=== MTC COLOGNE (mtc-cologne.de) ===")
    items = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=HEADERS.get("User-Agent", ""),
                locale="de-DE",
                viewport={"width": 1280, "height": 2000},
            )
            page = context.new_page()
            page.set_default_timeout(12000)

            items.extend(_scrape_live_on_page(page))
            items.extend(_scrape_party_on_page(page))

            browser.close()
    except Exception as e:
        log(f"  [MTC Cologne Playwright-Fehler] {e}")

    results = []
    seen = set()
    for ev in items:
        key = (ev["date"], ev["title"].lower())
        if key in seen:
            continue
        seen.add(key)
        log(f"  [MTC Cologne] {ev['date']} | {ev['title']} -> TREFFER ({ev['tags']})")
        results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
