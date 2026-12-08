import json
import re
import time
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
}

KULT41_URL = "https://kult41.de/veranstaltungen/alle-termine"

KEYWORDS = [
    "post-punk", "postpunk", "post punk",
    "darkwave", "dark wave", "coldwave", "cold wave",
    "new wave", "80s wave", "80er wave", "minimal synth",
    "synth-punk", "synthpunk", "synthwave",
    "shoegaze", "goth", "gothic", "batcave",
    "ebm", "industrial", "nndw", "no wave",
    "drone", "noise", "experimental", "elektro-punk", "dark electro",
    "gothic tumult", "a night like this", "dark night awake", "spleen"
]

BAND_WHITELIST = [
    "and the banshees", "siouxsie",
    "joy division", "the cure", "bauhaus", "sisters of mercy",
    "molchat doma", "lebanon hanover", "she past away", "boy harsher",
    "killing joke", "gang of four", "christian death",
    "clan of xymox", "front 242", "deutsch-amerikanische freundschaft",
    "grauzone", "malaria!", "xmal deutschland"
]

MONTHS = {
    "januar": 1, "jan": 1, "februar": 2, "feb": 2, "märz": 3, "maerz": 3, "mär": 3,
    "april": 4, "apr": 4, "mai": 5, "juni": 6, "jun": 6, "juli": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "oktober": 10, "okt": 10,
    "november": 11, "nov": 11, "dezember": 12, "dez": 12
}

NOW = datetime.now()
TODAY = NOW.strftime("%Y-%m-%d")
MAX_DATE = (NOW + timedelta(days=90)).strftime("%Y-%m-%d")

def log(msg):
    print(msg, flush=True)

def fetch_soup(url, timeout=12):
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        r.encoding = "utf-8"
        return BeautifulSoup(r.text, "html.parser")
    except Exception as e:
        log(f"  [Fehler] {url}: {e}")
        return None

def clean_main_text(soup):
    copy = BeautifulSoup(str(soup), "html.parser")
    for tag in copy(["script", "style", "noscript", "svg", "nav", "footer", "header", "aside"]):
        tag.decompose()
    main = copy.find("main") or copy.find("article") or copy.body or copy
    lines = [line.strip() for line in main.get_text("\n").splitlines() if line.strip()]
    return "\n".join(lines)

def extract_date(text):
    # 1. ISO: 2026-12-15
    m = re.search(r"\b(202[5-9])-(\d{2})-(\d{2})\b", text)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    # 2. Ausgeschriebener Monat: 15. Dezember 2026
    m = re.search(r"\b(\d{1,2})\.?\s+([a-zäöü]{3,9})\.?(?:\s+(202[5-9]))?\b", text.lower())
    if m and m.group(2) in MONTHS:
        d, mo = int(m.group(1)), MONTHS[m.group(2)]
        y = int(m.group(3)) if m.group(3) else NOW.year + (1 if mo < NOW.month else 0)
        if 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    # 3. Numerisch mit Jahr: 15.12.2026 oder 15.12.26
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(202[5-9]|2[5-9])\b", text)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    # 4. Numerisch ohne Jahr: 15.12.
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(?!\d)", text)
    if m:
        d, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            y = NOW.year + (1 if mo < NOW.month else 0)
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return ""

def extract_time(text):
    m = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", text)
    if m:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    m = re.search(r"\b([01]?\d|2[0-3])(?:[.:]([0-5]\d))?\s*uhr\b", text, re.IGNORECASE)
    if m:
        return f"{int(m.group(1)):02d}:{m.group(2) or '00'}"
    return "--:--"

def extract_json_ld_meta(soup):
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except Exception:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data])
        for item in items:
            if isinstance(item, dict) and "Event" in str(item.get("@type", "")):
                start = str(item.get("startDate", ""))
                date = extract_date(start)
                time_str = extract_time(start[11:16]) if len(start) >= 16 else ""
                title = re.sub(r"\s+", " ", str(item.get("name", ""))).strip()
                return title, date, time_str
    return "", "", ""

def check_match(text):
    low = text.lower()
    kw_hits = [kw for kw in KEYWORDS if kw in low]
    band_hits = [f"Ref: {b}" for b in BAND_WHITELIST if b in low]
    all_hits = kw_hits + band_hits
    if all_hits:
        return True, all_hits
    return False, []

def scrape_kult41():
    log(f"=== KULT41 CHECK ({TODAY} bis {MAX_DATE}) ===")
    soup = fetch_soup(KULT41_URL)
    if not soup:
        return []

    body_copy = BeautifulSoup(str(soup), "html.parser")
    for tag in body_copy(["nav", "header", "footer"]):
        tag.decompose()

    event_links = []
    seen_urls = set()

    for a in body_copy.find_all("a", href=True):
        full_url = urljoin(KULT41_URL, a["href"]).split("#")[0].split("?")[0].rstrip("/")
        parsed = urlparse(full_url)
        if parsed.netloc != "kult41.de":
            continue

        # Nur echte Einzel-Events (/events/<slug>), KEINE Tag- oder Kategorie-Seiten
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) != 2 or parts[0] != "events":
            continue
        if parts[1] in ("tags", "tag", "kategorie", "category", "archiv"):
            continue

        if full_url in seen_urls:
            continue
        seen_urls.add(full_url)
        event_links.append(full_url)

    log(f"Gefundene echte Event-Seiten: {len(event_links)}")

    results = []
    for idx, url in enumerate(event_links, 1):
        sub_soup = fetch_soup(url, timeout=10)
        if not sub_soup:
            continue

        full_text = clean_main_text(sub_soup)
        header_block = "\n".join(full_text.splitlines()[:25])

        ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)
        h1 = sub_soup.find("h1") or sub_soup.find("h2")
        title = ld_title or (h1.get_text(" ", strip=True) if h1 else url.split("/")[-1])
        title = re.sub(r"\s+", " ", title).strip()

        date = ld_date or extract_date(header_block)
        time_str = ld_time or extract_time(header_block)
        matched, hits = check_match(full_text)

        if matched and date and (TODAY <= date <= MAX_DATE):
            log(f"  [{idx:02d}] {date} | {title} -> TREFFER ({', '.join(hits)})")
            results.append({
                "date": date,
                "time": time_str,
                "title": title,
                "venue": "Kult41",
                "city": "Bonn",
                "tags": ", ".join(hits[:4]),
                "source": "Kult41",
            })
        elif matched and date and date > MAX_DATE:
            log(f"  [{idx:02d}] {date} | {title} -> außerhalb 3-Monats-Fenster")
        else:
            log(f"  [{idx:02d}] {date or '????-??-??'} | {title} -> übersprungen")

        time.sleep(0.25)

    return results

def main():
    events = scrape_kult41()
    if not events:
        log("0 Treffer – events.json bleibt unverändert.")
        return

    events.sort(key=lambda x: (x.get("date", ""), x.get("time", "")))
    output = {
        "updated_at": NOW.strftime("%d.%m.%Y, %H:%M Uhr"),
        "events": events,
    }
    with open("events.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    log(f"\nFertig! {len(events)} Kult41-Events in events.json gespeichert.")

if __name__ == "__main__":
    main()
