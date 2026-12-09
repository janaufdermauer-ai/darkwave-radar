import re
import time
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from common import (
    TODAY, log, fetch_soup, clean_main_text,
    extract_time, check_match, classify_event_type
)

URL = "https://qrushapp.de/eventfinder/bonn/locations/namenlos-bonn"

QRUSH_MONTHS = {
    "jan": 1, "feb": 2, "mär": 3, "mrz": 3, "apr": 4, "mai": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "okt": 10, "nov": 11, "dez": 12,
}

# Partynamen, die nur gelten sollen, wenn sie im Titel stehen (nicht in "Weitere Events"-Boxen)
TITLE_ONLY_KEYWORDS = {
    "just like heaven",
    "gothic tumult",
    "a night like this",
    "dark night awake",
    "spleen",
}


def parse_qrush_date(text):
    m = re.search(r"\b(\d{1,2})\s+(jan|feb|mär|mrz|apr|mai|jun|jul|aug|sep|okt|nov|dez)\b", text.lower())
    if m:
        day = int(m.group(1))
        month = QRUSH_MONTHS[m.group(2)]
        year = int(TODAY[:4])
        if month < int(TODAY[5:7]) - 1:
            year += 1
        return f"{year:04d}-{month:02d}-{day:02d}"
    return ""


def extract_qrush_main_description(soup):
    if not soup:
        return ""
    text = clean_main_text(soup)
    cutoff_markers = [
        "weitere events",
        "ähnliche events",
        "mehr im namenlos",
        "das könnte dir auch gefallen",
        "weitere veranstaltungen",
    ]
    low = text.lower()
    cut_pos = len(text)
    for marker in cutoff_markers:
        idx = low.find(marker)
        if idx != -1 and idx < cut_pos:
            cut_pos = idx
    return text[:cut_pos].strip()


def scrape():
    log(f"\n=== QRUSH NAMENLOS BONN ({URL}) ===")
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
        if "/eventfinder/bonn/events/" not in full_url:
            continue
        if full_url in seen_urls:
            continue
        seen_urls.add(full_url)

        parent = a.find_parent(["article", "li", "div"]) or a
        snippet = " ".join(parent.get_text(" ", strip=True).split())[:350]
        event_links.append((full_url, snippet))

    log(f"Gefundene Qrush-Event-Links: {len(event_links)}")
    results = []

    for url, snippet in event_links:
        sub_soup = fetch_soup(url, timeout=10)
        detail_text = extract_qrush_main_description(sub_soup)
        combined = f"{snippet}\n{detail_text}"

        h1 = sub_soup.find("h1") if sub_soup else None
        title = re.sub(r"\s+", " ", h1.get_text(" ", strip=True)).strip() if h1 else ""
        if not title:
            parts = [p.strip() for p in snippet.split("/") if p.strip()]
            title = parts[-1][:80] if parts else url.split("/")[-1]

        date = parse_qrush_date(combined)
        time_str = extract_time(snippet) or extract_time(detail_text)
        matched, hits = check_match(f"{title}\n{detail_text}", title=title)

        title_low = title.lower()
        filtered_hits = [
            h for h in hits
            if h not in TITLE_ONLY_KEYWORDS or h in title_low
        ]

        if not filtered_hits:
            log(f"  [Qrush] {date or '????-??-??'} | {title} -> übersprungen")
            continue
        if date and date < TODAY:
            continue

        display_date = date or "????-??-??"
        ev_type = classify_event_type(title, text=detail_text, tags=filtered_hits, source="Qrush")
        log(f"  [Qrush] {display_date} | {title} -> TREFFER ({', '.join(filtered_hits[:3])})")
        results.append({
            "date": display_date,
            "time": time_str,
            "title": title,
            "venue": "Namenlos",
            "city": "Bonn",
            "type": ev_type,
            "tags": ", ".join(filtered_hits[:4]),
            "source": "Qrush",
            "url": url,
        })
        time.sleep(0.25)

    return results
