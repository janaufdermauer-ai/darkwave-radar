import random
import re
import time
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from common import (
    HEADERS,
    STRICT_BLACKLIST,
    check_match,
    extract_date,
    extract_time,
    is_valid_event_date,
    log,
)

URL = "https://www.livemusichall.de/veranstaltungen"

_MONTHS = {
    "jan": "01", "januar": "01",
    "feb": "02", "februar": "02",
    "mär": "03", "maerz": "03", "märz": "03",
    "apr": "04", "april": "04",
    "mai": "05",
    "jun": "06", "juni": "06",
    "jul": "07", "juli": "07",
    "aug": "08", "august": "08",
    "sep": "09", "sept": "09", "september": "09",
    "okt": "10", "oktober": "10",
    "nov": "11", "november": "11",
    "dez": "12", "dezember": "12",
}

_WIX_DATE_RE = re.compile(
    r"(\d{1,2})\.\s*([A-Za-zäöüÄÖÜ]+)\.?\s*(20\d{2})(?:,\s*(\d{1,2}:\d{2}))?",
    re.I,
)
_BEGINN_RE = re.compile(r"\bBeginn\s*:\s*(\d{1,2}:\d{2})\b", re.I)
_PARTY_KEYWORDS = ("party", "dj", "clubnacht", "dance", "disco", "aftershow")
_RELOCATED_MARKERS = (
    "verlegt in",
    "im helios37",
    "in den garagen",
    "kölner philharmonie",
    "kölner philarmonie",
    "in die kantine",
    "in der kantine",
)

_SESSION = requests.Session()
_SESSION.headers.update(HEADERS)


def _find_event_frame(page):
    """Findet das Frame (Hauptseite oder Wix-iFrame), in dem die Event-Liste liegt."""
    for frame in page.frames:
        try:
            if frame.locator('li[data-hook="event-list-item"]').count() > 0:
                return frame
        except Exception:
            continue
    return page.main_frame


def _fetch_overview_html(attempts=2):
    """Lädt livemusichall.de/veranstaltungen mit Playwright und klickt 'Mehr laden' durch."""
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
                    log(f"  [Live Music Hall] Navigation-Hinweis: {nav_err}")

                page.wait_for_selector('li[data-hook="event-list-item"]', timeout=15000)
                page.wait_for_timeout(1500)

                # Cookie-Banner in allen Frames schließen
                for frame in page.frames:
                    for label in ("Alle akzeptieren", "Akzeptieren", "Alle zulassen", "Zustimmen", "Schließen"):
                        try:
                            cbtn = frame.get_by_role("button", name=re.compile(label, re.I))
                            if cbtn.count() > 0 and cbtn.first.is_visible():
                                cbtn.first.click(timeout=2000)
                                page.wait_for_timeout(400)
                        except Exception:
                            pass

                target_frame = _find_event_frame(page)

                for step in range(1, 21):
                    page.evaluate("window.scrollBy(0, 1400)")
                    page.wait_for_timeout(500)

                    btn = target_frame.locator('button[data-hook="load-more-button"]')
                    if btn.count() == 0:
                        btn = target_frame.get_by_role("button", name=re.compile(r"Mehr laden", re.I))

                    if btn.count() == 0:
                        log(f"  [Live Music Hall] Kein 'Mehr laden'-Button mehr (nach {step - 1} Klicks).")
                        break

                    prev_count = target_frame.locator('li[data-hook="event-list-item"]').count()
                    try:
                        btn.first.scroll_into_view_if_needed(timeout=4000)
                        btn.first.click(force=True, timeout=5000)
                        target_frame.wait_for_function(
                            f'document.querySelectorAll(\'li[data-hook="event-list-item"]\').length > {prev_count}',
                            timeout=8000,
                        )
                        new_count = target_frame.locator('li[data-hook="event-list-item"]').count()
                        log(f"  [Live Music Hall] Mehr laden #{step}: {prev_count} -> {new_count} Items")
                    except Exception as click_err:
                        log(f"  [Live Music Hall] Mehr laden Stopp bei Schritt {step}: {click_err}")
                        break

                html = target_frame.content()
                if target_frame != page.main_frame:
                    html += "\n" + page.main_frame.content()

                browser.close()
                return html
        except Exception as e:
            last_err = e
            log(f"  [Live Music Hall] Versuch {attempt}/{attempts} fehlgeschlagen: {e}")
            if attempt < attempts:
                time.sleep(3)

    raise RuntimeError(f"Playwright-Fehler Live Music Hall: {last_err}")


def _parse_wix_date_parts(raw_text, fallback_year=2026):
    m = _WIX_DATE_RE.search(raw_text)
    if m:
        day = int(m.group(1))
        month = _MONTHS.get(m.group(2).lower().rstrip("."))
        year = int(m.group(3))
        if month and 1 <= day <= 31:
            date_str = f"{year}-{month}-{day:02d}"
            if is_valid_event_date(date_str):
                return date_str, (m.group(4) or extract_time(raw_text))

    iso = extract_date(raw_text)
    if is_valid_event_date(iso):
        return iso, extract_time(raw_text)

    short_m = re.search(r"(\d{1,2})\.\s*([A-Za-zäöüÄÖÜ]+)\.", raw_text)
    if short_m:
        day = int(short_m.group(1))
        month = _MONTHS.get(short_m.group(2).lower().rstrip("."))
        if month and 1 <= day <= 31:
            for yr in (fallback_year, fallback_year + 1):
                candidate = f"{yr}-{month}-{day:02d}"
                if is_valid_event_date(candidate):
                    return candidate, extract_time(raw_text)

    return "", ""


def _fetch_detail_data(detail_url):
    """Liest [data-hook='event-full-date'], [data-hook='event-full-location'] und [data-hook='about-section'] aus."""
    if not detail_url or "/event-details/" not in detail_url:
        return "", "", ""
    try:
        time.sleep(random.uniform(0.7, 1.3))
        r = _SESSION.get(detail_url, timeout=12)
        if not r.ok:
            return "", "", ""
        r.encoding = "utf-8"
        dsoup = BeautifulSoup(r.text, "html.parser")

        date_el = dsoup.select_one('[data-hook="event-full-date"]')
        loc_el = dsoup.select_one('[data-hook="event-full-location"]')
        about_el = dsoup.select_one('[data-hook="about-section"]')

        full_date = " ".join(date_el.get_text(" ", strip=True).split()) if date_el else ""
        full_loc = " ".join(loc_el.get_text(" ", strip=True).split()) if loc_el else ""
        about_txt = " ".join(about_el.get_text(" ", strip=True).split()) if about_el else ""
        return full_date, full_loc, about_txt
    except Exception:
        return "", "", ""


def _is_in_live_music_hall(title, location_text):
    """Filtert ausgelagerte Konzerte (z. B. Philharmonie, Kantine, Garagen, Helios37) aus."""
    t_low = title.lower()
    if any(marker in t_low for marker in _RELOCATED_MARKERS):
        return False
    if location_text:
        loc_low = location_text.lower()
        if "live music hall" not in loc_low and "lichtstraße 30" not in loc_low:
            return False
    return True


def _build_tags_str(hits, title, desc, time_str, raw_date=""):
    tags_list = list(dict.fromkeys(hits))

    start_hour = -1
    if time_str and ":" in time_str:
        try:
            start_hour = int(time_str.split(":", 1)[0])
        except ValueError:
            start_hour = -1

    ends_late = False
    all_times = re.findall(r"\b(\d{1,2}):\d{2}\b", raw_date)
    if len(all_times) >= 2:
        try:
            end_hour = int(all_times[-1])
            ends_late = 0 <= end_hour <= 6
        except ValueError:
            ends_late = False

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
    log("\n=== LIVE MUSIC HALL KÖLN (livemusichall.de) ===")
    try:
        html = _fetch_overview_html(attempts=2)
    except Exception as e:
        log(f"  [Live Music Hall Playwright-Fehler] {e}")
        return []

    soup = BeautifulSoup(html, "html.parser")
    items = soup.select('li[data-hook="event-list-item"]')
    log(f"  [Live Music Hall] {len(items)} event-list-item Elemente insgesamt geladen.")

    results = []
    seen = set()

    for item in items:
        title_el = item.select_one('[data-hook="ev-list-item-title"]')
        date_el = item.select_one('[data-hook="date"]') or item.select_one('[data-hook="ev-full-date-location"]')
        loc_el = item.select_one('[data-hook="ev-full-date-location"]') or item.select_one('[data-hook="location"]')
        desc_el = item.select_one('[data-hook="ev-list-item-description"]')
        link_el = (
            item.select_one('a[href*="/event-details/"][href]')
            or item.select_one('a[data-hook="ev-rsvp-button"][href]')
            or item.select_one('a[href*="/events/"][href]')
        )

        title = " ".join(title_el.get_text(" ", strip=True).split()) if title_el else ""
        raw_date = " ".join(date_el.get_text(" ", strip=True).split()) if date_el else ""
        raw_loc = " ".join(loc_el.get_text(" ", strip=True).split()) if loc_el else ""
        desc = " ".join(desc_el.get_text(" ", strip=True).split()) if desc_el else ""
        ev_url = urljoin(URL, link_el["href"].strip()) if link_el else URL

        if not title or not raw_date:
            continue

        if any(w in f"{title} {desc}".lower() for w in ("wird verlegt", "verlegt auf", "abgesagt", "cancelled")):
            continue

        if not _is_in_live_music_hall(title, raw_loc):
            continue

        # Offensichtliche Blacklist-Einträge schon vor dem Detail-Request überspringen
        if any(bad in f"{title} {desc}".lower() for bad in STRICT_BLACKLIST):
            continue

        # Detailseite abrufen für [data-hook="about-section"] (Genre-Infos, Support, Beginn)
        detail_date, detail_loc, about_text = _fetch_detail_data(ev_url)
        effective_date_raw = detail_date or raw_date
        effective_loc = detail_loc or raw_loc

        if not _is_in_live_music_hall(title, effective_loc):
            continue

        date_str, time_str = _parse_wix_date_parts(effective_date_raw)
        if not is_valid_event_date(date_str):
            continue

        full_desc = f"{desc}\n{about_text}".strip()
        m_beginn = _BEGINN_RE.search(full_desc)
        if m_beginn:
            time_str = m_beginn.group(1)

        matched, hits = check_match(f"{title}\n{full_desc}")
        if not matched:
            continue

        key = (date_str, title.lower())
        if key in seen:
            continue
        seen.add(key)

        tags_str = _build_tags_str(hits, title, full_desc, time_str, effective_date_raw)
        log(f"  [Live Music Hall] {date_str} | {title} -> TREFFER ({tags_str})")
        results.append({
            "date": date_str,
            "time": time_str,
            "title": title[:160],
            "venue": "Live Music Hall",
            "city": "Köln",
            "tags": tags_str,
            "source": "livemusichall.de",
            "url": ev_url,
        })

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
