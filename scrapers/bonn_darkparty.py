import re
import time
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from common import (
    TODAY, log, fetch_soup, clean_main_text,
    extract_date, extract_time, extract_json_ld_meta, check_match
)

URL = "https://dark-party.de/tag/bonn/"


def detect_bonn_venue(text):
    low = text.lower()
    venues = [
        ("kult41", "Kult41"),
        ("kult 41", "Kult41"),
        ("n8schicht", "N8schicht"),
        ("nachtschicht", "N8schicht"),
        ("pantheon", "Pantheon"),
        ("harmonie", "Harmonie"),
        ("brotfabrik", "Brotfabrik"),
        ("namenlos", "Namenlos"),
        ("bla", "Bla"),
        ("alte vhs", "Alte VHS"),
        ("klangstation", "Klangstation"),
        ("carpe noctem", "Carpe Noctem"),
    ]
    for needle, label in venues:
        if re.search(rf"\b{re.escape(needle)}\b", low):
            return label
    return "Bonn (siehe Info)"


def scrape():
    log(f"\n=== DARK-PARTY.DE BONN ({URL}) ===")
    soup = fetch_soup(URL)
    if not soup:
        return []

    body_copy = BeautifulSoup(str(soup), "html.parser")
    for tag in body_copy(["nav", "header", "footer", "aside"]):
        tag.decompose()

    articles = body_copy.find_all("article")
    if not articles:
        articles = body_copy.find_all(["div", "li"], class_=re.compile(r"(post|event|entry|item)", re.I))

    log(f"Gefundene Einträge auf dark-party.de: {len(articles)}")
    results = []
    seen_urls = set()

    for art in articles:
        link = art.find("a", href=True)
        url = urljoin(URL, link["href"]).split("#")[0] if link else ""
        if url and url in seen_urls:
            continue
        if url:
            seen_urls.add(url)

        h = art.find(["h1", "h2", "h3", "h4"]) or link
        raw_title = re.sub(r"\s+", " ", h.get_text(" ", strip=True)).strip() if h else ""
        if not raw_title or len(raw_title) < 3:
            continue

        card_text = art.get_text("\n", strip=True)
        date = extract_date(card_text) or extract_date(raw_title)
        time_str = extract_time(card_text)
        detail_text = card_text

        # Unterseite öffnen, falls Datum, Uhrzeit oder Location noch nicht komplett in der Übersicht stehen
        if url.startswith("https://dark-party.de/"):
            sub_soup = fetch_soup(url, timeout=10)
            if sub_soup:
                ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)
                detail_text = f"{card_text}\n{clean_main_text(sub_soup)}"
                date = ld_date or date or extract_date(detail_text)
                if time_str == "--:--":
                    time_str = ld_time or extract_time(detail_text)
            time.sleep(0.25)

        if not date or date < TODAY:
            log(f"  [dark-party] {date or '????-??-??'} | {raw_title} -> übersprungen (vergangen/kein Datum)")
            continue

        # Vorangestelltes Datum oder Ortszusätze wie "– Bonn" / "@ Kult41" sauber vom Titel trennen
        clean_title = re.sub(r"^\d{1,2}\.\d{1,2}\.(?:\d{2,4})?\s*[-–:|]\s*", "", raw_title).strip()
        clean_title = re.sub(r"\s*[@|-–]\s*(?:Bonn|Kult\s*41|N8schicht|Nachtschicht|Bla|Pantheon|Harmonie|Brotfabrik).*$", "", clean_title, flags=re.IGNORECASE).strip()

        venue = detect_bonn_venue(f"{raw_title}\n{detail_text}")
        _, hits = check_match(f"{raw_title}\n{detail_text}")
        tags = ", ".join(hits[:4]) if hits else "Dark / Wave Party"

        log(f"  [dark-party] {date} | {clean_title} @ {venue} -> TREFFER")
        results.append({
            "date": date,
            "time": time_str,
            "title": clean_title,
            "venue": venue,
            "city": "Bonn",
            "tags": tags,
            "source": "dark-party.de",
        })

    return results
