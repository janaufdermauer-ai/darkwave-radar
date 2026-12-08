import json
import time
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from common import (
    HEADERS,
    check_match,
    clean_main_text,
    extract_date,
    extract_time,
    is_valid_event_date,
    log,
)

LIST_URL = "https://edp-koeln.de/events/"


def _collect_event_entries(soup):
    """Liest alle Events (Datum, Zeit, Titel, Detail-URL, Vorschautext) aus /events/."""
    entries = []
    seen_urls = set()

    # 1. Aus JSON-LD auf /events/
    for sc in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = (sc.string or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue

        stack = data if isinstance(data, list) else [data]
        while stack:
            node = stack.pop(0)
            if isinstance(node, list):
                stack.extend(node)
                continue
            if not isinstance(node, dict):
                continue
            if "@graph" in node:
                g = node["@graph"]
                stack.extend(g if isinstance(g, list) else [g])

            if "Event" not in str(node.get("@type", "")):
                continue

            title = " ".join(str(node.get("name", "")).split())
            start = str(node.get("startDate", ""))
            date_str = extract_date(start)
            ev_url = urljoin(LIST_URL, str(node.get("url", "")).strip())
            if not title or not is_valid_event_date(date_str) or not ev_url or ev_url in seen_urls:
                continue

            seen_urls.add(ev_url)
            entries.append({
                "date": date_str,
                "time": extract_time(start),
                "title": title,
                "url": ev_url,
                "teaser": " ".join(str(node.get("description", "")).split()),
            })

    # 2. Ergänzend aus HTML-Karten (.tribe-events-calendar-list__event)
    for card in soup.select("article.tribe-events-calendar-list__event, .tribe-events-calendar-list__event-row"):
        link_el = card.select_one(".tribe-events-calendar-list__event-title a[href]")
        if not link_el:
            continue
        ev_url = urljoin(LIST_URL, link_el["href"].strip())
        if ev_url in seen_urls:
            continue

        title = " ".join(link_el.get_text(" ", strip=True).split())
        time_el = card.select_one("time[datetime]")
        raw_dt = time_el["datetime"] if time_el and time_el.has_attr("datetime") else ""
        full_text = " ".join(card.get_text(" ", strip=True).split())
        date_str = extract_date(raw_dt) or extract_date(full_text)
        if not title or not is_valid_event_date(date_str):
            continue

        seen_urls.add(ev_url)
        entries.append({
            "date": date_str,
            "time": extract_time(raw_dt) or extract_time(full_text),
            "title": title,
            "url": ev_url,
            "teaser": full_text,
        })

    return entries


def _enrich_from_detail(entry):
    """Lädt die Detailseite (/event/...) für vollständigen Text & Veranstaltung-Tags."""
    try:
        time.sleep(0.4)
        r = requests.get(entry["url"], headers=HEADERS, timeout=12)
        if not r.ok:
            return entry["teaser"]
        r.encoding = "utf-8"
        soup = BeautifulSoup(r.text, "html.parser")

        # Veranstaltung-Tags & Beschreibung aus dem Event-Container ziehen
        content = (
            soup.select_one(".tribe-events-single-event-description")
            or soup.select_one("#tribe-events-content")
            or soup
        )
        meta = soup.select_one(".tribe-events-meta-group-details, .tribe-events-single-section")
        detail_text = clean_main_text(content)
        meta_text = " ".join(meta.get_text(" ", strip=True).split()) if meta else ""
        return f"{entry['teaser']}\n{detail_text}\n{meta_text}"
    except Exception:
        return entry["teaser"]


def scrape():
    log("\n=== EM DRÜGGE PITTER KÖLN (edp-koeln.de) ===")
    try:
        r = requests.get(LIST_URL, headers=HEADERS, timeout=12)
        if not r.ok:
            log(f"  [EDP] HTTP {r.status_code} bei {LIST_URL}")
            return []
        r.encoding = "utf-8"
    except Exception as e:
        log(f"  [EDP Fehler] {e}")
        return []

    entries = _collect_event_entries(BeautifulSoup(r.text, "html.parser"))
    log(f"  [EDP] {len(entries)} Events gefunden, prüfe Details...")

    results = []
    seen = set()
    for entry in entries:
        full_text = _enrich_from_detail(entry)
        matched, hits = check_match(f"{entry['title']}\n{full_text}")
        if not matched:
            continue

        key = (entry["date"], entry["title"].lower())
        if key in seen:
            continue
        seen.add(key)

        tags_str = ", ".join(dict.fromkeys(hits))[:120]
        log(f"  [EDP] {entry['date']} | {entry['title']} -> TREFFER ({tags_str})")
        results.append({
            "date": entry["date"],
            "time": entry["time"],
            "title": entry["title"][:160],
            "venue": "Em Drügge Pitter",
            "city": "Köln",
            "tags": tags_str,
            "source": "edp-koeln.de",
            "url": entry["url"],
        })

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
