import json
import re
import time
from datetime import datetime
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
}

ALLOWED_CITIES = [
    "bonn", "köln", "koeln", "cologne", "düsseldorf", "duesseldorf",
    "koblenz", "leverkusen", "siegburg", "beuel"
]

EXCLUDED_CITIES = [
    "oberhausen", "bochum", "dortmund", "essen", "duisburg",
    "gelsenkirchen", "münster", "bielefeld", "aachen", "wuppertal"
]

KEYWORDS = [
    "darkwave", "dark wave", "coldwave", "cold wave", "post-punk", "postpunk",
    "post punk", "shoegaze", "80s wave", "80er wave", "new wave", "minimal synth",
    "synth-punk", "synthpunk", "synthwave", "ebm", "industrial", "goth", "gothic",
    "batcave", "nndw", "no wave", "drone", "noise", "ambient", "sound art",
    "experimental", "elektro-punk", "dark electro", "a night like this",
    "dark night awake", "just like heaven", "gothic tumult", "spleen", "noir",
    "da da dance", "sunglasses at night", "nuwavedisco", "nebelgrau", "dark unicorn"
]

BLACKLIST = [
    "floorshaker", "mothica", "windhand", "karaoke", "pub quiz", "quiz",
    "90er", "2000er", "trash", "comedy", "poetry slam", "kabarett",
    "60s soul", "northern soul", "indie disco", "chart", "ü30", "ü40",
    "stoner rock", "doom metal", "heavy metal", "death metal", "black metal",
    "hip-hop", "schlager", "karneval", "flohmarkt", "jonglieren", "repair café",
    "abifun", "mamma mia", "disney", "taylor", "bravo"
]

# SÄULE 1: Szene- & DIY-Portale
SCENE_PORTALS = [
    ("dark-party.de (Bonn)", "Bonn", "https://dark-party.de/?s=bonn"),
    ("dark-party.de (Köln)", "Köln", "https://dark-party.de/?s=k%C3%B6ln"),
    ("rhine.askapunk.de", "Rheinland", "https://rhine.askapunk.de/"),
    ("punkstelle.de", "Rheinland", "https://punkstelle.de/"),
    ("knox.p-u-n-k.de", "Rheinland", "https://knox.p-u-n-k.de/db/index.php?action=suche"),
]

# SÄULE 2: Off-Spaces (ohne strengen Keyword-Filter)
OFFSPACE_SOURCES = [
    ("Asimmetric Bar", "Köln", "https://asimmetric.de/"),
    ("674FM", "Köln", "https://674.fm/konzerte/"),
    ("Schleuse Zwei / Bilker Bunker", "Düsseldorf", "https://www.bilkerbunker.de/schleuse-zwei"),
]

# SÄULE 3: Clubs (Deep-Crawl auf Event-Unterseiten + Keyword-Filter)
CLUB_SOURCES = [
    {"name": "Kult41", "city": "Bonn", "url": "https://kult41.de/veranstaltungen/alle-termine", "hint": "/veranstaltungen/"},
    {"name": "Brotfabrik Bonn", "city": "Bonn", "url": "https://brotfabrik-bonn.de/#programm", "hint": ""},
    {"name": "Sonic Ballroom", "city": "Köln", "url": "https://www.sonic-ballroom.de/index.php/konzerte", "hint": "konzerte"},
    {"name": "Sonic Ballroom", "city": "Köln", "url": "https://www.sonic-ballroom.de/index.php/parties", "hint": "parties"},
    {"name": "Gebäude 9", "city": "Köln", "url": "https://www.gebaeude9.de/programmn25.html", "hint": ""},
    {"name": "MTC Köln", "city": "Köln", "url": "https://www.mtc-cologne.de/live-shows", "hint": ""},
    {"name": "Tsunami Club", "city": "Köln", "url": "https://tsunami-club.de/parties/", "hint": ""},
    {"name": "Tsunami Club", "city": "Köln", "url": "https://tsunami-club.de/konzerte/", "hint": ""},
    {"name": "Blue Shell", "city": "Köln", "url": "https://www.blue-shell.de/programm", "hint": ""},
    {"name": "Stadtgarten", "city": "Köln", "url": "https://www.stadtgarten.de/programm", "hint": "/programm/"},
    {"name": "Club Bahnhof Ehrenfeld", "city": "Köln", "url": "https://www.clubbahnhofehrenfeld.de/events", "hint": "/event"},
    {"name": "Bumann & Sohn", "city": "Köln", "url": "https://www.bumannundsohn.de/programm", "hint": "/programm/"},
    {"name": "Live Music Hall", "city": "Köln", "url": "https://www.livemusichall.de/veranstaltungen", "hint": ""},
    {"name": "Luxor Köln", "city": "Köln", "url": "https://www.luxor-koeln.de/programm/", "hint": ""},
    {"name": "E-Werk Köln", "city": "Köln", "url": "https://www.e-werk-cologne.com/programm/", "hint": ""},
    {"name": "Carlswerk Victoria", "city": "Köln", "url": "https://carlswerk-victoria.com/programm", "hint": ""},
    {"name": "Ratinger Hof", "city": "Düsseldorf", "url": "https://www.concertteam.de/ratinger-hof", "hint": ""},
    {"name": "Zakk Düsseldorf", "city": "Düsseldorf", "url": "https://zakk.de/programm/musik", "hint": "/event"},
    {"name": "Circus Maximus", "city": "Koblenz", "url": "https://circus-maximus.org/unser-kulturprogramm/", "hint": ""},
]

NOW = datetime.now()
TODAY = NOW.strftime("%Y-%m-%d")

def log(msg):
    print(msg, flush=True)

def fetch_soup(url, timeout=12):
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        return BeautifulSoup(r.text, "html.parser")
    except Exception as e:
        log(f"  [Fehler] {url}: {e}")
        return None

def clean_main_text(soup):
    copy = BeautifulSoup(str(soup), "html.parser")
    for tag in copy(["script", "style", "noscript", "svg", "nav", "footer", "header"]):
        tag.decompose()
    main = copy.find("main") or copy.find("article") or copy.body or copy
    lines = [line.strip() for line in main.get_text("\n").splitlines() if line.strip()]
    return "\n".join(lines)

def matches_keywords(text):
    lower = text.lower()
    if any(bad in lower for bad in BLACKLIST):
        return False, []
    hits = [kw for kw in KEYWORDS if kw in lower]
    return len(hits) > 0, hits

def extract_date(text):
    # 1. ISO-Format: 2026-12-15
    m = re.search(r"\b(202[5-9])-(\d{2})-(\d{2})\b", text)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    # 2. Deutsches Format mit Jahr: 15.12.2026 oder 15.12.26
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(202[5-9]|2[5-9])\b", text)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    # 3. Deutsches Format ohne Jahr: 15.12.
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(?!\d)", text)
    if m:
        d, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            y = NOW.year + (1 if mo < NOW.month else 0)
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return ""

def extract_time(text):
    m = re.search(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\s*(?:uhr|h)?\b", text, re.IGNORECASE)
    if m:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    return "--:--"

def clean_title(raw, venue=""):
    t = re.sub(r"\s+", " ", raw or "").strip()
    # Typische Suffixe wie "| Sonic Ballroom" oder "- Blue Shell" abschneiden
    t = re.split(r"\s+[|–—]\s+", t)[0].strip()
    if venue and t.lower().endswith(venue.lower()):
        t = t[: -len(venue)].strip(" -–|:")
    return t[:110]

def detect_city(text, fallback=""):
    low = text.lower()
    if any(w in low for w in ("bonn", "beuel")):
        return "Bonn"
    if any(w in low for w in ("köln", "koeln", "cologne")):
        return "Köln"
    if any(w in low for w in ("düsseldorf", "duesseldorf")):
        return "Düsseldorf"
    if "koblenz" in low:
        return "Koblenz"
    if "leverkusen" in low:
        return "Leverkusen"
    return fallback

def extract_json_ld_events(soup, default_venue, default_city, source_name, require_keywords=True):
    found = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except Exception:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data])
        for item in items:
            if not isinstance(item, dict):
                continue
            if "Event" not in str(item.get("@type", "")):
                continue
            title = clean_title(item.get("name", ""), default_venue)
            desc = str(item.get("description", ""))
            combined = f"{title} {desc}"
            if any(bad in combined.lower() for bad in BLACKLIST):
                continue
            ok, hits = matches_keywords(combined)
            if require_keywords and not ok:
                continue
            start = str(item.get("startDate", ""))
            date = extract_date(start)
            if not date or date < TODAY or not title:
                continue
            time_str = extract_time(start[11:16]) if len(start) >= 16 else extract_time(desc)
            loc_obj = item.get("location") if isinstance(item.get("location"), dict) else {}
            venue = loc_obj.get("name") or default_venue
            city = detect_city(json.dumps(loc_obj, ensure_ascii=False), default_city)
            tags = ", ".join(h.title() for h in hits[:3]) if hits else "Szene / Off-Space"
            found.append({
                "date": date,
                "time": time_str,
                "title": title,
                "venue": venue,
                "city": city,
                "tags": tags,
                "source": source_name,
            })
    return found

def extract_text_events(text, default_venue, default_city, source_name, filter_cities=False):
    events = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        date = extract_date(line)
        if not date or date < TODAY:
            continue
        block = " | ".join(lines[max(0, i - 1):min(len(lines), i + 3)])
        low = block.lower()
        if any(bad in low for bad in BLACKLIST):
            continue
        if any(ec in low for ec in EXCLUDED_CITIES):
            continue
        if filter_cities and not any(c in low for c in ALLOWED_CITIES):
            continue
        city = detect_city(block, default_city)
        if not city or city == "Rheinland":
            continue
        # Titel: aktuelle oder nächste sinnvolle Zeile ohne reines Datum
        cand = re.sub(r"\b\d{1,2}\.\d{1,2}\.(?:\d{2,4})?\b", "", line).strip(" |-–:,")
        if len(cand) < 4 and i + 1 < len(lines):
            cand = lines[i + 1].strip()
        title = clean_title(cand, default_venue)
        if len(title) < 3:
            continue
        _, hits = matches_keywords(block)
        tags = ", ".join(h.title() for h in hits[:3]) if hits else "Underground / DIY"
        events.append({
            "date": date,
            "time": extract_time(block),
            "title": title,
            "venue": default_venue,
            "city": city,
            "tags": tags,
            "source": source_name,
        })
    return events

# --- SÄULE 1: Szene- & DIY-Portale ---
def scrape_scene_portals():
    log("=== SÄULE 1: Szene- & DIY-Portale ===")
    results = []
    for name, city, url in SCENE_PORTALS:
        soup = fetch_soup(url)
        if not soup:
            continue
        ev = extract_json_ld_events(soup, name, city, name, require_keywords=False)
        if not ev:
            text = clean_main_text(soup)
            ev = extract_text_events(text, name, city, name, filter_cities=(city == "Rheinland"))
        log(f"  -> {name}: {len(ev)} Events extrahiert")
        results.extend(ev)
    return results

# --- SÄULE 2: Off-Spaces ---
def scrape_offspaces():
    log("=== SÄULE 2: Off-Spaces ===")
    results = []
    for name, city, url in OFFSPACE_SOURCES:
        soup = fetch_soup(url)
        if not soup:
            continue
        ev = extract_json_ld_events(soup, name, city, name, require_keywords=False)
        if not ev:
            text = clean_main_text(soup)
            ev = extract_text_events(text, name, city, name, filter_cities=False)
        log(f"  -> {name}: {len(ev)} Events extrahiert")
        results.extend(ev)
    return results

# --- SÄULE 3: Clubs (Deep-Crawl + Keyword-Filter) ---
def scrape_clubs():
    log("=== SÄULE 3: Clubs (Deep-Crawl + Keyword-Filter) ===")
    results = []
    skip_words = ("impressum", "datenschutz", "kontakt", "agb", "facebook", "instagram", "mailto:", "tel:", ".jpg", ".png", ".pdf", "tickets", "shop")

    for club in CLUB_SOURCES:
        soup = fetch_soup(club["url"])
        if not soup:
            continue

        club_events = []
        # 1. JSON-LD direkt auf der Übersichtsseite prüfen
        club_events.extend(extract_json_ld_events(soup, club["name"], club["city"], club["name"], require_keywords=True))

        # 2. Unterseiten in Reihenfolge öffnen (max. 20 pro Club)
        base_domain = urlparse(club["url"]).netloc
        links = []
        seen_links = set()
        for a in soup.find_all("a", href=True):
            full_url = urljoin(club["url"], a["href"]).split("#")[0]
            low_url = full_url.lower()
            if full_url in seen_links or urlparse(full_url).netloc != base_domain:
                continue
            if full_url.rstrip("/") == club["url"].split("#")[0].rstrip("/"):
                continue
            if any(sw in low_url for sw in skip_words):
                continue
            if club["hint"] and club["hint"] not in low_url:
                continue
            seen_links.add(full_url)
            links.append(full_url)

        for link in links[:20]:
            sub_soup = fetch_soup(link, timeout=8)
            if not sub_soup:
                continue
            sub_text = clean_main_text(sub_soup)
            ok, hits = matches_keywords(sub_text)
            if not ok:
                time.sleep(0.2)
                continue

            # Erst JSON-LD auf der Unterseite versuchen, sonst H1 + Regex
            ld_ev = extract_json_ld_events(sub_soup, club["name"], club["city"], club["name"], require_keywords=False)
            if ld_ev:
                club_events.extend(ld_ev)
            else:
                date = extract_date(sub_text)
                h1 = sub_soup.find("h1") or sub_soup.find("h2") or sub_soup.find("title")
                title = clean_title(h1.get_text(" ", strip=True) if h1 else "", club["name"])
                if date and date >= TODAY and len(title) >= 3:
                    club_events.append({
                        "date": date,
                        "time": extract_time(sub_text),
                        "title": title,
                        "venue": club["name"],
                        "city": club["city"],
                        "tags": ", ".join(h.title() for h in hits[:3]),
                        "source": club["name"],
                    })
            time.sleep(0.25)

        log(f"  -> {club['name']}: {len(club_events)} Events extrahiert (aus {min(len(links), 20)} Unterseiten)")
        results.extend(club_events)
    return results

def main():
    all_events = []
    all_events.extend(scrape_scene_portals())
    all_events.extend(scrape_offspaces())
    all_events.extend(scrape_clubs())

    if not all_events:
        log("0 Events gefunden – bestehende events.json bleibt zum Schutz unverändert.")
        return

    seen = set()
    final_events = []
    for e in all_events:
        date = str(e.get("date", "")).strip()
        title = str(e.get("title", "")).strip()
        loc = f"{e.get('city', '')} {e.get('venue', '')}".lower()
        if not date or not title or date < TODAY:
            continue
        if any(ec in loc for ec in EXCLUDED_CITIES):
            continue
        key = (date, re.sub(r"\W+", "", title.lower())[:16])
        if key not in seen:
            seen.add(key)
            final_events.append(e)

    final_events.sort(key=lambda x: (x.get("date", ""), x.get("time", "")))

    output = {
        "updated_at": NOW.strftime("%d.%m.%Y, %H:%M Uhr"),
        "events": final_events,
    }
    with open("events.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    log(f"Fertig! {len(final_events)} Events komplett ohne KI in events.json gespeichert.")

if __name__ == "__main__":
    main()
