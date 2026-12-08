import json
import re
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from common import (
    HEADERS,
    check_match,
    extract_date,
    extract_time,
    is_valid_event_date,
    log,
)

URL = "https://www.blue-shell.de/programm"

_MONTHS = {
    "jan": "01", "januar": "01",
    "feb": "02", "februar": "02",
    "mär": "03", "maerz": "03", "märz": "03",
    "apr": "04", "april": "04",
    "mai": "05",
    "jun": "06", "juni": "06",
    "jul": "07", "juli": "07",
    "aug": "08", "august": "08",
    "sep": "09", "sept": "09", "september": "09",
    "okt": "10", "oktober": "10",
    "nov": "11", "november": "11",
    "dez": "12", "dezember": "12",
}

# Erkennt z. B. "10. Dez. 2026, 19:00"
_WIX_DATE_RE = re.compile(
    r"(\d{1,2})\.\s*([A-Za-zäöüÄÖÜ]+)\.?\s*(20\d{2})(?:,\s*(\d{1,2}:\d{2}))?",
    re.I,
)

# Erkennt Zeilen in der VORSCHAU wie "31.01. LEGENDARY PINK DODS" oder "13.03. THE ODES/TED MILTON (Blurt)"
_PREVIEW_LINE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.\s+(.+)$")


def _parse_json_ld(soup):
    found = []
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
            if not title or not is_valid_event_date(date_str):
                continue

            desc = " ".join(str(node.get("description", "")).split())
            ev_url = urljoin(URL, str(node.get("url", "")).strip()) if node.get("url") else URL
            matched, hits = check_match(f"{title}\n{desc}")
            if not matched:
                continue

            found.append({
                "date": date_str,
                "time": extract_time(start),
                "title": title[:160],
                "venue": "Blue Shell",
                "city": "Köln",
                "tags": ", ".join(dict.fromkeys(hits))[:120],
                "source": "blue-shell.de",
                "url": ev_url,
            })
    return found


def _parse_wix_cards(soup):
    """Parst die Wix-Events-Karten im oberen Programm-Block."""
    found = []
    # Wix Events nutzt [data-hook="events-card"] oder li-Items mit /event-details/
    cards = soup.select('[data-hook="events-card"], li[data-hook*="event"]')
    if not cards:
        # Fallback: Eltern-Container rund um /event-details/-Links
        seen_parents = set()
        for a in soup.select('a[href*="/event-details/"]'):
            box = a.find_parent(["li", "article", "section"]) or a.parent
            if box and id(box) not in seen_parents:
                seen_parents.add(id(box))
                cards.append(box)

    for card in cards:
        text = "\n".join(line.strip() for line in card.get_text("\n").splitlines() if line.strip())
        m = _WIX_DATE_RE.search(text)
        if not m:
            continue

        day = int(m.group(1))
        month = _MONTHS.get(m.group(2).lower().rstrip("."))
        year = int(m.group(3))
        if not month or not (1 <= day <= 31):
            continue
        date_str = f"{year}-{month}-{day:02d}"
        if not is_valid_event_date(date_str):
            continue

        time_str = m.group(4) or extract_time(text)

        # Titel aus Link oder erstem nicht-Datums-Block
        title_el = card.select_one('[data-hook="title"], a[href*="/event-details/"], h2, h3')
        title = " ".join(title_el.get_text(" ", strip=True).split()) if title_el else ""
        if not title or title.upper() in ("DETAILS", "TEILEN"):
            lines = [
                ln for ln in text.splitlines()
                if not _WIX_DATE_RE.search(ln)
                and ln.upper() not in ("DETAILS", "TEILEN", "MEHR LADEN")
                and not re.match(r"^(Mo|Di|Mi|Do|Fr|Sa|So)\.,", ln)
            ]
            title = lines[0] if lines else ""

        if not title or any(w in title.lower() for w in ("verlegt auf", "abgesagt", "cancelled")):
            continue

        link_el = card.select_one('a[href*="/event-details/"]')
        ev_url = urljoin(URL, link_el["href"].strip()) if link_el else URL

        matched, hits = check_match(f"{title}\n{text}")
        if not matched:
            continue

        found.append({
            "date": date_str,
            "time": time_str,
            "title": title[:160],
            "venue": "Blue Shell",
            "city": "Köln",
            "tags": ", ".join(dict.fromkeys(hits))[:120],
            "source": "blue-shell.de",
            "url": ev_url,
        })

    return found


def _parse_preview_list(soup):
    """Parst den unteren Textblock 'VORSCHAU 2026/27' (z. B. '31.01. LEGENDARY PINK DODS')."""
    found = []
    lines = [ln.strip() for ln in soup.get_text("\n").splitlines() if ln.strip()]

    in_preview = False
    current_year = 2026

    for ln in lines:
        if "VORSCHAU 2026/27" in ln.upper() or ln.upper() == "VORSCHAU":
            in_preview = True
            continue
        if not in_preview:
            continue
        if ln.startswith("Bei uns im Club erhältlich") or ln.startswith("Gefördert von"):
            break

        if re.fullmatch(r"20\d{2}", ln):
            current_year = int(ln)
            continue

        m = _PREVIEW_LINE_RE.match(ln)
        if not m:
            continue

        day = int(m.group(1))
        month = int(m.group(2))
        title = " ".join(m.group(3).split())
        if not (1 <= day <= 31 and 1 <= month <= 12):
            continue

        date_str = f"{current_year}-{month:02d}-{day:02d}"
        if not is_valid_event_date(date_str):
            continue

        # Schreibfehler auf der Blue-Shell-Seite für Legendary Pink Dots beim Matching mit abdecken
        match_blob = title
        if "legendary pink dods" in title.lower():
            match_blob += " Legendary Pink Dots"

        matched, hits = check_match(match_blob)
        if not matched:
            continue

        found.append({
            "date": date_str,
            "time": "",
            "title": title[:160],
            "venue": "Blue Shell",
            "city": "Köln",
            "tags": ", ".join(dict.fromkeys(hits))[:120],
            "source": "blue-shell.de",
            "url": URL,
        })

    return found


def scrape():
    log("\n=== BLUE SHELL KÖLN (blue-shell.de) ===")
    try:
        r = requests.get(URL, headers=HEADERS, timeout=15)
        if not r.ok:
            log(f"  [Blue Shell] HTTP {r.status_code} bei {URL}")
            return []
        r.encoding = "utf-8"
    except Exception as e:
        log(f"  [Blue Shell Fehler] {e}")
        return []

    soup = BeautifulSoup(r.text, "html.parser")
    items = (_parse_json_ld(soup) or _parse_wix_cards(soup)) + _parse_preview_list(soup)

    results = []
    seen = set()
    for ev in items:
        key = (ev["date"], ev["title"].lower())
        if key in seen:
            continue
        seen.add(key)
        log(f"  [Blue Shell] {ev['date']} | {ev['title']} -> TREFFER ({ev['tags']})")
        results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
