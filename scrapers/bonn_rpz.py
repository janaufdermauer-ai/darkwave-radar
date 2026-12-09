import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from common import (
    HEADERS,
    STRICT_BLACKLIST,
    TODAY,
    check_match,
    classify_event_type,
    clean_main_text,
    extract_date,
    extract_json_ld_meta,
    extract_time,
    fetch_soup,
    is_valid_event_date,
    log,
)

URL = "https://rpz-bonn.de/"
MAX_WORKERS = 8

IGNORE_TITLES = {
    "events",
    "veranstaltungen",
    "mehr erfahren",
    "what are you looking for?",
    "what are you looking for",
    "suche",
    "search",
}

_NON_MUSIC_RE = re.compile(
    r"\b(?:kabarett|comedy|lesung|literatur|poetry\s*slam|quiz|kneipenquiz|theater|impro|kino|film|vortrag|workshop|flohmarkt|zauber)\b",
    re.I,
)


def _fetch_detail(session, sub_url):
    if not sub_url:
        return None
    try:
        r = session.get(sub_url, headers=HEADERS, timeout=7)
        r.raise_for_status()
        r.encoding = "utf-8"
        return BeautifulSoup(r.text, "html.parser")
    except Exception:
        return None


def scrape():
    log(f"\n=== RPZ BONN ({URL}#events) ===")
    soup = fetch_soup(URL, timeout=10)
    if not soup:
        return []

    for tag in soup(["nav", "header", "footer", "script", "style", "form", "aside"]):
        tag.decompose()

    events_section = soup.find(id="events")
    if events_section:
        container = events_section.find_parent(["section", "div"]) or events_section
    else:
        container = soup

    blocks = container.find_all(["article", "li"], class_=re.compile(r"(event|termin|gig|konzert|tribe)", re.I))
    if not blocks:
        blocks = [
            a.find_parent(["article", "li", "div"]) or a
            for a in container.find_all("a", href=True)
            if any(seg in a["href"].lower() for seg in ("/event/", "/events/", "/veranstaltung/", "/konzert/"))
        ]

    candidates = []
    seen = set()
    skipped_pre = 0

    for block in blocks:
        text = " ".join(block.get_text(" ", strip=True).split())
        if len(text) < 12 or "what are you looking for" in text.lower():
            continue

        link = block.find("a", href=True)
        sub_url = ""
        if link:
            href = link["href"].strip()
            if not href.startswith(("#", "mailto:", "tel:")):
                full_url = urljoin(URL, href).split("#")[0]
                if "rpz-bonn.de" in full_url and full_url.rstrip("/") != URL.rstrip("/"):
                    sub_url = full_url

        key = sub_url or text[:120]
        if key in seen:
            continue
        seen.add(key)

        h = block.find(["h1", "h2", "h3", "h4"])
        title = re.sub(r"\s+", " ", h.get_text(" ", strip=True)).strip() if h else ""
        block_text = block.get_text("\n", strip=True)
        low_preview = f"{title}\n{block_text}".lower()

        if title and title.lower() in IGNORE_TITLES:
            continue
        if any(b in low_preview for b in STRICT_BLACKLIST) or _NON_MUSIC_RE.search(low_preview):
            skipped_pre += 1
            continue

        pre_date = extract_date(block_text)
        if pre_date and not is_valid_event_date(pre_date):
            skipped_pre += 1
            continue

        candidates.append((title, block_text, sub_url))

    log(f"Gefundene Event-Blöcke auf RPZ Bonn: {len(candidates)} (vorab übersprungen: {skipped_pre})")
    if not candidates:
        return []

    # Detailseiten parallel laden
    detail_soups = {}
    urls_to_fetch = [(idx, sub_url) for idx, (_, _, sub_url) in enumerate(candidates) if sub_url]
    if urls_to_fetch:
        with requests.Session() as session:
            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
                future_map = {
                    pool.submit(_fetch_detail, session, sub_url): idx
                    for idx, sub_url in urls_to_fetch
                }
                for fut in as_completed(future_map):
                    idx = future_map[fut]
                    try:
                        detail_soups[idx] = fut.result()
                    except Exception:
                        detail_soups[idx] = None

    results = []
    for idx, (title, block_text, sub_url) in enumerate(candidates):
        detail_text = block_text
        ld_title, ld_date, ld_time = "", "", ""

        sub_soup = detail_soups.get(idx)
        if sub_soup:
            ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)
            detail_text = f"{block_text}\n{clean_main_text(sub_soup)}"
            if not title:
                sub_h = sub_soup.find("h1") or sub_soup.find("h2")
                title = re.sub(r"\s+", " ", sub_h.get_text(" ", strip=True)).strip() if sub_h else ""

        title = (ld_title or title).strip()
        if not title or len(title) < 3 or title.lower() in IGNORE_TITLES:
            continue

        low_all = f"{title}\n{detail_text}".lower()
        if any(b in low_all for b in STRICT_BLACKLIST) or _NON_MUSIC_RE.search(title):
            continue

        date = ld_date or extract_date(detail_text)
        if not date or date < TODAY or not is_valid_event_date(date):
            continue

        time_str = ld_time or extract_time(detail_text)

        # Erst schnellen Text-Check ohne Bandcamp/Wikidata-Request, danach erst Artist-Lookup
        matched, hits = check_match(f"{title}\n{detail_text}", title=title, use_artist_lookup=False)
        if not matched:
            matched, hits = check_match(f"{title}\n{detail_text}", title=title, use_artist_lookup=True)

        if not matched:
            log(f"  [RPZ Bonn] {date} | {title} -> übersprungen")
            continue

        ev_type = classify_event_type(title, text=detail_text, tags=hits, source="RPZ Bonn")
        log(f"  [RPZ Bonn] {date} | {title} -> TREFFER ({', '.join(hits[:3])})")
        results.append({
            "date": date,
            "time": time_str,
            "title": title,
            "venue": "RPZ Bonn",
            "city": "Bonn",
            "type": ev_type,
            "tags": ", ".join(hits[:4]),
            "source": "RPZ Bonn",
            "url": sub_url or URL,
        })

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
