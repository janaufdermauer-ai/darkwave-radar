import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from common import (
    HEADERS,
    check_match,
    extract_date,
    extract_time,
    is_valid_event_date,
    log,
)

URL = "https://www.blue-shell.de/programm"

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
_PREVIEW_LINE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.\s+(.+)$")


def _fetch_full_rendered_html():
    """Öffnet blue-shell.de/programm mit Playwright und klickt alle 'Mehr laden'-Seiten durch."""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=HEADERS.get("User-Agent", ""),
            locale="de-DE",
        )
        page = context.new_page()
        page.goto(URL, wait_until="networkidle", timeout=45000)

        # Warten bis die ersten Event-Items gerendert sind
        try:
            page.wait_for_selector('li[data-hook="event-list-item"]', timeout=15000)
        except Exception:
            pass

        # Bis zu 15x auf "Mehr laden" klicken, solange der Button sichtbar ist
        for _ in range(15):
            btn = page.locator('button[data-hook="load-more-button"]')
            if btn.count() == 0 or not btn.first.is_visible():
                break
            prev_count = page.locator('li[data-hook="event-list-item"]').count()
            try:
                btn.first.scroll_into_view_if_needed(timeout=5000)
                btn.first.click(timeout=5000)
                # Warten bis neue Items dazugekommen sind oder kurze Pause
                page.wait_for_function(
                    f'document.querySelectorAll(\'li[data-hook="event-list-item"]\').length > {prev_count}',
                    timeout=6000,
                )
            except Exception:
                page.wait_for_timeout(1500)
                if page.locator('li[data-hook="event-list-item"]').count() <= prev_count:
                    break

        html_content = page.content()
        browser.close()
        return html_content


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


def _parse_wix_event_list(soup):
    found = []
    items = soup.select('li[data-hook="event-list-item"]')
    log(f"  [Blue Shell] {len(items)} event-list-item Elemente insgesamt geladen.")

    for item in items:
        title_el = item.select_one('[data-hook="ev-list-item-title"]')
        date_el = item.select_one('[data-hook="date"]') or item.select_one('[data-hook="ev-full-date-location"]')
        desc_el = item.select_one('[data-hook="ev-list-item-description"]')
        link_el = item.select_one('a[data-hook="ev-rsvp-button"][href]') or item.select_one('a[href*="/events/"][href]')

        title = " ".join(title_el.get_text(" ", strip=True).split()) if title_el else ""
        raw_date = " ".join(date_el.get_text(" ", strip=True).split()) if date_el else ""
        desc = " ".join(desc_el.get_text(" ", strip=True).split()) if desc_el else ""
        ev_url = urljoin(URL, link_el["href"].strip()) if link_el else URL

        if not title or not raw_date:
            continue

        if any(w in f"{title} {desc}".lower() for w in ("wird verlegt", "verlegt auf", "abgesagt", "cancelled")):
            continue

        date_str, time_str = _parse_wix_date_parts(raw_date)
        if not is_valid_event_date(date_str):
            continue

        matched, hits = check_match(f"{title}\n{desc}")
        if not matched:
            continue

        found.append({
            "date": date_str,
            "time": time_str,
            "title": title[:160],
            "venue": "Blue Shell",
            "city": "Köln",
            "tags": ", ".join(dict.fromkeys(hits))[:120],
            "source": "blue-shell.de",
            "url": ev_url,
        })

    return found


def _parse_preview_list(soup):
    found = []
    lines = [ln.strip() for ln in soup.get_text("\n").splitlines() if ln.strip()]

    in_preview = False
    current_year = 2026

    for ln in lines:
        if "VORSCHAU" in ln.upper():
            in_preview = True
            continue
        if not in_preview:
            continue
        if ln.startswith("Bei uns im Club") or ln.startswith("Gefördert von"):
            break

        if re.fullmatch(r"20\d{2}", ln):
            current_year = int(ln)
            continue

        m = _PREVIEW_LINE_RE.match(ln)
        if not m:
            continue

        day = int(m.group(1))
        month = int(m.group(2))
        title = " ".join(m.group(3).split())
        if not (1 <= day <= 31 and 1 <= month <= 12):
            continue

        date_str = f"{current_year}-{month:02d}-{day:02d}"
        if not is_valid_event_date(date_str):
            continue

        match_blob = title + (" Legendary Pink Dots" if "legendary pink dods" in title.lower() else "")
        matched, hits = check_match(match_blob)
        if not matched:
            continue

        found.append({
            "date": date_str,
            "time": "",
            "title": title[:160],
            "venue": "Blue Shell",
            "city": "Köln",
            "tags": ", ".join(dict.fromkeys(hits))[:120],
            "source": "blue-shell.de",
            "url": URL,
        })

    return found


def scrape():
    log("\n=== BLUE SHELL KÖLN (blue-shell.de) ===")
    try:
        rendered_html = _fetch_full_rendered_html()
    except Exception as e:
        log(f"  [Blue Shell Playwright-Fehler] {e}")
        return []

    soup = BeautifulSoup(rendered_html, "html.parser")
    items = _parse_wix_event_list(soup) + _parse_preview_list(soup)

    results = []
    seen = set()
    for ev in items:
        key = (ev["date"], ev["title"].lower())
        if key in seen:
            continue
        seen.add(key)
        log(f"  [Blue Shell] {ev['date']} | {ev['title']} -> TREFFER ({ev['tags']})")
        results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
