import re
import time
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from common import (
    TODAY, log, fetch_soup, clean_main_text,
    extract_date, extract_time, extract_json_ld_meta, check_match
)

URL = "https://flyinghigh-bonn.org/place/172/Alte%20VHS%20Bonn%20(neuer%20Standort)"


def scrape():
    log(f"\n=== ALTE VHS BONN / FLYINGHIGH ({URL}) ===")
    soup = fetch_soup(URL)
    if not soup:
        return []

    body_copy = BeautifulSoup(str(soup), "html.parser")
    for tag in body_copy(["nav", "header", "footer", "script", "style"]):
        tag.decompose()

    event_links = []
    seen_urls = set()

    for a in body_copy.find_all("a", href=True):
        full_url = urljoin(URL, a["href"]).split("#")[0].split("?")[0]
        if "flyinghigh-bonn.org/event/" not in full_url:
            continue
        if full_url in seen_urls:
            continue
        seen_urls.add(full_url)

        parent = a.find_parent(["article", "li", "div", "tr"]) or a
        snippet = " ".join(parent.get_text(" ", strip=True).split())[:350]
        event_links.append((full_url, snippet))

    log(f"Gefundene Event-Unterseiten (Alte VHS): {len(event_links)}")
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

        # Titel zuerst prüfen (fängt z.B. "am 14.11.26!" vor datumlosen Snippets ab)
        date = extract_date(title) or ld_date or extract_date(full_text) or extract_date(snippet)

        # 06:00 kommt oft aus UTC-Fallback-Timestamps -> lieber echte Uhrzeit aus dem Text nehmen
        time_str = extract_time(full_text)
        if time_str == "--:--":
            time_str = extract_time(snippet)
        if time_str == "--:--" and ld_time and ld_time != "06:00":
            time_str = ld_time

        matched, hits = check_match(f"{title}\n{snippet}\n{full_text}")

        if not matched:
            log(f"  [Alte VHS] {date or '????-??-??'} | {title} -> übersprungen")
            continue
        if date and date < TODAY:
            log(f"  [Alte VHS] {date} | {title} -> übersprungen (vergangen)")
            continue

        display_date = date or "????-??-??"
        log(f"  [Alte VHS] {display_date} | {title} -> TREFFER ({', '.join(hits[:3])})")
        results.append({
            "date": display_date,
            "time": time_str,
            "title": title,
            "venue": "Alte VHS",
            "city": "Bonn",
            "tags": ", ".join(hits[:4]),
            "source": "flyinghigh-bonn.org",
        })
        time.sleep(0.25)

    return results
