import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from common import (
    TODAY, log, fetch_soup, clean_main_text,
    HEADERS, TODAY, log, fetch_soup, clean_main_text,
    extract_date, extract_time, extract_json_ld_meta, check_match
)

URL = "https://kult41.de/veranstaltungen/alle-termine"
MAX_WORKERS = 8


def _fetch_event_detail(session, url, snippet):
    try:
        r = session.get(url, headers=HEADERS, timeout=6)
        r.raise_for_status()
        r.encoding = "utf-8"
        sub_soup = BeautifulSoup(r.text, "html.parser")
    except Exception:
        return None

    full_text = clean_main_text(sub_soup)
    ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)
    h1 = sub_soup.find("h1") or sub_soup.find("h2")
    title = ld_title or (h1.get_text(" ", strip=True) if h1 else url.split("/")[-1])
    title = re.sub(r"\s+", " ", title).strip()

    date = ld_date or extract_date(full_text) or extract_date(snippet)
    time_str = ld_time or extract_time(full_text)
    matched, hits = check_match(full_text)

    if not matched or (date and date < TODAY):
        return None

    display_date = date or "????-??-??"
    return {
        "date": display_date,
        "time": time_str,
        "title": title,
        "venue": "Kult41",
        "city": "Bonn",
        "tags": ", ".join(hits[:4]),
        "source": "Kult41",
        "_hits_preview": ", ".join(hits[:3]),
    }


def scrape():
@@ -22,6 +59,7 @@ def scrape():

    event_links = []
    seen_urls = set()
    skipped_past = 0

    for a in body_copy.find_all("a", href=True):
        full_url = urljoin(URL, a["href"]).split("#")[0].split("?")[0].rstrip("/")
@@ -36,40 +74,30 @@ def scrape():

        parent = a.find_parent(["article", "li", "div"]) or a
        snippet = " ".join(parent.get_text(" ", strip=True).split())[:300]
        event_links.append((full_url, snippet))

    log(f"Gefundene Event-Seiten: {len(event_links)}")
    results = []

    for url, snippet in event_links:
        sub_soup = fetch_soup(url, timeout=10)
        if not sub_soup:
        # Vergangene Events direkt überspringen, ohne die Unterseite zu laden
        pre_date = extract_date(snippet)
        if pre_date and pre_date < TODAY:
            skipped_past += 1
            continue

        full_text = clean_main_text(sub_soup)
        ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)
        h1 = sub_soup.find("h1") or sub_soup.find("h2")
        title = ld_title or (h1.get_text(" ", strip=True) if h1 else url.split("/")[-1])
        title = re.sub(r"\s+", " ", title).strip()

        date = ld_date or extract_date(full_text) or extract_date(snippet)
        time_str = ld_time or extract_time(full_text)
        matched, hits = check_match(full_text)
        event_links.append((full_url, snippet))

        if not matched or (date and date < TODAY):
            continue
    log(f"Zu prüfende Event-Seiten: {len(event_links)} (vorab übersprungen: {skipped_past})")
    results = []

        display_date = date or "????-??-??"
        log(f"  [Kult41] {display_date} | {title} -> TREFFER ({', '.join(hits[:3])})")
        results.append({
            "date": display_date,
            "time": time_str,
            "title": title,
            "venue": "Kult41",
            "city": "Bonn",
            "tags": ", ".join(hits[:4]),
            "source": "Kult41",
        })
        time.sleep(0.25)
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
