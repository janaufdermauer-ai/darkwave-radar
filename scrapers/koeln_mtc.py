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

URL = "https://www.mtc-cologne.de/live-shows"

_MONTHS = {
    "jan": "01", "januar": "01",
    "feb": "02", "februar": "02",
    "mär": "03", "maerz": "03", "märz": "03", "mar": "03",
    "apr": "04", "april": "04",
    "mai": "05", "may": "05",
    "jun": "06", "juni": "06",
    "jul": "07", "juli": "07",
    "aug": "08", "august": "08",
    "sep": "09", "sept": "09", "september": "09",
    "okt": "10", "oktober": "10", "oct": "10",
    "nov": "11", "november": "11",
    "dez": "12", "dezember": "12", "dec": "12",
}

_PARTY_KEYWORDS = ("party", "dj", "clubnacht", "dance", "disco", "aftershow")
_YEAR_RE = re.compile(r"\b(202\d)\b")
_TIME_RANGE_RE = re.compile(r"\b(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})\b")
_SINGLE_TIME_RE = re.compile(r"\b(\d{1,2}:\d{2})\b")


def _find_widget_frame(page):
    """Findet das Frame (Hauptseite oder Event-Calendar-App iFrame), in dem die MTC-Kacheln liegen."""
    for frame in page.frames:
        try:
            if frame.locator(".calendar-list-event__header").count() > 0:
                return frame
        except Exception:
            continue
    return page.main_frame


def _fetch_expanded_widget_html(attempts=2):
    """Lädt mtc-cologne.de/live-shows und klappt alle Event-Kacheln auf, um die Langbeschreibung zu laden."""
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
                    page.goto(URL, wait_until="domcontentloaded", timeout=25000)
                except Exception as nav_err:
                    log(f"  [MTC Cologne] Navigation-Hinweis: {nav_err}")

                # Warten, bis das Event-Calendar-Widget gerendert ist
                widget_ready = False
                for _ in range(25):
                    for frame in page.frames:
                        try:
                            if frame.locator(".calendar-list-event__header").count() > 0:
                                widget_ready = True
                                break
                        except Exception:
                            continue
                    if widget_ready:
                        break
                    page.wait_for_timeout(500)

                if not widget_ready:
                    raise RuntimeError("Event-Calendar-Widget (.calendar-list-event__header) nicht gefunden.")

                # Cookie-Banner schließen, falls vorhanden
                for frame in page.frames:
                    for label in ("Alle akzeptieren", "Akzeptieren", "Alle zulassen", "Zustimmen"):
                        try:
                            cbtn = frame.get_by_role("button", name=re.compile(label, re.I))
                            if cbtn.count() > 0 and cbtn.first.is_visible():
                                cbtn.first.click(timeout=2000)
                                page.wait_for_timeout(300)
                        except Exception:
                            pass

                target_frame = _find_widget_frame(page)

                # Einmal nach unten scrollen, falls das Widget Lazy-Loading nutzt
                for _ in range(4):
                    page.evaluate("window.scrollBy(0, 1200)")
                    page.wait_for_timeout(400)

                # Alle noch geschlossenen Kacheln aufklicken, damit long-description im DOM erscheint
                headers = target_frame.locator(".calendar-list-event__header")
                total = headers.count()
                log(f"  [MTC Cologne] {total} Event-Kacheln im Widget gefunden.")

                for idx in range(total):
                    hdr = headers.nth(idx)
                    try:
                        cls = hdr.get_attribute("class") or ""
                        if "calendar-list-event__header--open" not in cls:
                            hdr.scroll_into_view_if_needed(timeout=2000)
                            hdr.click(force=True, timeout=3000)
                            page.wait_for_timeout(150)
                    except Exception:
                        continue

                page.wait_for_timeout(500)
                html = target_frame.content()
                browser.close()
                return html
        except Exception as e:
            last_err = e
            log(f"  [MTC Cologne] Versuch {attempt}/{attempts} fehlgeschlagen: {e}")
            if attempt < attempts:
                time.sleep(3)

    raise RuntimeError(f"Playwright-Fehler MTC Cologne: {last_err}")


def _resolve_date(day_raw, month_raw, text_blob):
    """Baut YYYY-MM-DD aus Tag/Monat der Kachel und ermittelt das passende Jahr aus Text oder Gültigkeit."""
    try:
        day = int(re.sub(r"\D", "", day_raw))
    except ValueError:
        return ""

    month = _MONTHS.get(month_raw.strip().lower().rstrip("."))
    if not month or not (1 <= day <= 31):
        return ""

    # 1. Explizites Jahr im Titel oder Beschreibungstext suchen (z. B. "Germany 2027 Tour" oder "13.04.-17.04.2027")
    years_in_text = [int(y) for y in _YEAR_RE.findall(text_blob)]
    for yr in dict.fromkeys(years_in_text):
        candidate = f"{yr}-{month}-{day:02d}"
        if is_valid_event_date(candidate):
            return candidate

    # 2. Fallback: aktuelles oder nächstes Jahr anhand von is_valid_event_date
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


def _build_tags_str(hits, title, desc, start_time, ends_late):
    tags_list = list(dict.fromkeys(hits))
    start_hour = -1
    if start_time and ":" in start_time:
        try:
            start_hour = int(start_time.split(":", 1)[0])
        except ValueError:
            start_hour = -1

    blob_lower = f"{title} {desc}".lower()
    is_party = (
        (start_hour >= 22 or 0 <= start_hour <= 4)
        or ends_late
        or any(w in blob_lower for w in _PARTY_KEYWORDS)
    )
    if is_party and "party" not in [t.lower() for t in tags_list]:
        tags_list.append("party")

    return ", ".join(tags_list)[:120]


def scrape():
    log("\n=== MTC COLOGNE (mtc-cologne.de) ===")
    try:
        html = _fetch_expanded_widget_html(attempts=2)
    except Exception as e:
        log(f"  [MTC Cologne Fehler] {e}")
        return []

    soup = BeautifulSoup(html, "html.parser")
    headers = soup.select(".calendar-list-event__header")

    results = []
    seen = set()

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

        # Direkt folgendes Collapse-Geschwisterelement nach der aufgeklappten Langbeschreibung durchsuchen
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

        key = (date_str, title.lower())
        if key in seen:
            continue
        seen.add(key)

        tags_str = _build_tags_str(hits, title, full_desc, start_time, ends_late)
        log(f"  [MTC Cologne] {date_str} | {title} -> TREFFER ({tags_str})")
        results.append({
            "date": date_str,
            "time": start_time,
            "title": title[:160],
            "venue": "MTC",
            "city": "Köln",
            "tags": tags_str,
            "source": "mtc-cologne.de",
            "url": URL,
        })

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
