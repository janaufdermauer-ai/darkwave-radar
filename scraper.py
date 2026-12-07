import json
import os
import re
import time
from datetime import datetime
import requests
from bs4 import BeautifulSoup

# Alle Club-Websites & DIY-Kalender für direktes Auslesen
DIRECT_SOURCES = [
    # Szene & DIY
    ("rhine.askapunk.de", "https://rhine.askapunk.de/"),
    ("punkstelle.de", "https://www.punkstelle.de/"),
    # Köln
    ("Sonic Ballroom", "https://www.sonic-ballroom.de/index.php/konzerte"),
    ("MTC Köln", "https://www.mtcclub.de/"),
    ("Blue Shell", "https://www.blue-shell.de/programm"),
    ("Tsunami Club", "https://tsunami-club.de/"),
    ("674FM", "https://674.fm/"),
    ("Gebäude 9", "https://www.gebaeude9.de/"),
    ("Gloria Köln", "https://gloria.koeln/programm"),
    # Bonn
    ("Kult41", "https://www.kult41.de/programm/"),
    ("Namenlos Bonn", "https://www.namenlos-bonn.de/"),
    ("Brotfabrik Bonn", "https://www.brotfabrik-bonn.de/programm/"),
    # NRW-Umfeld
    ("Kulttempel Oberhausen", "https://kulttempel.com/"),
    ("Shadow Leverkusen", "https://www.shadow-lev.de/"),
    ("Musikbunker Aachen", "https://www.musikbunker-aachen.de/"),
]

# Gezielte Google-Suchen, die Gemini live auswertet
SEARCH_TOPICS = [
    "Konzerte und DJ-Partys in Köln für Darkwave, Post-Punk, Coldwave, 80s Wave, Goth, EBM, Industrial, Minimal Synth, NNDW, Synth-Punk, Experimental/Sound Art (z.B. MTC, Sonic Ballroom, Tsunami Club, Blue Shell, Gebäude 9, Gloria, 674FM, Privat, AZ Köln)",
    "Konzerte und DJ-Partys in Bonn für Darkwave, Post-Punk, Wave, Goth, Experimental (insbesondere Namenlos Bonn wie 'A Night Like This', Kult41, Brotfabrik Bonn)",
    "Konzerte, Festivals und Partys in NRW (Leverkusen Shadow, Oberhausen Kulttempel, Aachen Musikbunker, Düsseldorf, Ruhrgebiet) für Darkwave, Post-Punk, Coldwave, EBM, Industrial, Goth",
]

# Harte Ausschlusswörter (werden immer rausgefiltert, egal was die KI sagt)
BLACKLIST = [
    "floorshaker",
    "mothica",
    "windhand",
    "karaoke",
    "pub quiz",
    "quiz",
    "90er",
    "2000er",
    "trash",
    "comedy",
    "poetry slam",
    "kabarett",
    "60s soul",
    "northern soul",
    "indie disco",
    "chart",
    "ü30",
    "ü40",
]

GENRE_RULES = """
ERLAUBTE GENRES (ausschließlich diese!):
Authentischer Darkwave, Coldwave, Post-Punk, 80s Wave, Goth Rock, EBM, Industrial, Minimal Synth, NNDW, Synth-Punk sowie elektronischer/avantgardistischer Drone, Noise, Ambient und Sound Art.

STRIKT AUSGESCHLOSSEN (niemals aufnehmen!):
- Dark-Pop, Alt-Pop, Emo-Pop, Synth-Pop-Mainstream, TikTok-Pop, Pop-Punk, Nu-Metal (z.B. Mothica o.ä.)
- Stoner Rock, Doom Metal, Sludge, Heavy/Black/Death Metal, Psychedelic Rock, Classic Rock (z.B. Windhand o.ä.)
- Hardcore, Skate-Punk, Oi!, Ska, Standard-Indie, Hip-Hop, Techno, House
- Allgemeine Club-Partys: 60s/70s Soul/Garage (z.B. Floorshakers), Indie-Disco, 90er/2000er, Trash-Pop, gemischte Silvester-Partys, Karaoke, Quiz, Comedy

REGELN:
- DJ-Partys / Clubnächte NUR aufnehmen, wenn sie eindeutig zur Wave-, Post-Punk-, Goth-, EBM- oder Industrial-Szene gehören (z.B. "A Night Like This", Darkwave/80s-Wave-Nächte).
- Nutze "Experimental", "Drone" oder "Darkwave" NIEMALS als Ausrede, um Pop-, Metal-, Stoner- oder Rock-Acts durchzuwinken.
- Im Zweifel: Wenn ein Act nicht eindeutig zur Szene gehört, WEGLASSEN.
"""

def log(msg):
    print(msg, flush=True)

def get_models(api_key):
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
    res = requests.get(url, timeout=20)
    res.raise_for_status()
    models = [
        m.get("name", "")
        for m in res.json().get("models", [])
        if "generateContent" in m.get("supportedGenerationMethods", [])
        and "tts" not in m.get("name", "").lower()
    ]

    lite_model = next((m for m in models if "flash-lite" in m.lower()), None)
    flash_model = next((m for m in models if "flash" in m.lower() and "lite" not in m.lower()), None)
    pro_model = next((m for m in models if "pro" in m.lower()), None)

    fast = lite_model or flash_model
    smart = flash_model or lite_model
    gatekeeper = pro_model or flash_model or lite_model

    if not fast:
        raise RuntimeError("Kein passendes Gemini-Modell gefunden.")
    return fast, smart, gatekeeper

def parse_json_response(text):
    try:
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE)
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            return []
        return json.loads(match.group(0)).get("events", [])
    except Exception:
        return []

def call_gemini(payload, api_key, model_name, timeout=35):
    url = f"https://generativelanguage.googleapis.com/v1beta/{model_name}:generateContent?key={api_key}"
    for attempt in range(2):
        try:
            res = requests.post(url, json=payload, timeout=timeout)
            if res.status_code in (429, 503):
                log(f"  Server beschäftigt ({res.status_code}), warte 8s...")
                time.sleep(8)
                continue
            res.raise_for_status()
            parts = res.json()["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts)
            return parse_json_response(text)
        except requests.exceptions.Timeout:
            log("  Timeout, überspringe/versuche kurz erneut...")
            if attempt == 0:
                time.sleep(4)
    return None

def search_events_via_google(topic, today, api_key, model_name):
    prompt = f"""
Du bist ein extrem strenger, präziser Szene-Kurator für Konzerte, DJ-Partys und Clubnächte.
Heute ist der {today}.

Suche über Google nach kommenden, bestätigten Terminen (ab {today} für die nächsten 3 Monate) für folgendes Thema:
{topic}

{GENRE_RULES}

Gib NUR Events mit konkretem Datum aus (keine allgemeinen Hinweise ohne Datum).

Antworte AUSSCHLIESSLICH mit einem validen JSON-Objekt in diesem Format (ohne zusätzlichen Text):
{{
  "events": [
    {{
      "date": "YYYY-MM-DD",
      "time": "HH:MM oder --:--",
      "title": "Name der Band oder Party",
      "venue": "Club / Location",
      "city": "Köln / Bonn / ...",
      "tags": "Kurz-Genre, z.B. Darkwave, Post-Punk, Party",
      "source": "Google-Suche"
    }}
  ]
}}
"""
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "tools": [{"google_search": {}}],
    }
    return call_gemini(payload, api_key, model_name, timeout=45) or []

def fetch_text(url):
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg"]):
            tag.decompose()
        lines = [line.strip() for line in soup.get_text("\n").splitlines() if line.strip()]
        return "\n".join(lines)[:18000]
    except Exception as e:
        log(f"  Ladefehler bei {url}: {e}")
        return ""

def extract_from_raw(name, raw_text, today, api_key, model_name):
    prompt = f"""
Du bist ein extrem strenger Event-Kurator für Konzerte, Partys und Clubnächte in Köln / Bonn / NRW.
Heute ist der {today}.

Extrahiere aus dem folgenden Rohtext NUR zukünftige Events (ab {today}), die streng zu den Regeln passen:

{GENRE_RULES}

Antworte AUSSCHLIESSLICH mit einem validen JSON-Objekt:
{{
  "events": [
    {{
      "date": "YYYY-MM-DD",
      "time": "HH:MM oder --:--",
      "title": "Name der Band oder Party",
      "venue": "Club / Location",
      "city": "Köln / Bonn / ...",
      "tags": "Kurz-Genre",
      "source": "{name}"
    }}
  ]
}}

Rohtext:
{raw_text}
"""
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    return call_gemini(payload, api_key, model_name, timeout=30) or []

def gatekeeper_filter(events, api_key, model_name):
    if not events:
        return []
    log(f"Starte Türsteher-Check für {len(events)} Kandidaten mit {model_name}...")
    prompt = f"""
Du bist der finale, gnadenlose Türsteher für einen Darkwave / Post-Punk / Wave / EBM / Industrial / Experimental Event-Kalender in Köln/Bonn/NRW.

Prüfe JEDES einzelne Event in dieser JSON-Liste.
Behalte NUR Events, die wirklich und eindeutig in diese Szene gehören.
Wirf ALLES raus, was eigentlich Stoner/Doom/Metal, Dark-Pop/Alt-Pop, Indie-Rock, 60s Soul/Garage, 90er/2000er-Party, Mainstream-Clubnacht, Punk-Rock/Hardcore oder themenfremd ist.

{GENRE_RULES}

Gib das bereinigte Ergebnis AUSSCHLIESSLICH als JSON-Objekt mit exakt demselben Schema zurück:
{{"events": [ ... ]}}

Kandidaten-Liste:
{json.dumps(events, ensure_ascii=False)}
"""
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    checked = call_gemini(payload, api_key, model_name, timeout=50)
    if checked is None:
        log("  Türsteher-Check fehlgeschlagen, behalte ungeprüfte Liste als Fallback.")
        return events
    log(f"  -> {len(checked)} von {len(events)} Events haben den Check bestanden.")
    return checked

def is_blacklisted(event):
    haystack = f"{event.get('title', '')} {event.get('tags', '')}".lower()
    return any(word in haystack for word in BLACKLIST)

def main():
    api_key = os.environ["GEMINI_API_KEY"]
    fast_model, smart_model, gatekeeper_model = get_models(api_key)
    log(f"Modelle -> Websites: {fast_model} | Suche: {smart_model} | Türsteher: {gatekeeper_model}")

    today = datetime.now().strftime("%Y-%m-%d")
    all_events = []

    # 1. Live Google-Suche über Gemini
    for i, topic in enumerate(SEARCH_TOPICS, 1):
        log(f"Google-Suche {i}/{len(SEARCH_TOPICS)}...")
        try:
            found = search_events_via_google(topic, today, api_key, smart_model)
            log(f"  -> {len(found)} Events gefunden")
            all_events.extend(found)
            time.sleep(2)
        except Exception as e:
            log(f"  Fehler bei Suche {i}: {e}")

    # 2. Club-Websites & DIY-Kalender schnell mit Flash-Lite auslesen
    for name, url in DIRECT_SOURCES:
        log(f"Lade {name}...")
        content = fetch_text(url)
        if not content:
            continue
        try:
            found = extract_from_raw(name, content, today, api_key, fast_model)
            log(f"  -> {len(found)} Events gefunden")
            all_events.extend(found)
            time.sleep(1)
        except Exception as e:
            log(f"  Fehler bei {name}: {e}")

    # 3. Blacklist & Duplikate entfernen
    seen = set()
    unique_events = []
    for e in all_events:
        date = str(e.get("date", "")).strip()
        title = str(e.get("title", "")).strip()
        if not date or not title or date < today:
            continue
        if is_blacklisted(e):
            continue
        key = (date, re.sub(r"\W+", "", title.lower())[:16])
        if key not in seen:
            seen.add(key)
            unique_events.append(e)

    # 4. Finaler Türsteher-Check mit dem stärksten Modell
    final_events = gatekeeper_filter(unique_events, api_key, gatekeeper_model)
    final_events.sort(key=lambda x: (x.get("date", ""), x.get("time", "")))

    output = {
        "updated_at": datetime.now().strftime("%d.%m.%Y, %H:%M Uhr"),
        "events": final_events,
    }

    with open("events.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    log(f"Fertig! {len(final_events)} Events in events.json gespeichert.")

if __name__ == "__main__":
    main()
