import json
import os
import re
import time
from datetime import datetime
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# Dein Radius (für Szene-Portale & DIY-Kalender)
ALLOWED_CITIES = [
    "bonn", "köln", "koeln", "cologne", "düsseldorf", "duesseldorf",
    "koblenz", "leverkusen", "siegburg", "beuel"
]

EXCLUDED_CITIES = [
    "oberhausen", "bochum", "dortmund", "essen", "duisburg",
    "gelsenkirchen", "münster", "bielefeld", "aachen", "wuppertal"
]

# Schlagworte für den harten Volltext-Filter auf Club-Unterseiten
KEYWORDS = [
    "darkwave", "dark wave", "coldwave", "cold wave", "post-punk", "postpunk",
    "post punk", "shoegaze", "80s wave", "80er wave", "new wave", "minimal synth",
    "synth-punk", "synthpunk", "synthwave", "ebm", "industrial", "goth", "gothic",
    "batcave", "nndw", "no wave", "drone", "noise", "ambient", "sound art",
    "experimental", "elektro-punk", "dark electro", "a night like this",
    "dark night awake", "just like heaven", "gothic tumult", "spleen", "noir"
]

# Harte Ausschlusswörter (fliegt sofort raus)
BLACKLIST = [
    "floorshaker", "mothica", "windhand", "karaoke", "pub quiz", "quiz",
    "90er", "2000er", "trash", "comedy", "poetry slam", "kabarett",
    "60s soul", "northern soul", "indie disco", "chart", "ü30", "ü40",
    "stoner rock", "doom metal", "heavy metal", "death metal", "black metal",
    "hip-hop", "schlager", "karneval", "flohmarkt"
]

# SÄULE 2: Clubs für Deep-Crawl (Übersicht -> einzelne Event-Links -> Volltext-Keyword-Check)
DEEP_CRAWL_CLUBS = [
    {"name": "Kult41", "city": "Bonn", "url": "https://www.kult41.de/programm/", "link_hint": "/event"},
    {"name": "Brotfabrik Bonn", "city": "Bonn", "url": "https://www.brotfabrik-bonn.de/programm/", "link_hint": "/programm/"},
    {"name": "Namenlos Bonn", "city": "Bonn", "url": "https://www.namenlos-bonn.de/", "link_hint": ""},
    {"name": "Sonic Ballroom", "city": "Köln", "url": "https://www.sonic-ballroom.de/index.php/konzerte", "link_hint": "konzerte"},
    {"name": "Blue Shell", "city": "Köln", "url": "https://www.blue-shell.de/programm", "link_hint": "/programm/"},
    {"name": "Tsunami Club", "city": "Köln", "url": "https://tsunami-club.de/", "link_hint": "/event"},
    {"name": "MTC Köln", "city": "Köln", "url": "https://www.mtcclub.de/", "link_hint": ""},
    {"name": "Ratinger Hof", "city": "Düsseldorf", "url": "https://ratingerhof.de/", "link_hint": "/event"},
]

# SÄULE 3a: Off-Spaces über Rausgegangen (nutzt saubere JSON-LD Strukturdaten)
RAUSGEGANGEN_LOCATIONS = [
    ("Asimmetric Bar", "Köln", "https://rausgegangen.de/locations/asimmetric-bar/"),
    ("674FM", "Köln", "https://rausgegangen.de/locations/674fm/"),
    ("Jaki", "Köln", "https://rausgegangen.de/locations/jaki/"),
    ("Limes", "Köln", "https://rausgegangen.de/locations/limes/"),
    ("GOLD+BETON", "Köln", "https://rausgegangen.de/locations/gold-beton/"),
]

# SÄULE 3b: Reine HTML-DIY-Kalender
DIY_CALENDARS = [
    ("rhine.askapunk.de", "https://rhine.askapunk.de/"),
    ("punkstelle.de", "https://www.punkstelle.de/"),
]

def log(msg):
    print(msg, flush=True)

def fetch_soup(url, timeout=15):
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        return BeautifulSoup(r.text, "html.parser")
    except Exception as e:
        log(f"  [Fehler] {url}: {e}")
        return None

def clean_main_text(soup):
    # Entfernt Navigation, Footer & Scripts, damit keine generischen Club-Keywords matchen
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

# --- SÄULE 1: dark-party.de ---
def scrape_dark_party():
    log("=== SÄULE 1: dark-party.de ===")
    snippets = []
    soup = fetch_soup("https://dark-party.de/")
    if not soup:
        return snippets
    text = clean_main_text(soup)
    # Zeilenweise nach unseren Städten filtern (inkl. Kontextzeilen drumherum)
    lines = text.splitlines()
    matched_blocks = []
    for i, line in enumerate(lines):
        low = line.lower()
        if any(c in low for c in ALLOWED_CITIES) and not any(ec in low for ec in EXCLUDED_CITIES):
            block = " | ".join(lines[max(0, i - 2):min(len(lines), i + 4)])
            if block not in matched_blocks:
                matched_blocks.append(block)
    log(f"  -> {len(matched_blocks)} relevante Treffer-Blöcke auf dark-party.de")
    for b in matched_blocks[:35]:
        snippets.append(f"[QUELLE: dark-party.de | SZENE-PORTAL]\n{b}")
    return snippets

# --- SÄULE 2: Club-Deep-Crawl + Keyword-Filter ---
def scrape_clubs_deep():
    log("=== SÄULE 2: Club-Deep-Crawl + Keyword-Filter ===")
    snippets = []
    for club in DEEP_CRAWL_CLUBS:
        log(f"Prüfe {club['name']} ({club['city']})...")
        soup = fetch_soup(club["url"])
        if not soup:
            continue

        base_domain = urlparse(club["url"]).netloc
        links = set()
        for a in soup.find_all("a", href=True):
            full_url = urljoin(club["url"], a["href"]).split("#")[0]
            if urlparse(full_url).netloc != base_domain:
                continue
            if full_url.rstrip("/") == club["url"].rstrip("/"):
                continue
            if club["link_hint"] and club["link_hint"] not in full_url.lower():
                continue
            links.add(full_url)

        # Fallback: Wenn keine Unterseiten gefunden wurden, Hauptseite direkt nach Keywords prüfen
        if not links:
            text = clean_main_text(soup)
            ok, hits = matches_keywords(text)
            if ok:
                log(f"  -> Hauptseite matcht ({', '.join(hits[:4])})")
                snippets.append(f"[QUELLE: {club['name']} | STADT: {club['city']}]\n{text[:4000]}")
            else:
                log("  -> Keine Unterseiten & keine Keyword-Treffer")
            continue

        # Maximal 25 Event-Unterseiten pro Club prüfen, damit es flott bleibt
        club_hits = 0
        for link in list(links)[:25]:
            sub_soup = fetch_soup(link, timeout=10)
            if not sub_soup:
                continue
            sub_text = clean_main_text(sub_soup)
            ok, hits = matches_keywords(sub_text)
            if ok:
                club_hits += 1
                snippets.append(
                    f"[QUELLE: {club['name']} | STADT: {club['city']} | KEYWORDS: {', '.join(hits[:5])}]\n{sub_text[:1500]}"
                )
            time.sleep(0.3)
        log(f"  -> {club_hits} Event-Unterseiten mit passenden Keywords gefunden (von {min(len(links), 25)} geprüft)")
    return snippets

# --- SÄULE 3a: Off-Spaces über Rausgegangen (JSON-LD) ---
def scrape_rausgegangen():
    log("=== SÄULE 3a: Off-Spaces über Rausgegangen (JSON-LD) ===")
    snippets = []
    for name, city, url in RAUSGEGANGEN_LOCATIONS:
        soup = fetch_soup(url)
        if not soup:
            continue
        found_ld = 0
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if item.get("@type") == "Event" or "Event" in str(item.get("@type", "")):
                        title = item.get("name", "")
                        start = item.get("startDate", "")
                        desc = item.get("description", "")[:400]
                        combined = f"{title} {desc}".lower()
                        if any(bad in combined for bad in BLACKLIST):
                            continue
                        snippets.append(
                            f"[QUELLE: Rausgegangen / {name} | STADT: {city}]\nDatum: {start} | Titel: {title}\nInfo: {desc}"
                        )
                        found_ld += 1
            except Exception:
                continue
        log(f"  -> {name}: {found_ld} strukturierte Events gefunden")
    return snippets

# --- SÄULE 3b: DIY-Kalender ---
def scrape_diy():
    log("=== SÄULE 3b: DIY-Kalender ===")
    snippets = []
    for name, url in DIY_CALENDARS:
        soup = fetch_soup(url)
        if not soup:
            continue
        text = clean_main_text(soup)
        snippets.append(f"[QUELLE: {name} | DIY-KALENDER]\n{text[:6000]}")
        log(f"  -> {name} geladen ({len(text[:6000])} Zeichen)")
    return snippets

# --- EINZIGER KI-AUFRUF AM ENDE: Nur sauber formatieren ---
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
    log(f"=== FINALE FORMATIERUNG: 1 Aufruf an {model} ({len(snippets)} Rohtext-Blöcke) ===")

    joined = "\n\n---\n\n".join(snippets)[:85000]
    prompt = f"""
Du bist ein präziser Daten-Formatierer für einen Darkwave / Post-Punk / Wave / EBM / Industrial / Experimental Event-Kalender.
Heute ist der {today}.

Unten findest du bereits vorselektierte Event-Texte aus Szene-Portalen, Club-Unterseiten, Off-Spaces und DIY-Kalendern.
Deine Aufgabe:
1. Extrahiere alle zukünftigen Events (Datum >= {today}) im Radius: Bonn, Köln, Düsseldorf, Koblenz, Leverkusen.
2. Wirf alles aus dem Ruhrgebiet (Oberhausen, Bochum, Dortmund, Essen, Aachen) sowie offensichtlichen Mainstream/Comedy/90er-Müll raus.
3. Behalte kleine, unbekannte Underground-Bands und Off-Space-Events (z.B. Asimmetric Bar, Kult41, 674FM) unbedingt drin!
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
    api_url = f"https://generativelanguage.googleapis.com/v1beta/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    r = requests.post(api_url, json=payload, timeout=90)
    r.raise_for_status()
    text = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE)
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    return json.loads(match.group(0)).get("events", []) if match else []

def main():
    api_key = os.environ["GEMINI_API_KEY"]
    today = datetime.now().strftime("%Y-%m-%d")

    snippets = []
    snippets.extend(scrape_dark_party())
    snippets.extend(scrape_clubs_deep())
    snippets.extend(scrape_rausgegangen())
    snippets.extend(scrape_diy())

    if not snippets:
        log("Keine Rohdaten gesammelt – bestehende events.json bleibt unangetastet.")
        return

    events = format_with_gemini(snippets, today, api_key)

    # Sicherheitsnetz: Bei 0 Events alte Datei NICHT überschreiben
    if not events:
        log("0 Events nach Formatierung – bestehende events.json bleibt zum Schutz unverändert.")
        return

    # Finale Bereinigung & Sortierung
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
