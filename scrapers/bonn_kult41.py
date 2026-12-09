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

URL = "https://kult41.de/veranstaltungen/alle-termine"
MAX_WORKERS = 12

_SKIP_SNIPPET_RE = re.compile(
    r"\b(?:küfa|vokü|plenum|kneipenquiz|quiz|lesung|literatur|kabarett|comedy|impro|kino|filmabend|flohmarkt|ausstellung|workshop|stammtisch)\b",
    re.I,
)


def _fetch_event_detail(session, url, snippet):
    try:
        r = session.get(url, headers=HEADERS, timeout=5)
        r.raise_for_status()
        r.encoding = "utf-8"
        sub_soup = BeautifulSoup(r.text, "html.parser")
    except Exception:
        return None

    ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)
    h1 = sub_soup.find("h1") or sub_soup.find("h2")
    title = ld_title or (h1.get_text(" ", strip=True) if h1 else url.split("/")[-1])
    title = re.sub(r"\s+", " ", title).strip()

    if any(b in title.lower() for b in STRICT_BLACKLIST) or _SKIP_SNIPPET_RE.search(title):
        return None

    full_text = clean_main_text(sub_soup)
    date = ld_date or extract_date(full_text) or extract_date(snippet)
    if not date or date < TODAY or not is_valid_event_date(date):
        return None

    # Erst ohne langsamen Bandcamp/Wikidata-Lookup prüfen, ob der Pressetext schon Szene-Begriffe hat
    matched, hits = check_match(full_text, title=title, use_artist_lookup=False)
    if not matched:
        matched, hits = check_match(full_text, title=title, use_artist_lookup=True)
    if not matched:
        return None

    time_str = ld_time or extract_time(full_text)
    ev_type = classify_event_type(title, text=full_text, tags=hits, source="Kult41")

    return {
        "date": date,
        "time": time_str,
        "title": title,
        "venue": "Kult41",
        "city": "Bonn",
        "type": ev_type,
        "tags": ", ".join(hits[:4]),
        "source": "Kult41",
        "url": url,
        "_hits_preview": ", ".join(hits[:3]),
    }


def scrape():
    log(f"\n=== KULT41 ({URL}) ===")
    soup = fetch_soup(URL, timeout=10)
    if not soup:
        return []

    for tag in soup(["nav", "header", "footer"]):
        tag.decompose()

    event_links = []
    seen_urls = set()
    skipped_pre = 0

    for a in soup.find_all("a", href=True):
        full_url = urljoin(URL, a["href"]).split("#")[0].split("?")[0].rstrip("/")
        if "kult41.de/events/" not in full_url:
            continue
        slug = full_url.split("/events/")[-1]
        if "/" in slug or slug in ("tags", "tag", "kategorie", "category", "archiv", ""):
            continue
        if full_url in seen_urls:
            continue
        seen_urls.add(full_url)

        parent = a.find_parent(["article", "li", "div"]) or a
        snippet = " ".join(parent.get_text(" ", strip=True).split())[:300]
        low_snip = snippet.lower()

        # Vergangene Events & offensichtliche Nicht-Konzerte direkt vorab überspringen
        pre_date = extract_date(snippet)
        if pre_date and not is_valid_event_date(pre_date):
            skipped_pre += 1
            continue
        if any(b in low_snip for b in STRICT_BLACKLIST) or _SKIP_SNIPPET_RE.search(low_snip):
            skipped_pre += 1
            continue

        event_links.append((full_url, snippet))

    log(f"Zu prüfende Event-Seiten: {len(event_links)} (vorab übersprungen: {skipped_pre})")
    results = []

    with requests.Session() as session:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = [
                executor.submit(_fetch_event_detail, session, url, snippet)
                for url, snippet in event_links
            ]
            for future in as_completed(futures):
                item = future.result()
                if item:
                    preview = item.pop("_hits_preview", "")
                    log(f"  [Kult41] {item['date']} | {item['title']} -> TREFFER ({preview})")
                    results.append(item)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
