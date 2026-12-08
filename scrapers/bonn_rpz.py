import re
import time
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from common import (
    TODAY, log, fetch_soup, clean_main_text,
    extract_date, extract_time, extract_json_ld_meta, check_match
)

URL = "https://rpz-bonn.de/"

IGNORE_TITLES = {
    "events",
    "veranstaltungen",
    "mehr erfahren",
    "what are you looking for?",
    "what are you looking for",
    "suche",
    "search",
}


def scrape():
    log(f"\n=== RPZ BONN ({URL}#events) ===")
    soup = fetch_soup(URL)
    if not soup:
        return []

    clean_soup = BeautifulSoup(str(soup), "html.parser")
    for tag in clean_soup(["nav", "header", "footer", "script", "style", "form", "aside"]):
        tag.decompose()

    events_section = clean_soup.find(id="events")
    if events_section:
        container = events_section.find_parent(["section", "div"]) or events_section
    else:
        container = clean_soup

    # Nur echte Event-Karten oder Links auf Event-Unterseiten suchen (keinen Gesamtseiten-Fallback!)
    blocks = container.find_all(["article", "li"], class_=re.compile(r"(event|termin|gig|konzert|tribe)", re.I))
    if not blocks:
        blocks = [
            a.find_parent(["article", "li", "div"]) or a
            for a in container.find_all("a", href=True)
            if any(seg in a["href"].lower() for seg in ("/event/", "/events/", "/veranstaltung/", "/konzert/"))
        ]

    candidates = []
    seen = set()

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
        candidates.append((block, sub_url))

    log(f"Gefundene Event-Blöcke auf RPZ Bonn: {len(candidates)}")
    results = []

    for block, sub_url in candidates:
        block_text = block.get_text("\n", strip=True)
        h = block.find(["h1", "h2", "h3", "h4"])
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

        title = (ld_title or title).strip()
        if not title or len(title) < 3 or title.lower() in IGNORE_TITLES:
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
