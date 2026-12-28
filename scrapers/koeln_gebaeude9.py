import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from common import (
    HEADERS, TODAY, log, fetch_soup, clean_main_text,
    extract_date, extract_time, extract_json_ld_meta, check_match,
    classify_event_type,
)

BASE_URL = "https://www.gebaeude9.de/"
FALLBACK_URL = "https://www.gebaeude9.de/programmn25.html"
MAX_WORKERS = 8

IGNORE_PAGES = {
    "", "index.html", "programmn25.html", "programm.html", "archiv.html",
    "kontakt.html", "impressum.html", "datenschutz.html", "info.html",
    "anfahrt.html", "tickets.html", "newsletter.html", "gaestebuch.html",
}


def _resolve_program_url():
    """Sucht den aktuellen Programm-Link auf der Startseite (Fallback: programmn25.html)."""
    soup = fetch_soup(BASE_URL)
    if not soup:
        return FALLBACK_URL
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        text = a.get_text(" ", strip=True).lower()
        if "programm" in href.lower() or "programm" in text:
            return urljoin(BASE_URL, href).split("#")[0].split("?")[0]
    return FALLBACK_URL


def _fetch_event_detail(session, url, snippet):
    try:
        r = session.get(url, headers=HEADERS, timeout=6)
        r.raise_for_status()
        if not r.encoding or r.encoding.lower() == "iso-8859-1":
            r.encoding = "cp1252"
        sub_soup = BeautifulSoup(r.text, "html.parser")
    except Exception:
        return None

    full_text = clean_main_text(sub_soup)
    ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)

    h = sub_soup.find(["h1", "h2", "h3"])
    raw_title = ld_title or (h.get_text(" ", strip=True) if h else "")
    if not raw_title:
        raw_title = snippet.split("–")[0].split("|")[0][:90]
    title = re.sub(r"\s+", " ", raw_title).strip()
    if not title or len(title) < 2:
        return None

    date = ld_date or extract_date(full_text) or extract_date(snippet)
    time_str = ld_time or extract_time(full_text)
    if time_str == "--:--":
        time_str = extract_time(snippet)

    matched, hits = check_match(f"{title}\n{snippet}\n{full_text}", title=title)
    if not matched or (date and date < TODAY):
        return None

    display_date = date or "????-??-??"
    ev_type = classify_event_type(title, text=full_text, tags=hits, source="gebaeude9.de")
    return {
        "date": display_date,
        "time": time_str,
        "title": title,
        "venue": "Gebäude 9",
        "city": "Köln",
        "type": ev_type,
        "tags": ", ".join(hits[:4]),
        "source": "gebaeude9.de",
        "url": url,
        "_hits_preview": ", ".join(hits[:3]),
    }


def scrape():
    url = _resolve_program_url()
    log(f"\n=== GEBÄUDE 9 KÖLN ({url}) ===")
    soup = fetch_soup(url)
    if not soup:
        return []

    body_copy = BeautifulSoup(str(soup), "html.parser")
    for tag in body_copy(["nav", "header", "footer", "script", "style"]):
        tag.decompose()

    event_links = []
    seen_urls = set()
    skipped_past = 0

    for a in body_copy.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        full_url = urljoin(url, href).split("#")[0].split("?")[0]
        if "gebaeude9.de/" not in full_url or not full_url.endswith(".html"):
            continue

        page_name = full_url.rsplit("/", 1)[-1].lower()
        if page_name in IGNORE_PAGES or page_name.startswith("programm"):
            continue
        if full_url in seen_urls:
            continue
        seen_urls.add(full_url)

        parent = a.find_parent(["tr", "li", "article", "p", "div"]) or a
        snippet = " ".join(parent.get_text(" ", strip=True).split())[:350]

        pre_date = extract_date(snippet)
        if pre_date and pre_date < TODAY:
            skipped_past += 1
            continue

        event_links.append((full_url, snippet))

    log(f"Zu prüfende Event-Seiten (Gebäude 9): {len(event_links)} (vorab übersprungen: {skipped_past})")
    results = []

    with requests.Session() as session:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = [
                executor.submit(_fetch_event_detail, session, ev_url, snippet)
                for ev_url, snippet in event_links
            ]
            for future in as_completed(futures):
                item = future.result()
                if item:
                    preview = item.pop("_hits_preview", "")
                    log(f"  [Gebäude 9] {item['date']} | {item['title']} -> TREFFER ({preview})")
                    results.append(item)

    deduped = {}
    for item in results:
        norm_title = re.sub(
            r"\s*(?:[-–—|/:·‧•+]|//|\(|\b(?:these\s+killing\s+times|live|tour|202\d|einlass|beginn|ausverkauft|sold\s+out|verlegt)\b).*$",
            "",
            item["title"],
            flags=re.I,
        ).strip().lower()
        key = (item["date"], norm_title)

        if key not in deduped:
            deduped[key] = item
        else:
            old_item = deduped[key]
            if "einlass" in old_item["title"].lower() or len(item["title"]) < len(old_item["title"]):
                deduped[key] = item

    results = list(deduped.values())
    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
