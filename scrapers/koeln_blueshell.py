import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from common import (
    HEADERS, TODAY, log, fetch_soup, clean_main_text,
    extract_date, extract_time, extract_json_ld_meta, check_match
)

URL = "https://www.blue-shell.de/programm"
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
    raw_title = ld_title or (h1.get_text(" ", strip=True) if h1 else "")
    title = re.sub(r"\s+", " ", raw_title).strip()
    if not title or len(title) < 2:
        return None

    date = ld_date or extract_date(full_text) or extract_date(snippet)
    time_str = ld_time or extract_time(full_text)
    if time_str == "--:--":
        time_str = extract_time(snippet)

    matched, hits = check_match(f"{title}\n{snippet}\n{full_text}")
    if not matched or (date and date < TODAY):
        return None

    display_date = date or "????-??-??"
    return {
        "date": display_date,
        "time": time_str,
        "title": title,
        "venue": "Blue Shell",
        "city": "Köln",
        "tags": ", ".join(hits[:4]),
        "source": "blue-shell.de",
        "_hits_preview": ", ".join(hits[:3]),
    }


def scrape():
    log(f"\n=== BLUE SHELL KÖLN ({URL}) ===")
    soup = fetch_soup(URL)
    if not soup:
        return []

    body_copy = BeautifulSoup(str(soup), "html.parser")
    for tag in body_copy(["nav", "header", "footer", "script", "style"]):
        tag.decompose()

    event_links = []
    seen_urls = set()
    skipped_past = 0

    for a in body_copy.find_all("a", href=True):
        full_url = urljoin(URL, a["href"]).split("#")[0].split("?")[0].rstrip("/")
        if "blue-shell.de/events/" not in full_url:
            continue
        slug = full_url.split("/events/")[-1]
        if not slug or "/" in slug:
            continue
        if full_url in seen_urls:
            continue
        seen_urls.add(full_url)

        parent = a.find_parent(["article", "li", "div"]) or a
        snippet = " ".join(parent.get_text(" ", strip=True).split())[:350]

        pre_date = extract_date(snippet)
        if pre_date and pre_date < TODAY:
            skipped_past += 1
            continue

        event_links.append((full_url, snippet))

    log(f"Zu prüfende Event-Seiten (Blue Shell): {len(event_links)} (vorab übersprungen: {skipped_past})")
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
                    log(f"  [Blue Shell] {item['date']} | {item['title']} -> TREFFER ({preview})")
                    results.append(item)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
