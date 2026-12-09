import re
from urllib.parse import quote
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from common import (
    HEADERS,
    STRICT_BLACKLIST,
    check_match,
    fetch_soup,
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
_WIX_IFRAME_RE = re.compile(r"https://www-mtc-cologne-de\.filesusr\.com/html/[^\"'\s>]+\.html", re.I)


def _make_anchor_url(page_url, title):
    clean_title = re.sub(r"\s*/\s*MTC\s*/.*$", "", title, flags=re.I).strip() or title.strip()
    return f"{page_url}#:~:text={quote(clean_title[:70])}"


def _extract_detail_url(container, fallback_url, title):
    for a in container.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        if not href.startswith(("http://", "https://")):
            continue
        low = href.lower()
        if "wix.com" in low or "filesusr.com" in low or "mtc-cologne.de" in low:
            continue
        return href
    return _make_anchor_url(fallback_url, title)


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


def _extract_wix_iframe_urls(page_url):
    soup = fetch_soup(page_url, timeout=10)
    if not soup:
        return []
    urls = []
    for iframe in soup.find_all("iframe"):
        src = iframe.get("src") or iframe.get("data-src") or ""
        if "filesusr.com/html/" in src:
            urls.append(src)
    for m in _WIX_IFRAME_RE.findall(str(soup)):
        if m not in urls:
            urls.append(m)
    return urls


def _parse_live_soup(soup):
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

        full_desc = f"{short_desc}\n{long_desc}".strip()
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
        detail_container = sibling or hdr
        event_url = _extract_detail_url(detail_container, LIVE_URL, title)

        found.append({
            "date": date_str,
            "time": start_time,
            "title": title[:160],
            "venue": "MTC",
            "city": "Köln",
            "type": ev_type,
            "tags": tags_str,
            "source": "mtc-cologne.de",
            "url": event_url,
        })
    return found


def _parse_party_soup(soup):
    found = []
    for card in soup.select(".calendar-board-event__container"):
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
        event_url = _extract_detail_url(card, PARTY_URL, title)

        found.append({
            "date": date_str,
            "time": start_time,
            "title": title[:160],
            "venue": "MTC",
            "city": "Köln",
            "type": "party",
            "tags": _build_tags_str(hits, title, short_desc, start_time, ends_late, force_party=True),
            "source": "mtc-cologne.de",
            "url": event_url,
        })
    return found


def _scrape_fast_via_iframes():
    items = []
    party_ok = False

    for iframe_url in _extract_wix_iframe_urls(PARTY_URL):
        isoup = fetch_soup(iframe_url, timeout=10)
        if isoup and isoup.select(".calendar-board-event__container"):
            cards = isoup.select(".calendar-board-event__container")
            log(f"  [MTC Party] {len(cards)} Kacheln direkt aus iFrame geladen.")
            items.extend(_parse_party_soup(isoup))
            party_ok = True
            break

    return items, party_ok


def _scrape_with_playwright(need_party=True):
    """Lädt /live-shows im Browser, öffnet nur gültige Zukunfts-Kacheln per JS-Click und parst die Details."""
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

            page.goto(LIVE_URL, wait_until="domcontentloaded", timeout=15000)
            target_frame = None
            for _ in range(18):
                for frame in page.frames:
                    try:
                        if frame.locator(".calendar-list-event__header").count() > 0:
                            target_frame = frame
                            break
                    except Exception:
                        continue
                if target_frame:
                    break
                page.wait_for_timeout(300)

            if target_frame:
                initial_soup = BeautifulSoup(target_frame.content(), "html.parser")
                initial_headers = initial_soup.select(".calendar-list-event__header")
                log(f"  [MTC Live] {len(initial_headers)} Kacheln gefunden.")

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
                    low_prev = f"{title} {short_desc}".lower()
                    if any(b in low_prev for b in STRICT_BLACKLIST):
                        continue
                    if not is_valid_event_date(_resolve_date(day_raw, month_raw, f"{title}\n{short_desc}")):
                        continue
                    indices_to_open.append(idx)

                if indices_to_open:
                    target_frame.evaluate(
                        """(indices) => {
                            const headers = document.querySelectorAll('.calendar-list-event__header');
                            indices.forEach(i => { if (headers[i]) headers[i].click(); });
                        }""",
                        indices_to_open,
                    )
                    page.wait_for_timeout(350)

                opened_soup = BeautifulSoup(target_frame.content(), "html.parser")
                items.extend(_parse_live_soup(opened_soup))

            if need_party:
                page.goto(PARTY_URL, wait_until="domcontentloaded", timeout=15000)
                for _ in range(18):
                    for frame in page.frames:
                        try:
                            if frame.locator(".calendar-board-event__container").count() > 0:
                                psoup = BeautifulSoup(frame.content(), "html.parser")
                                cards = psoup.select(".calendar-board-event__container")
                                log(f"  [MTC Party] {len(cards)} Kacheln via Playwright geladen.")
                                items.extend(_parse_party_soup(psoup))
                                break
                        except Exception:
                            continue
                    else:
                        page.wait_for_timeout(300)
                        continue
                    break

            browser.close()
    except Exception as e:
        log(f"  [MTC Cologne Playwright-Fehler] {e}")
    return items


def scrape():
    log("\n=== MTC COLOGNE (mtc-cologne.de) ===")
    items, party_ok = _scrape_fast_via_iframes()
    items.extend(_scrape_with_playwright(need_party=not party_ok))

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
