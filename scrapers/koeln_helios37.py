import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from common import (
    HEADERS,
    STRICT_BLACKLIST,
    check_match,
    classify_event_type,
    extract_date,
    extract_time,
    fetch_soup,
    is_valid_event_date,
    log,
)

EVENTS_URL = "https://www.helios37.de/konzerte"

_DE_MONTH_SHORT = {
    "jan": "01", "januar": "01",
    "feb": "02", "februar": "02",
    "mär": "03", "maerz": "03", "märz": "03",
    "apr": "04", "april": "04",
    "mai": "05",
    "jun": "06", "juni": "06",
    "jul": "07", "juli": "07",
    "aug": "08", "august": "08",
    "sep": "09", "september": "09",
    "okt": "10", "oktober": "10",
    "nov": "11", "november": "11",
    "dez": "12", "dezember": "12",
}


def _parse_helios_date(date_raw):
    clean = " ".join(str(date_raw or "").split())
    if not clean:
        return ""

    m = re.search(r"\b(\d{1,2})\.\s*([A-Za-zäöüÄÖÜ]+)\.?\s+(202\d)\b", clean)
    if m:
        day = int(m.group(1))
        mo = _DE_MONTH_SHORT.get(m.group(2).lower().rstrip("."))
        yr = int(m.group(3))
        if mo and 1 <= day <= 31:
            return f"{yr:04d}-{mo}-{day:02d}"

    return extract_date(clean)


def _parse_venue(loc_raw, title):
    loc_low = str(loc_raw or "").lower()
    title_low = str(title or "").lower()
    if "garagen" in loc_low or "in den garagen" in title_low:
        return "Garagen Club"
    if "live music hall" in loc_low or "live music hall" in title_low:
        return "Live Music Hall"
    return "Helios 37"


def _fetch_detail_about_text(detail_url):
    """Lädt die Detailseite und zieht den INFOS/About-Pressetext sowie die Kurzbeschreibung."""
    if not detail_url or detail_url == EVENTS_URL:
        return ""

    dsoup = fetch_soup(detail_url, timeout=8)
    if not dsoup:
        return ""

    parts = []
    short_el = dsoup.select_one('[data-hook="event-description"]')
    if short_el:
        s_txt = " ".join(short_el.get_text(" ", strip=True).split())
        if s_txt:
            parts.append(s_txt)

    about_el = (
        dsoup.select_one('[data-hook="about-section"] [data-id="content-viewer"]')
        or dsoup.select_one('[data-hook="about-section"]')
        or dsoup.select_one('[data-id="content-viewer"]')
    )
    if about_el:
        lines = []
        for p in about_el.find_all(["p", "div", "h1", "h2", "h3", "li"]):
            if p.find(["p", "div", "h1", "h2", "h3", "li"]):
                continue
            txt = " ".join(p.get_text(" ", strip=True).split())
            if txt and txt.lower() != "mehr":
                lines.append(txt)
        if not lines:
            fallback_txt = " ".join(about_el.get_text(" ", strip=True).split())
            if fallback_txt:
                lines.append(fallback_txt)
        parts.extend(dict.fromkeys(lines))

    return "\n".join(parts)


def _load_rendered_html():
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=HEADERS.get("User-Agent", ""),
                locale="de-DE",
                viewport={"width": 1280, "height": 1800},
            )
            page = context.new_page()
            page.set_default_timeout(12000)

            page.goto(EVENTS_URL, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_selector('[data-hook="event-list-item"]', timeout=10000)

            for _ in range(15):
                btn = page.locator('[data-hook="load-more-button"]')
                if btn.count() == 0:
                    break
                try:
                    if not btn.first.is_visible():
                        break
                    prev_count = page.locator('[data-hook="event-list-item"]').count()
                    btn.first.scroll_into_view_if_needed(timeout=1500)
                    btn.first.click(timeout=2000)
                    page.wait_for_timeout(500)
                    new_count = page.locator('[data-hook="event-list-item"]').count()
                    if new_count <= prev_count:
                        break
                except Exception:
                    break

            html = page.content()
            browser.close()
            return html
    except Exception as e:
        log(f"  [Helios 37 Playwright-Hinweis] {e} -> Fallback auf fetch_soup")
        soup = fetch_soup(EVENTS_URL, timeout=12)
        return str(soup) if soup else ""


def scrape():
    log("\n=== HELIOS 37 KÖLN (helios37.de/konzerte) ===")
    html = _load_rendered_html()
    if not html:
        return []

    soup = BeautifulSoup(html, "html.parser")
    items = soup.select('#wix-events-widget [data-hook="event-list-item"]') or soup.select('[data-hook="event-list-item"]')
    log(f"  [Helios 37] {len(items)} Event-Einträge gefunden.")

    candidates = []
    seen = set()

    for li in items:
        title_el = li.select_one('[data-hook="ev-list-item-title"]')
        date_el = li.select_one('[data-hook="date"]') or li.select_one('[data-hook="ev-date"]')
        loc_el = li.select_one('[data-hook="location"]')
        desc_el = li.select_one('[data-hook="ev-list-item-description"]')
        link_el = li.select_one('a[data-hook="ev-rsvp-button"]')

        title = " ".join(title_el.get_text(" ", strip=True).split()) if title_el else ""
        date_raw = " ".join(date_el.get_text(" ", strip=True).split()) if date_el else ""
        loc_raw = " ".join(loc_el.get_text(" ", strip=True).split()) if loc_el else ""
        desc = " ".join(desc_el.get_text(" ", strip=True).split()) if desc_el else ""
        url = (link_el.get("href") or "").strip() if link_el else EVENTS_URL

        if not title:
            continue

        list_blob = f"{title}\n{desc}\n{loc_raw}"
        low_list = list_blob.lower()
        if any(b in low_list for b in STRICT_BLACKLIST):
            continue
        if any(w in low_list for w in ("abgesagt", "fällt aus", "cancelled")):
            continue

        date_str = _parse_helios_date(date_raw)
        if not is_valid_event_date(date_str):
            continue

        key = (date_str, title.lower())
        if key in seen:
            continue
        seen.add(key)

        candidates.append({
            "date_str": date_str,
            "date_raw": date_raw,
            "title": title,
            "loc_raw": loc_raw,
            "desc": desc,
            "list_blob": list_blob,
            "url": url,
        })

    # 1. Direkt-Matches prüfen & Liste für paralleles Detailseiten-Laden aufbauen
    direct_matches = {}
    need_detail = []

    for idx, c in enumerate(candidates):
        matched, hits = check_match(c["list_blob"], title=c["title"], use_artist_lookup=False)
        if matched:
            direct_matches[idx] = hits
        elif c["url"] and c["url"] != EVENTS_URL:
            need_detail.append((idx, c["url"]))

    # 2. Detailseiten parallel in 8 Threads laden
    detail_texts = {}
    if need_detail:
        with ThreadPoolExecutor(max_workers=8) as pool:
            future_map = {
                pool.submit(_fetch_detail_about_text, url): idx
                for idx, url in need_detail
            }
            for fut in as_completed(future_map):
                idx = future_map[fut]
                try:
                    detail_texts[idx] = fut.result()
                except Exception:
                    detail_texts[idx] = ""

    # 3. Auswerten
    results = []
    for idx, c in enumerate(candidates):
        title = c["title"]
        date_str = c["date_str"]
        date_raw = c["date_raw"]
        desc = c["desc"]
        list_blob = c["list_blob"]
        url = c["url"]
        detail_text = detail_texts.get(idx, "")

        if idx in direct_matches:
            hits = direct_matches[idx]
        else:
            if detail_text:
                low_detail = detail_text.lower()
                if any(b in low_detail for b in STRICT_BLACKLIST):
                    continue
                if any(w in low_detail for w in ("abgesagt", "fällt aus", "cancelled")):
                    continue
                matched, hits = check_match(f"{list_blob}\n{detail_text}", title=title, use_artist_lookup=True)
            else:
                matched, hits = check_match(list_blob, title=title, use_artist_lookup=True)

            if not matched:
                continue

        time_str = extract_time(date_raw)
        if time_str == "--:--":
            m_beginn = re.search(r"Beginn:\s*([01]?\d|2[0-3])[:.]?([0-5]\d)?\s*uhr", desc, re.I)
            if m_beginn:
                time_str = f"{int(m_beginn.group(1)):02d}:{m_beginn.group(2) or '00'}"

        venue = _parse_venue(c["loc_raw"], title)
        tags_str = ", ".join(dict.fromkeys(hits))[:120]
        full_text = f"{desc}\n{detail_text}".strip()
        ev_type = classify_event_type(title, text=full_text, tags=hits, source="helios37.de")

        log(f"  [Helios 37] {date_str} | {title} ({venue}) -> TREFFER ({tags_str})")
        results.append({
            "date": date_str,
            "time": time_str,
            "title": title[:160],
            "venue": venue,
            "city": "Köln",
            "type": ev_type,
            "tags": tags_str,
            "source": "helios37.de",
            "url": url,
        })

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
