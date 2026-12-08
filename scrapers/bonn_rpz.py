import re
import time
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from common import (
    TODAY, log, fetch_soup, clean_main_text,
    extract_date, extract_time, extract_json_ld_meta, check_match
)

URL = "https://rpz-bonn.de/"


def scrape():
    log(f"\n=== RPZ BONN ({URL}#events) ===")
    soup = fetch_soup(URL)
    if not soup:
        return []

    # Gezielt den #events-Bereich suchen, falls vorhanden, sonst den Hauptinhalt
    events_section = soup.find(id="events")
    if events_section:
        container = events_section.find_parent(["section", "div"]) or events_section
    else:
        container = BeautifulSoup(str(soup), "html.parser")
        for tag in container(["nav", "header", "footer", "script", "style"]):
            tag.decompose()

    # Typische Event-Blöcke oder Unterseiten-Links im Event-Bereich einsammeln
    blocks = container.find_all(["article", "li", "div"], class_=re.compile(r"(event|termin|gig|konzert|card|item)", re.I))
    if not blocks:
        blocks = [container]

    candidates = []
    seen = set()

    for block in blocks:
        text = " ".join(block.get_text(" ", strip=True).split())
        if len(text) < 10:
            continue

        link = block.find("a", href=True)
        sub_url = ""
        if link:
            href = link["href"].strip()
            if not href.startswith("#") and not href.startswith("mailto:") and not href.startswith("tel:"):
                full_url = urljoin(URL, href).split("#")[0]
                if "rpz-bonn.de" in full_url and full_url != URL:
                    sub_url = full_url

        key = sub_url or text[:120]
        if key in seen:
            continue
        seen.add(key)
        candidates.append((block, sub_url))

    log(f"Gefundene Event-Blöcke auf RPZ Bonn: {len(candidates)}")
    results = []

    for block, sub_url in candidates:
        block_text = block.get_text("\n", strip=True)
        h = block.find(["h1", "h2", "h3", "h4", "strong"])
        title = re.sub(r"\s+", " ", h.get_text(" ", strip=True)).strip() if h else ""

        detail_text = block_text
        ld_title, ld_date, ld_time = "", "", ""

        if sub_url:
            sub_soup = fetch_soup(sub_url, timeout=10)
            if sub_soup:
                ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)
                detail_text = f"{block_text}\n{clean_main_text(sub_soup)}"
                if not title:
                    sub_h = sub_soup.find("h1") or sub_soup.find("h2")
                    title = re.sub(r"\s+", " ", sub_h.get_text(" ", strip=True)).strip() if sub_h else ""
            time.sleep(0.25)

        title = ld_title or title
        if not title or len(title) < 3 or title.lower() in {"events", "veranstaltungen", "mehr erfahren"}:
            continue

        date = ld_date or extract_date(detail_text)
        time_str = ld_time or extract_time(detail_text)
        matched, hits = check_match(f"{title}\n{detail_text}")

        if not matched:
            log(f"  [RPZ Bonn] {date or '????-??-??'} | {title} -> übersprungen")
            continue
        if date and date < TODAY:
            continue

        display_date = date or "????-??-??"
        log(f"  [RPZ Bonn] {display_date} | {title} -> TREFFER ({', '.join(hits[:3])})")
        results.append({
            "date": display_date,
            "time": time_str,
            "title": title,
            "venue": "RPZ Bonn",
            "city": "Bonn",
            "tags": ", ".join(hits[:4]),
            "source": "RPZ Bonn",
        })

    return results
