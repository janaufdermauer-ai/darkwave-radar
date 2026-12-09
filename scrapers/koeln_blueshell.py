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
    clean_main_text,
    extract_date,
    extract_json_ld_meta,
    extract_time,
    is_valid_event_date,
    log,
)

URL = "https://www.blue-shell.de/programm"
FALLBACK_URL = "https://www.konzertsuche.de/koeln/blue-shell"
BASE_KONZERTSUCHE = "https://www.konzertsuche.de"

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
_SLUG_DATE_RE = re.compile(r"-(\d{1,2})-([a-zäöüß]+)(?:-(\d{4}))?$", re.I)

_PARTY_KEYWORDS = (
    "party",
    "dj",
    "clubnacht",
    "dance",
    "disco",
    "aftershow",
    "kaleidoscope",
    "kaleidøscope",
    "sweet dreams",
    "ready to start",
    "90s love",
    "teenage dirtbag",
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


def _fetch_full_rendered_html(attempts=2):
    """Öffnet blue-shell.de/programm mit Playwright, schließt Banner und klickt alle 'Mehr laden'-Seiten durch."""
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
                    log(f"  [Blue Shell] Navigation-Hinweis: {nav_err}")

                page.wait_for_selector('li[data-hook="event-list-item"]', timeout=15000)
                page.wait_for_timeout(1500)

                # Cookie-Banner in allen Frames schließen
                for frame in page.frames:
                    for label in ("Alle akzeptieren", "Akzeptieren", "Alle zulassen", "Zustimmen"):
                        try:
                            cbtn = frame.get_by_role("button", name=label)
                            if cbtn.count() > 0 and cbtn.first.is_visible():
                                cbtn.first.click(timeout=2000)
                                page.wait_for_timeout(500)
                        except Exception:
                            pass

                target_frame = _find_event_frame(page)
                log(f"  [Blue Shell] Event-Frame URL: {target_frame.url}")

                # Bis zu 20x auf "Mehr laden" klicken
                for step in range(1, 21):
                    page.evaluate("window.scrollBy(0, 1200)")
                    page.wait_for_timeout(500)

                    btn = target_frame.locator('button[data-hook="load-more-button"]')
                    if btn.count() == 0:
                        btn = target_frame.get_by_role("button", name=re.compile(r"Mehr laden", re.I))

                    if btn.count() == 0:
                        log(f"  [Blue Shell] Kein 'Mehr laden'-Button mehr vorhanden (nach {step - 1} Klicks).")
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
                        log(f"  [Blue Shell] Mehr laden #{step}: {prev_count} -> {new_count} Items")
                    except Exception as click_err:
                        log(f"  [Blue Shell] Mehr laden Stopp bei Schritt {step}: {click_err}")
                        break

                html_content = target_frame.content()
                if target_frame != page.main_frame:
                    html_content += "\n" + page.main_frame.content()

                browser.close()
                return html_content
        except Exception as e:
            last_err = e
            log(f"  [Blue Shell] Versuch {attempt}/{attempts} fehlgeschlagen: {e}")
            if attempt < attempts:
                time.sleep(3)

    raise RuntimeError(f"Playwright-Timeout/-Fehler: {last_err}")


def _build_tags_str(hits, title, desc, time_str, raw_date=""):
    """Baut den Tag-String auf und ergänzt 'party' über Keywords, Startzeit oder Endzeit in der Nacht."""
    tags_list = list(dict.fromkeys(hits))

    start_hour = -1
    if time_str and ":" in time_str:
        try:
            start_hour = int(time_str.split(":", 1)[0])
        except ValueError:
            start_hour = -1

    # Prüft Endzeit aus z. B. "11. Dez. 2026, 19:00 – 12. Dez. 2026, 03:00"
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
            "tags": _build_tags_str(hits, title, desc, time_str, raw_date),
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
            "tags": _build_tags_str(hits, title, "", "", ""),
            "source": "blue-shell.de",
            "url": URL,
        })

    return found


def _date_from_slug(url, ref_year=2026):
    slug = url.rstrip("/").rsplit("/", 1)[-1].lower()
    m = _SLUG_DATE_RE.search(slug)
    if not m:
        return ""
    day = int(m.group(1))
    month = _MONTHS.get(m.group(2))
    if not month or not (1 <= day <= 31):
        return ""
    year = int(m.group(3)) if m.group(3) else ref_year
    candidate = f"{year}-{month}-{day:02d}"
    if not is_valid_event_date(candidate) and not m.group(3):
        candidate = f"{year + 1}-{month}-{day:02d}"
    return candidate if is_valid_event_date(candidate) else ""


def _fallback_konzertsuche():
    """Notfall-Fallback über konzertsuche.de/koeln/blue-shell, wenn Wix timeoutet."""
    log(f"  [Blue Shell] Nutze Fallback über {FALLBACK_URL}...")
    try:
        time.sleep(random.uniform(1.5, 2.5))
        r = _SESSION.get(FALLBACK_URL, timeout=12)
        if not r.ok:
            log(f"  [Blue Shell Fallback] HTTP {r.status_code}")
            return []
        r.encoding = "utf-8"
        soup = BeautifulSoup(r.text, "html.parser")
    except Exception as e:
        log(f"  [Blue Shell Fallback Fehler] {e}")
        return []

    main = soup.find("main") or soup
    candidates = []
    seen_urls = set()
    for a in main.find_all("a", href=True):
        if a.find_parent(attrs={"data-placement": ["event-recommend", "event-history", "sold-out-timeline"]}):
            continue
        href = a["href"].strip()
        if "/konzert/" not in href:
            continue
        full = urljoin(BASE_KONZERTSUCHE, href).split("#")[0].split("?")[0].rstrip("/")
        if full in seen_urls:
            continue
        seen_urls.add(full)
        preview = " ".join(a.get_text(" ", strip=True).split())
        if any(bad in f"{preview} {full}".lower() for bad in STRICT_BLACKLIST):
            continue
        candidates.append((full, preview))

    found = []
    for k_url, preview in candidates:
        try:
            time.sleep(random.uniform(1.5, 2.3))
            dr = _SESSION.get(k_url, timeout=12)
            if not dr.ok:
                continue
            dr.encoding = "utf-8"
            dsoup = BeautifulSoup(dr.text, "html.parser")
        except Exception:
            continue

        json_title, json_date, json_time = extract_json_ld_meta(dsoup)
        info_box = dsoup.find(attrs={"data-placement": "event-info"})
        info_text = " ".join(info_box.get_text(" ", strip=True).split()) if info_box else ""
        main_text = clean_main_text(dsoup)

        date_str = (
            json_date
            if is_valid_event_date(json_date)
            else (extract_date(info_text or main_text) or _date_from_slug(k_url))
        )
        if not is_valid_event_date(date_str):
            continue

        h1 = dsoup.select_one("h1.page-title") or dsoup.find("h1")
        title = " ".join(h1.get_text(" ", strip=True).split()) if h1 else (json_title or preview)
        if not title or any(w in title.lower() for w in ("abgesagt", "fällt aus", "cancelled", "verlegt")):
            continue

        desc_box = dsoup.find(attrs={"data-placement": "event-description"})
        desc_text = " ".join(desc_box.get_text(" ", strip=True).split()) if desc_box else ""

        matched, hits = check_match(f"{title}\n{info_text}\n{desc_text}\n{main_text}")
        if not matched:
            continue

        time_str = json_time if (json_time and json_time != "--:--") else extract_time(info_text or main_text)
        found.append({
            "date": date_str,
            "time": time_str,
            "title": title[:160],
            "venue": "Blue Shell",
            "city": "Köln",
            "tags": _build_tags_str(hits, title, desc_text, time_str, info_text),
            "source": "konzertsuche.de",
            "url": k_url,
        })

    return found


def scrape():
    log("\n=== BLUE SHELL KÖLN (blue-shell.de) ===")
    items = []
    used_fallback = False

    try:
        rendered_html = _fetch_full_rendered_html(attempts=2)
        soup = BeautifulSoup(rendered_html, "html.parser")
        items = _parse_wix_event_list(soup) + _parse_preview_list(soup)
        if not soup.select('li[data-hook="event-list-item"]'):
            items.extend(_fallback_konzertsuche())
            used_fallback = True
    except Exception as e:
        log(f"  [Blue Shell Playwright-Fehler] {e}")
        items = _fallback_konzertsuche()
        used_fallback = True

    results = []
    seen = set()
    for ev in items:
        key = (ev["date"], ev["title"].lower())
        if key in seen:
            continue
        seen.add(key)
        prefix = "[Blue Shell Fallback]" if used_fallback else "[Blue Shell]"
        log(f"  {prefix} {ev['date']} | {ev['title']} -> TREFFER ({ev['tags']})")
        results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
