import re
import time
from urllib.parse import urljoin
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

URLS = [
    ("https://www.livemusichall.de/veranstaltungen", False),
    ("https://www.livemusichall.de/parties", True),
]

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
_PARTY_KEYWORDS = ("party", "dj", "clubnacht", "dance", "disco", "aftershow")
_PARTY_INCLUDE_RE = re.compile(
    r"\b("
    r"depeche mode|darkwave|dark wave|post-?punk|coldwave|goth|gothic|"
    r"wave|synth|ebm|industrial|new wave|ndw|batcave|minimal|futurepop|"
    r"alternative|indie|grunge|shoegaze|psych|stoner|doom|fuzz|80'?s|90'?s"
    r")\b",
    re.I,
)
_PARTY_EXCLUDE_RE = re.compile(
    r"\b("
    r"mamma mia|disney|abifun|bravo|karneval|shrek|daytime|schlager|"
    r"hip[- ]?hop|rnb|r&b|reggaeton|ballermann|kinder|ü30|ü40|köln xxl|bed by 10pm"
    r")\b",
    re.I,
)
_RELOCATED_MARKERS = (
    "verlegt in",
    "im helios37",
    "in den garagen",
    "kölner philharmonie",
    "kölner philarmonie",
    "in die kantine",
    "in der kantine",
)


def _find_event_frame(page):
    for frame in page.frames:
        try:
            if frame.locator('li[data-hook="event-list-item"]').count() > 0:
                return frame
        except Exception:
            continue
    return page.main_frame


def _fetch_overview_html(url, attempts=2):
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
                page.set_default_timeout(15000)

                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=20000)
                except Exception as nav_err:
                    log(f"  [Live Music Hall] Navigation-Hinweis ({url}): {nav_err}")

                page.wait_for_selector('li[data-hook="event-list-item"]', timeout=12000)
                page.wait_for_timeout(600)

                for frame in page.frames:
                    for label in ("Alle akzeptieren", "Akzeptieren", "Alle zulassen", "Zustimmen", "Schließen"):
                        try:
                            cbtn = frame.get_by_role("button", name=re.compile(label, re.I))
                            if cbtn.count() > 0 and cbtn.first.is_visible():
                                cbtn.first.click(timeout=1500)
                                page.wait_for_timeout(150)
                        except Exception:
                            pass

                target_frame = _find_event_frame(page)

                for step in range(1, 21):
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    page.wait_for_timeout(250)

                    btn = target_frame.locator('button[data-hook="load-more-button"]')
                    if btn.count() == 0:
                        btn = target_frame.get_by_role("button", name=re.compile(r"Mehr laden", re.I))

                    if btn.count() == 0:
                        log(f"  [Live Music Hall] Kein 'Mehr laden'-Button mehr ({url}, nach {step - 1} Klicks).")
                        break

                    prev_count = target_frame.locator('li[data-hook="event-list-item"]').count()
                    try:
                        btn.first.click(force=True, timeout=4000)
                        target_frame.wait_for_function(
                            f'document.querySelectorAll(\'li[data-hook="event-list-item"]\').length > {prev_count}',
                            timeout=6000,
                        )
                        new_count = target_frame.locator('li[data-hook="event-list-item"]').count()
                        log(f"  [Live Music Hall] Mehr laden #{step} ({url}): {prev_count} -> {new_count} Items")
                    except Exception as click_err:
                        log(f"  [Live Music Hall] Mehr laden Stopp bei Schritt {step} ({url}): {click_err}")
                        break

                html = target_frame.content()
                if target_frame != page.main_frame:
                    html += "\n" + page.main_frame.content()

                browser.close()
                return html
        except Exception as e:
            last_err = e
            log(f"  [Live Music Hall] Versuch {attempt}/{attempts} fehlgeschlagen ({url}): {e}")
            if attempt < attempts:
                time.sleep(2)

    raise RuntimeError(f"Playwright-Fehler Live Music Hall ({url}): {last_err}")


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


def _is_in_live_music_hall(title, location_text, is_party_page=False):
    t_low = title.lower()
    if any(marker in t_low for marker in _RELOCATED_MARKERS):
        return False
    if is_party_page:
        return True
    if location_text:
        loc_low = location_text.lower()
        if "live music hall" not in loc_low and "lichtstraße 30" not in loc_low:
            return False
    return True


def _build_tags_str(hits, title, desc, time_str, is_party_page=False):
    tags_list = list(dict.fromkeys(hits))
    start_hour = -1
    if time_str and ":" in time_str:
        try:
            start_hour = int(time_str.split(":", 1)[0])
        except ValueError:
            start_hour = -1

    blob_lower = f"{title} {desc}".lower()
    is_party = (
        is_party_page
        or (start_hour >= 22 or 0 <= start_hour <= 4)
        or any(w in blob_lower for w in _PARTY_KEYWORDS)
    )
    if is_party and "party" not in [t.lower() for t in tags_list]:
        tags_list.append("party")

    return ", ".join(tags_list)[:120], is_party


def scrape():
    log("\n=== LIVE MUSIC HALL KÖLN (livemusichall.de) ===")
    results = []
    seen = set()

    for url, is_party_page in URLS:
        try:
            html = _fetch_overview_html(url, attempts=2)
        except Exception as e:
            log(f"  [Live Music Hall Playwright-Fehler] {e}")
            continue

        soup = BeautifulSoup(html, "html.parser")
        items = soup.select('li[data-hook="event-list-item"]')
        log(f"  [Live Music Hall] {len(items)} event-list-item Elemente geladen ({url}).")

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
            ev_url = urljoin(url, link_el["href"].strip()) if link_el else url

            if not title or not raw_date:
                continue

            blob = f"{title}\n{desc}"
            low_blob = blob.lower()
            if any(w in low_blob for w in ("wird verlegt", "verlegt auf", "abgesagt", "cancelled")):
                continue
            if any(bad in low_blob for bad in STRICT_BLACKLIST):
                continue

            if not _is_in_live_music_hall(title, raw_loc, is_party_page=is_party_page):
                continue

            date_str, time_str = _parse_wix_date_parts(raw_date)
            if not is_valid_event_date(date_str):
                continue

            if is_party_page:
                if _PARTY_EXCLUDE_RE.search(blob) or not _PARTY_INCLUDE_RE.search(blob):
                    continue
                matched, hits = check_match(blob, title=title)
                if not hits:
                    hits = ["party"]
            else:
                matched, hits = check_match(blob, title=title)
                if not matched:
                    continue

            key = (date_str, title.lower())
            if key in seen:
                continue
            seen.add(key)

            tags_str, is_party = _build_tags_str(hits, title, desc, time_str, is_party_page=is_party_page)
            log(f"  [Live Music Hall] {date_str} | {title} -> TREFFER ({tags_str})")
            entry = {
                "date": date_str,
                "time": time_str,
                "title": title[:160],
                "venue": "Live Music Hall",
                "city": "Köln",
                "tags": tags_str,
                "source": "livemusichall.de",
                "url": ev_url,
            }
            if is_party:
                entry["type"] = "PARTY"
            results.append(entry)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
