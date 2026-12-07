import json
import os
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

# Schlagworte für den Volltext-Filter auf Club-Seiten
KEYWORDS = [
    "darkwave", "dark wave", "coldwave", "cold wave", "post-punk", "postpunk",
    "post punk", "shoegaze", "80s wave", "80er wave", "new wave", "minimal synth",
    "synth-punk", "synthpunk", "synthwave", "ebm", "industrial", "goth", "gothic",
    "batcave", "nndw", "no wave", "drone", "noise", "ambient", "sound art",
    "experimental", "elektro-punk", "dark electro", "a night like this",
    "dark night awake", "just like heaven", "gothic tumult", "spleen", "noir",
    "da da dance", "sunglasses at night", "nuwavedisco", "nebelgrau", "dark unicorn"
]

# Harte Ausschlusswörter
BLACKLIST = [
    "floorshaker", "mothica", "windhand", "karaoke", "pub quiz", "quiz",
    "90er", "2000er", "trash", "comedy", "poetry slam", "kabarett",
    "60s soul", "northern soul", "indie disco", "chart", "ü30", "ü40",
    "stoner rock", "doom metal", "heavy metal", "death metal", "black metal",
    "hip-hop", "schlager", "karneval", "flohmarkt", "jonglieren", "repair café"
]

# SÄULE 1: Szene- & DIY-Portale (bereits nach Genre vorsortiert)
SCENE_PORTALS = [
    ("dark-party.de (Bonn)", "Bonn", "https://dark-party.de/?s=bonn"),
    ("dark-party.de (Köln)", "Köln", "https://dark-party.de/?s=k%C3%B6ln"),
    ("livegigs.de (Wave/Gothic)", "Rheinland", "https://www.livegigs.de/events/wave-gothic"),
    ("livegigs.de (Post-Punk)", "Rheinland", "https://www.livegigs.de/events/post-punk"),
    ("rhine.askapunk.de", "Rheinland", "https://rhine.askapunk.de/"),
    ("punkstelle.de", "Rheinland", "https://punkstelle.de/"),
    ("knox.p-u-n-k.de", "Rheinland", "https://knox.p-u-n-k.de/db/index.php?action=suche"),
]

# SÄULE 2: Off-Spaces & Szene-Läden (direkt übernehmen, nur Blacklist)
OFFSPACE_SOURCES = [
    ("Asimmetric Bar", "Köln", "https://asimmetric.de/"),
    ("674FM", "Köln", "https://674.fm/konzerte/"),
    ("Schleuse Zwei / Bilker Bunker", "Düsseldorf", "https://www.bilkerbunker.de/schleuse-zwei"),
    ("Namenlos Bonn (Regioactive)", "Bonn", "https://www.regioactive.de/location/bonn/namenlos-lJmncPFdnK"),
]

# SÄULE 3: Clubs (Übersicht + Deep-Crawl auf Unterseiten mit Keyword-Filter)
CLUB_SOURCES = [
    {"name": "Kult41", "city": "Bonn", "url": "https://kult41.de/veranstaltungen/alle-termine", "hint": "/veranstaltungen/"},
    {"name": "Brotfabrik Bonn", "city": "Bonn", "url": "https://brotfabrik-bonn.de/#programm", "hint": ""},
    {"name": "Sonic Ballroom (Konzerte)", "city": "Köln", "url": "https://www.sonic-ballroom.de/index.php/konzerte", "hint": "konzerte"},
    {"name": "Sonic Ballroom (Parties)", "city": "Köln", "url": "https://www.sonic-ballroom.de/index.php/parties", "hint": "parties"},
    {"name": "Gebäude 9", "city": "Köln", "url": "https://www.gebaeude9.de/programmn25.html", "hint": ""},
    {"name": "MTC Köln (Live)", "city": "Köln", "url": "https://www.mtc-cologne.de/live-shows", "hint": ""},
    {"name": "MTC Köln (Info/Parties)", "city": "Köln", "url": "https://www.mtc-cologne.de/about", "hint": ""},
    {"name": "Tsunami Club (Parties)", "city": "Köln", "url": "https://tsunami-club.de/parties/", "hint": ""},
    {"name": "Tsunami Club (Konzerte)", "city": "Köln", "url": "https://tsunami-club.de/konzerte/", "hint": ""},
    {"name": "Blue Shell", "city": "Köln", "url": "https://www.blue-shell.de/programm", "hint": ""},
    {"name": "Stadtgarten", "city": "Köln", "url": "https://www.stadtgarten.de/programm", "hint": "/programm/"},
    {"name": "Club Bahnhof Ehrenfeld", "city": "Köln", "url": "https://www.clubbahnhofehrenfeld.de/events", "hint": "/event"},
    {"name": "Bumann & Sohn", "city": "Köln", "url": "https://www.bumannundsohn.de/programm", "hint": "/programm/"},
    {"name": "Live Music Hall (Events)", "city": "Köln", "url": "https://www.livemusichall.de/veranstaltungen", "hint": ""},
    {"name": "Live Music Hall (Parties)", "city": "Köln", "url": "https://www.livemusichall.de/parties", "hint": ""},
    {"name": "Luxor Köln", "city": "Köln", "url": "https://www.luxor-koeln.de/programm/", "hint": ""},
    {"name": "E-Werk Köln", "city": "Köln", "url": "https://www.e-werk-cologne.com/programm/", "hint": ""},
    {"name": "Carlswerk Victoria", "city": "Köln", "url": "https://carlswerk-victoria.com/programm", "hint": ""},
    {"name": "Ratinger Hof", "city": "Düsseldorf", "url": "https://www.concertteam.de/ratinger-hof", "hint": ""},
    {"name": "Zakk Düsseldorf", "city": "Düsseldorf", "url": "https://zakk.de/programm/musik", "hint": "/event"},
    {"name": "Circus Maximus", "city": "Koblenz", "url": "https://circus-maximus.org/unser-kulturprogramm/", "hint": ""},
]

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
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header"]):
        tag.decompose()
    main = soup.find("main") or soup.find("article") or soup.body or soup
    lines = [line.strip() for line in main.get_text("\n").splitlines() if line.strip()]
    return "\n".join(lines)

def matches_keywords(text):
    lower = text.lower()
    if any(bad in lower for bad in BLACKLIST):
        return False, []
    hits = [kw for kw in KEYWORDS if kw in lower]
    return len(hits) > 0, hits

# --- SÄULE 1: Szene- & DIY-Portale ---
def scrape_scene_portals():
    log("=== SÄULE 1: Szene- & DIY-Portale ===")
    snippets = []
    for name, city, url in SCENE_PORTALS:
        soup = fetch_soup(url)
        if not soup:
            continue
        text = clean_main_text(soup)
        if city == "Rheinland":
            lines = text.splitlines()
            blocks = []
            for i, line in enumerate(lines):
                low = line.lower()
                if any(c in low for c in ALLOWED_CITIES) and not any(ec in low for ec in EXCLUDED_CITIES):
                    block = " | ".join(lines[max(0, i - 2):min(len(lines), i + 3)])
                    if block not in blocks:
                        blocks.append(block)
            if blocks:
                snippets.append(f"[QUELLE: {name}]\n" + "\n".join(blocks[:35]))
            log(f"  -> {name}: {len(blocks)} relevante Zeilenblöcke")
        else:
            snippets.append(f"[QUELLE: {name} | STADT: {city}]\n{text[:4500]}")
            log(f"  -> {name}: geladen ({len(text[:4500])} Zeichen)")
    return snippets

# --- SÄULE 2: Off-Spaces ---
def scrape_offspaces():
    log("=== SÄULE 2: Off-Spaces & Szene-Läden ===")
    snippets = []
    for name, city, url in OFFSPACE_SOURCES:
        soup = fetch_soup(url)
        if not soup:
            continue
        text = clean_main_text(soup)
        if len(text) > 100:
            snippets.append(f"[QUELLE: {name} | STADT: {city}]\n{text[:4500]}")
            log(f"  -> {name}: geladen ({len(text[:4500])} Zeichen)")
    return snippets

# --- SÄULE 3: Clubs (Übersicht + Deep-Crawl) ---
def scrape_clubs():
    log("=== SÄULE 3: Clubs (Übersicht + Deep-Crawl) ===")
    snippets = []
    skip_words = ("impressum", "datenschutz", "kontakt", "agb", "facebook", "instagram", "mailto:", "tel:", ".jpg", ".png", ".pdf", "tickets", "shop")

    for club in CLUB_SOURCES:
        soup = fetch_soup(club["url"])
        if not soup:
            continue

        # 1. Übersicht direkt nach Keywords prüfen
        main_text = clean_main_text(soup)
        ok_main, hits_main = matches_keywords(main_text)
        if ok_main:
            snippets.append(f"[QUELLE: {club['name']} | STADT: {club['city']} | KEYWORDS: {', '.join(hits_main[:4])}]\n{main_text[:4000]}")

        # 2. Unterseiten in Reihenfolge einsammeln (max. 15 pro Club)
        base_domain = urlparse(club["url"]).netloc
        links = []
        seen_links = set()
        for a in soup.find_all("a", href=True):
            full_url = urljoin(club["url"], a["href"]).split("#")[0]
            low_url = full_url.lower()
            if full_url in seen_links:
                continue
            if urlparse(full_url).netloc != base_domain:
                continue
            if full_url.rstrip("/") == club["url"].split("#")[0].rstrip("/"):
                continue
            if any(sw in low_url for sw in skip_words):
                continue
            if club["hint"] and club["hint"] not in low_url:
                continue
            seen_links.add(full_url)
            links.append(full_url)

        sub_hits = 0
        for link in links[:15]:
            sub_soup = fetch_soup(link, timeout=8)
            if not sub_soup:
                continue
            sub_text = clean_main_text(sub_soup)
            ok, hits = matches_keywords(sub_text)
            if ok:
                sub_hits += 1
                snippets.append(
                    f"[QUELLE: {club['name']} | STADT: {club['city']} | KEYWORDS: {', '.join(hits[:5])}]\n{sub_text[:1200]}"
                )
            time.sleep(0.3)
        log(f"  -> {club['name']}: Übersicht={'Ja' if ok_main else 'Nein'} | Unterseiten-Treffer={sub_hits}/{min(len(links), 15)}")
    return snippets

# --- FINALE FORMATIERUNG IN KLEINEN PAKETEN (KEIN TIMEOUT) ---
def format_with_gemini(snippets, today, api_key):
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
    res = requests.get(url, timeout=20)
    res.raise_for_status()
    models = [
        m.get("name", "")
        for m in res.json().get("models", [])
        if "generateContent" in m.get("supportedGenerationMethods", [])
        and "flash" in m.get("name", "").lower()
        and "tts" not in m.get("name", "").lower()
    ]
    model = next((m for m in models if "lite" not in m.lower()), models[0])
    api_url = f"https://generativelanguage.googleapis.com/v1beta/{model}:generateContent?key={api_key}"

    chunk_size = 10
    chunks = [snippets[i:i + chunk_size] for i in range(0, len(snippets), chunk_size)]
    log(f"=== FINALE FORMATIERUNG: {len(chunks)} Pakete an {model} ({len(snippets)} Blöcke gesamt) ===")

    all_events = []
    for idx, chunk in enumerate(chunks, 1):
        joined = "\n\n---\n\n".join(chunk)[:30000]
        prompt = f"""
Du bist ein präziser Daten-Formatierer für einen Darkwave / Post-Punk / Wave / EBM / Industrial / Experimental Event-Kalender.
Heute ist der {today}.

Unten findest du vorselektierte Event-Texte aus Szene-Portalen, Off-Spaces und Club-Seiten.
Deine Aufgabe:
1. Extrahiere alle zukünftigen Events (Datum >= {today}) im Radius: Bonn, Köln, Düsseldorf, Koblenz, Leverkusen.
2. Wirf alles aus dem Ruhrgebiet (Oberhausen, Bochum, Dortmund, Essen, Aachen) sowie offensichtlichen Mainstream/Comedy/90er/Metal-Müll raus.
3. Behalte kleine, unbekannte Underground-Bands und Off-Space-Events (z.B. Asimmetric Bar, Kult41, 674FM, Schleuse Zwei) unbedingt drin!
4. Entferne Duplikate.

Antworte AUSSCHLIESSLICH mit validem JSON:
{{
  "events": [
    {{
      "date": "YYYY-MM-DD",
      "time": "HH:MM oder --:--",
      "title": "Name der Band oder Party",
      "venue": "Club / Location",
      "city": "Bonn / Köln / Düsseldorf / Koblenz / Leverkusen",
      "tags": "Kurz-Genre (z.B. Post-Punk, Darkwave, Party, Experimental)",
      "source": "Quellenname"
    }}
  ]
}}

VORSELEKTIERTE TEXTE:
{joined}
"""
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        try:
            log(f"  -> Paket {idx}/{len(chunks)} wird formatiert...")
            r = requests.post(api_url, json=payload, timeout=180)
            r.raise_for_status()
            text = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE)
            match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
            if match:
                chunk_events = json.loads(match.group(0)).get("events", [])
                all_events.extend(chunk_events)
                log(f"     {len(chunk_events)} Events extrahiert")
        except Exception as e:
            log(f"  [Fehler bei Paket {idx}]: {e}")
        time.sleep(3)

    return all_events

def main():
    api_key = os.environ["GEMINI_API_KEY"]
    today = datetime.now().strftime("%Y-%m-%d")

    snippets = []
    snippets.extend(scrape_scene_portals())
    snippets.extend(scrape_offspaces())
    snippets.extend(scrape_clubs())

    if not snippets:
        log("Keine Rohdaten gesammelt – bestehende events.json bleibt unangetastet.")
        return

    events = format_with_gemini(snippets, today, api_key)

    if not events:
        log("0 Events nach Formatierung – bestehende events.json bleibt zum Schutz unverändert.")
        return

    seen = set()
    final_events = []
    for e in events:
        date = str(e.get("date", "")).strip()
        title = str(e.get("title", "")).strip()
        loc = f"{e.get('city', '')} {e.get('venue', '')}".lower()
        if not date or not title or date < today:
            continue
        if any(ec in loc for ec in EXCLUDED_CITIES):
            continue
        key = (date, re.sub(r"\W+", "", title.lower())[:16])
        if key not in seen:
            seen.add(key)
            final_events.append(e)

    final_events.sort(key=lambda x: (x.get("date", ""), x.get("time", "")))

    output = {
        "updated_at": datetime.now().strftime("%d.%m.%Y, %H:%M Uhr"),
        "events": final_events,
    }
    with open("events.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    log(f"Fertig! {len(final_events)} Events sauber in events.json gespeichert.")

if __name__ == "__main__":
    main()
