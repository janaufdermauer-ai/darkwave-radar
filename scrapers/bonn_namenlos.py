import re
import time
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from common import (
    TODAY, log, fetch_soup, clean_main_text,
    extract_date, extract_time, extract_json_ld_meta, check_match
)

URL = "https://www.regioactive.de/location/bonn/namenlos-lJmncPFdnK"


def scrape():
    log(f"\n=== NAMENLOS / REGIOACTIVE ({URL}) ===")
    soup = fetch_soup(URL)
    if not soup:
        return []

    body_copy = BeautifulSoup(str(soup), "html.parser")
    for tag in body_copy(["nav", "header", "footer"]):
        tag.decompose()

    event_links = []
    seen_urls = set()

    for a in body_copy.find_all("a", href=True):
        full_url = urljoin(URL, a["href"]).split("#")[0].split("?")[0]
        if "regioactive.de/" not in full_url:
            continue
        if not any(seg in full_url for seg in ("/konzert/", "/party/", "/veranstaltung/", "/event/")):
            continue
        if full_url in seen_urls:
            continue
        seen_urls.add(full_url)

        parent = a.find_parent(["article", "li", "div", "tr"]) or a
        snippet = " ".join(parent.get_text(" ", strip=True).split())[:350]
        event_links.append((full_url, snippet))

    log(f"Gefundene Event-Unterseiten: {len(event_links)}")
    results = []

    for url, snippet in event_links:
        sub_soup = fetch_soup(url, timeout=10)
        if not sub_soup:
            continue

        full_text = clean_main_text(sub_soup)
        ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)
        h1 = sub_soup.find("h1") or sub_soup.find("h2")
        title = ld_title or (h1.get_text(" ", strip=True) if h1 else "")
        title = re.sub(r"\s+", " ", title).strip()
        if not title:
            continue

        date = ld_date or extract_date(url) or extract_date(snippet) or extract_date(full_text)
        time_str = ld_time or extract_time(snippet) or extract_time(full_text)
        matched, hits = check_match(f"{title}\n{snippet}\n{full_text}")

        if not matched:
            log(f"  [Namenlos] {date or '????-??-??'} | {title} -> übersprungen")
            continue
        if date and date < TODAY:
            continue

        display_date = date or "????-??-??"
        log(f"  [Namenlos] {display_date} | {title} -> TREFFER ({', '.join(hits[:3])})")
        results.append({
            "date": display_date,
            "time": time_str,
            "title": title,
            "venue": "Namenlos",
            "city": "Bonn",
            "tags": ", ".join(hits[:4]),
            "source": "Regioactive",
        })
        time.sleep(0.25)

    return results
