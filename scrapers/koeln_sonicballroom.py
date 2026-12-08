from concurrent.futures import ThreadPoolExecutor, as_completed
import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
import requests
from common import (
    HEADERS,
    check_match,
    clean_main_text,
    extract_date,
    extract_json_ld_meta,
    extract_time,
    fetch_soup,
    is_valid_event_date,
    log,
)

URLS = [
    "https://www.sonic-ballroom.de/index.php/konzerte",
    "https://www.sonic-ballroom.de/index.php/parties",
]
MAX_WORKERS = 5


def _clean_title(raw_title):
    t = raw_title.replace("\ufffd", "")
    # Führendes Datum wie "Fr. 11.12.2026 - " oder "11.12.26:" am Anfang entfernen
    t = re.sub(
        r"^(?:Mo|Di|Mi|Do|Fr|Sa|So)\.?\s*,?\s*\d{1,2}\.\d{1,2}\.(?:20\d{2}|\d{2})?\s*[-–—:|]?\s*",
        "",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"^\d{1,2}\.\d{1,2}\.(?:20\d{2}|\d{2})?\s*[-–—:|]?\s*", "", t)
    t = re.sub(r"\s+", " ", t).strip(" -–—|:")
    return t


def _extract_inline_events(soup, source_url):
    """Liest Events direkt aus den Listen-/Blog-Blöcken auf /konzerte und /parties."""
    items = []
    seen_keys = set()

    # Joomla-Artikel, Event-Container oder Tabellenzeilen durchsuchen
    containers = soup.find_all(["article", "div", "tr", "li"])
    for box in containers:
        # Zu große Wrapper-Container überspringen
        if len(box.find_all(["article", "tr"])) > 1:
            continue

        raw_text = " ".join(box.get_text(" ", strip=True).split())
        if len(raw_text) < 20 or len(raw_text) > 2500:
            continue

        date = extract_date(raw_text)
        if not is_valid_event_date(date):
            continue

        heading = box.find(["h1", "h2", "h3", "h4", "strong", "b"])
        raw_title = heading.get_text(" ", strip=True) if heading else ""
        title = _clean_title(raw_title)

        # Fallback, falls die Überschrift nur aus dem Datum bestand
        if not title or len(title) < 2 or extract_date(title) == date:
            # Ersten sinnvollen Satz/Abschnitt nach dem Datum nehmen
            after_date = re.sub(
                r"^.*?\b\d{1,2}\.\d{1,2}\.(?:20\d{2}|\d{2})?\b\s*[-–—:|]?\s*",
                "",
                raw_text,
                count=1,
            )
            title = _clean_title(after_date.split(" Einlass")[0].split(" Beginn")[0][:120])

        if not title or len(title) < 2:
            continue

        if any(w in title.lower() for w in ("fällt aus", "abgesagt", "cancelled")):
            continue

        key = (date, title.lower())
        if key in seen_keys:
            continue

        matched, hits = check_match(f"{title}\n{raw_text}")
        if not matched:
            continue

        filtered_hits = [h for h in hits if h.lower() != "noise"]
        if not filtered_hits:
            continue

        seen_keys.add(key)
        time_str = extract_time(raw_text)

        # Optionaler Detail-Link innerhalb des Blocks für noch bessere Genre-Tags
        detail_url = ""
        for a in box.find_all("a", href=True):
            href = urljoin(source_url, a["href"]).split("#")[0].split("?")[0]
            if "sonic-ballroom.de/index.php/" in href and href not in URLS:
                detail_url = href
                break

        items.append({
            "date": date,
            "time": time_str,
            "title": title,
            "venue": "Sonic Ballroom",
            "city": "Köln",
            "tags": ", ".join(filtered_hits[:4]),
            "source": "sonic-ballroom.de",
            "_detail_url": detail_url,
            "_hits": filtered_hits,
        })

    return items


def _collect_detail_links(soup, base_url):
    """Sammelt verlinkte Event-Unterseiten (falls der Text nur auf der Unterseite steht)."""
    links = set()
    for a in soup.find_all("a", href=True):
        full = urljoin(base_url, a["href"]).split("#")[0].split("?")[0].rstrip("/")
        if not full.startswith("https://www.sonic-ballroom.de/index.php/"):
            continue
        if full in [u.rstrip("/") for u in URLS]:
            continue
        # Typische Joomla-Event-Unterseiten unter /konzerte/... oder /parties/...
        if "/konzerte/" in full or "/parties/" in full:
            links.add(full)
    return sorted(links)


def _fetch_detail_page(session, url):
    try:
        r = session.get(url, headers=HEADERS, timeout=8)
        r.raise_for_status()
        r.encoding = "utf-8"
        sub_soup = BeautifulSoup(r.text, "html.parser")
    except Exception:
        return None

    full_text = clean_main_text(sub_soup)
    ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)

    h1 = sub_soup.find(["h1", "h2"])
    raw_title = ld_title or (h1.get_text(" ", strip=True) if h1 else "")
    title = _clean_title(raw_title)
    if not title or len(title) < 2:
        return None

    if any(w in title.lower() for w in ("fällt aus", "abgesagt", "cancelled")):
        return None

    date = ld_date or extract_date(full_text)
    if not is_valid_event_date(date):
        return None

    searchable = f"{title}\n{full_text}"
    matched, hits = check_match(searchable)
    if not matched:
        return None

    filtered_hits = [h for h in hits if h.lower() != "noise"]
    if not filtered_hits:
        return None

    time_str = ld_time if (ld_time and ld_time != "--:--") else extract_time(searchable)

    return {
        "date": date,
        "time": time_str,
        "title": title,
        "venue": "Sonic Ballroom",
        "city": "Köln",
        "tags": ", ".join(filtered_hits[:4]),
        "source": "sonic-ballroom.de",
    }


def scrape():
    log("\n=== SONIC BALLROOM KÖLN ===")
    results = []
    seen = set()
    detail_urls = set()

    for page_url in URLS:
        soup = fetch_soup(page_url, timeout=10)
        if not soup:
            continue

        inline_items = _extract_inline_events(soup, page_url)
        for item in inline_items:
            item.pop("_detail_url", None)
            item.pop("_hits", None)
            key = (item["date"], item["title"].lower())
            if key not in seen:
                seen.add(key)
                log(f"  [Sonic Ballroom] {item['date']} | {item['title']} -> TREFFER ({item['tags']})")
                results.append(item)

        detail_urls.update(_collect_detail_links(soup, page_url))

    if detail_urls:
        log(f"Prüfe verlinkte Sonic-Ballroom-Unterseiten: {len(detail_urls)}")
        with requests.Session() as session:
            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
                futures = [
                    executor.submit(_fetch_detail_page, session, url)
                    for url in sorted(detail_urls)
                ]
                for future in as_completed(futures):
                    item = future.result()
                    if item:
                        key = (item["date"], item["title"].lower())
                        if key not in seen:
                            seen.add(key)
                            log(f"  [Sonic Ballroom] {item['date']} | {item['title']} -> TREFFER ({item['tags']})")
                            results.append(item)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
