import re
import time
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

_PARTY_KEYWORDS = ("party", "dj", "clubnacht", "dance", "disco", "aftershow", "unicorn")
_YEAR_RE = re.compile(r"\b(202\d)\b")
_TIME_RANGE_RE = re.compile(r"\b(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})\b")
_SINGLE_TIME_RE = re.compile(r"\b(\d{1,2}:\d{2})\b")
_EN_ORDINAL_DATE_RE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-zäöüÄÖÜ]+)\.?\b", re.I)


def _find_widget_frame(page, selector):
    """Findet das Frame (Hauptseite oder iFrame), in dem der übergebene Selektor liegt."""
    for frame in page.frames:
        try:
            if frame.locator(selector).count() > 0:
                return frame
        except Exception:
            continue
    return page.main_frame


def _wait_for_selector_any_frame(page, selector, retries=25):
    for _ in range(retries):
        for frame in page.frames:
            try:
                if frame.locator(selector).count() > 0:
                    return True
            except Exception:
                continue
        page.wait_for_timeout(500)
    return False


def _dismiss_cookies(page):
    for frame in page.frames:
        for label in ("Alle akzeptieren", "Akzeptieren", "Alle zulassen", "Zustimmen"):
            try:
                cbtn = frame.get_by_role("button", name=re.compile(label, re.I))
                if cbtn.count() > 0 and cbtn.first.is_visible():
                    cbtn.first.click(timeout=2000)
                    page.wait_for_timeout(300)
            except Exception:
                pass


def _resolve_date(day_raw, month_raw, text_blob):
    """Baut YYYY-MM-DD aus Tag/Monat und ermittelt das passende Jahr aus Text oder Gültigkeit."""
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
    """Extrahiert Startzeit (HH:MM) und prüft, ob die Endzeit in die Nacht hineinragt."""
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


def _fetch_live_shows_html(attempts=2):
    """Lädt mtc-cologne.de/live-shows und klappt alle Event-Kacheln auf."""
    last_err = None
    for attempt in range(1, attempts + 1):
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context(
                    user_agent=HEADERS.get("User-Agent", ""),
                    locale="de-DE",
                    viewport={"width": 1280, "height": 2000},
                )
                page = context.new_page()
                page.set_default_timeout(20000)

                try:
                    page.goto(LIVE_URL, wait_until="domcontentloaded", timeout=25000)
                except Exception as nav_err:
                    log(f"  [MTC Live] Navigation-Hinweis: {nav_err}")

                if not _wait_for_selector_any_frame(page, ".calendar-list-event__header"):
                    raise RuntimeError("Event-Calendar-Widget (.calendar-list-event__header) nicht gefunden.")

                _dismiss_cookies(page)
                target_frame = _find_widget_frame(page, ".calendar-list-event__header")

                for _ in range(4):
                    page.evaluate("window.scrollBy(0, 1200)")
                    page.wait_for_timeout(400)

                headers = target_frame.locator(".calendar-list-event__header")
                total = headers.count()
                log(f"  [MTC Live] {total} Event-Kacheln im Widget gefunden.")

                for idx in range(total):
                    hdr = headers.nth(idx)
                    try:
                        cls = hdr.get_attribute("class") or ""
                        if "calendar-list-event__header--open" not in cls:
                            hdr.scroll_into_view_if_needed(timeout=2000)
                            hdr.click(force=True, timeout=3000)
                            page.wait_for_timeout(120)
                    except Exception:
                        continue

                page.wait_for_timeout(400)
                html = target_frame.content()
                browser.close()
                return html
        except Exception as e:
            last_err = e
            log(f"  [MTC Live] Versuch {attempt}/{attempts} fehlgeschlagen: {e}")
            if attempt < attempts:
                time.sleep(3)

    raise RuntimeError(f"Playwright-Fehler MTC Live: {last_err}")


def _parse_live_shows(html):
    soup = BeautifulSoup(html, "html.parser")
    headers = soup.select(".calendar-list-event__header")
    found = []

    for hdr in headers:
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

        if any(bad in f"{title} {full_desc}".lower() for bad in STRICT_BLACKLIST):
            continue

        date_str = _resolve_date(day_raw, month_raw, f"{title}\n{full_desc}")
        if not is_valid_event_date(date_str):
            continue

        start_time, ends_late = _parse_time_range(time_raw)

        matched, hits = check_match(f"{title}\n{full_desc}")
        if not matched:
            continue

        found.append({
            "date": date_str,
            "time": start_time,
            "title": title[:160],
            "venue": "MTC",
            "city": "Köln",
            "tags": _build_tags_str(hits, title, full_desc, start_time, ends_late, force_party=False),
            "source": "mtc-cologne.de",
            "url": LIVE_URL,
        })

    return found


def _fetch_party_cards_with_details(attempts=2):
    """Lädt mtc-cologne.de/about und klickt Board-Kacheln an, um die Langbeschreibungen einzusammeln."""
    last_err = None
    for attempt in range(1, attempts + 1):
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context(
                    user_agent=HEADERS.get("User-Agent", ""),
                    locale="de-DE",
                    viewport={"width": 1280, "height": 2000},
                )
                page = context.new_page()
                page.set_default_timeout(20000)

                try:
                    page.goto(PARTY_URL, wait_until="domcontentloaded", timeout=25000)
                except Exception as nav_err:
                    log(f"  [MTC Party] Navigation-Hinweis: {nav_err}")

                if not _wait_for_selector_any_frame(page, ".calendar-board-event__container"):
                    log("  [MTC Party] Keine Board-Kacheln (.calendar-board-event__container) auf /about gefunden.")
                    browser.close()
                    return []

                _dismiss_cookies(page)
                target_frame = _find_widget_frame(page, ".calendar-board-event__container")

                for _ in range(4):
                    page.evaluate("window.scrollBy(0, 1200)")
                    page.wait_for_timeout(400)

                cards = target_frame.locator(".calendar-board-event__container")
                total = cards.count()
                log(f"  [MTC Party] {total} Party-Kacheln auf /about gefunden.")

                collected = []
                for idx in range(total):
                    card = cards.nth(idx)
                    try:
                        card_html = card.inner_html()
                    except Exception:
                        continue

                    # Falls beim Klicken ein Modal/Drawer aufgeht, den geöffneten Detailtext abgreifen
                    long_desc_text = ""
                    try:
                        card.scroll_into_view_if_needed(timeout=2000)
                        card.click(force=True, timeout=3000)
                        page.wait_for_timeout(250)
                        details = target_frame.locator(".calendar-event-details__long-description")
                        if details.count() > 0:
                            long_desc_text = details.last.inner_text().strip()
                    except Exception:
                        long_desc_text = ""

                    collected.append((card_html, long_desc_text))

                browser.close()
                return collected
        except Exception as e:
            last_err = e
            log(f"  [MTC Party] Versuch {attempt}/{attempts} fehlgeschlagen: {e}")
            if attempt < attempts:
                time.sleep(3)

    raise RuntimeError(f"Playwright-Fehler MTC Party: {last_err}")


def _parse_party_cards(card_entries):
    found = []

    for card_html, clicked_desc in card_entries:
        csoup = BeautifulSoup(card_html, "html.parser")
        h2 = csoup.select_one(".calendar-board-event__content h2") or csoup.find("h2")
        sub_p = csoup.select_one(".calendar-board-event__content p")
        time_span = csoup.select_one(".calendar-board-event__time span") or csoup.select_one(".calendar-board-event__time")

        title = " ".join(h2.get_text(" ", strip=True).split()) if h2 else ""
        short_desc = " ".join(sub_p.get_text(" ", strip=True).split()) if sub_p else ""
        time_raw = " ".join(time_span.get_text(" ", strip=True).split()) if time_span else ""

        # Falls bereits im DOM unter der Kachel eine Langbeschreibung steckt, ebenfalls mitnehmen
        inline_long = csoup.select_one(".calendar-event-details__long-description")
        inline_desc = " ".join(inline_long.get_text(" ", strip=True).split()) if inline_long else ""

        full_desc = " ".join(part for part in (short_desc, inline_desc, clicked_desc) if part).strip()
        if not title:
            continue

        if any(w in f"{title} {full_desc}".lower() for w in ("abgesagt", "fällt aus", "cancelled", "verlegt")):
            continue

        if any(bad in f"{title} {full_desc}".lower() for bad in STRICT_BLACKLIST):
            continue

        date_str = ""
        m_en = _EN_ORDINAL_DATE_RE.search(time_raw) or _EN_ORDINAL_DATE_RE.search(full_desc)
        if m_en:
            date_str = _resolve_date(m_en.group(1), m_en.group(2), f"{title}\n{full_desc}")

        if not is_valid_event_date(date_str):
            continue

        start_time, ends_late = _parse_time_range(time_raw)

        matched, hits = check_match(f"{title}\n{full_desc}")
        if not matched:
            continue

        found.append({
            "date": date_str,
            "time": start_time,
            "title": title[:160],
            "venue": "MTC",
            "city": "Köln",
            "tags": _build_tags_str(hits, title, full_desc, start_time, ends_late, force_party=True),
            "source": "mtc-cologne.de",
            "url": PARTY_URL,
        })

    return found


def scrape():
    log("\n=== MTC COLOGNE (mtc-cologne.de) ===")
    items = []

    try:
        live_html = _fetch_live_shows_html(attempts=2)
        items.extend(_parse_live_shows(live_html))
    except Exception as e:
        log(f"  [MTC Live Fehler] {e}")

    try:
        party_entries = _fetch_party_cards_with_details(attempts=2)
        items.extend(_parse_party_cards(party_entries))
    except Exception as e:
        log(f"  [MTC Party Fehler] {e}")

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
