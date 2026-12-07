import json
import os
import re
import time
from datetime import datetime
import requests
from bs4 import BeautifulSoup

# Club-Websites & DIY-Kalender im Radius Bonn / Köln / Düsseldorf / Koblenz
DIRECT_SOURCES = [
    # Szene & DIY (Rheinland)
    ("rhine.askapunk.de", "https://rhine.askapunk.de/"),
    ("punkstelle.de", "https://www.punkstelle.de/"),
    # Bonn
    ("Kult41", "https://www.kult41.de/programm/"),
    ("Namenlos Bonn", "https://www.namenlos-bonn.de/"),
    ("Brotfabrik Bonn", "https://www.brotfabrik-bonn.de/programm/"),
    # Köln
    ("Sonic Ballroom", "https://www.sonic-ballroom.de/index.php/konzerte"),
    ("MTC Köln", "https://www.mtcclub.de/"),
    ("Blue Shell", "https://www.blue-shell.de/programm"),
    ("Tsunami Club", "https://tsunami-club.de/"),
    ("674FM", "https://674.fm/"),
    ("Gebäude 9", "https://www.gebaeude9.de/"),
    ("Gloria Köln", "https://gloria.koeln/programm"),
    # Düsseldorf & Koblenz
    ("Ratinger Hof Düsseldorf", "https://ratingerhof.de/"),
    ("Zakk Düsseldorf", "https://www.zakk.de/programm"),
    ("Circus Maximus Koblenz", "https://www.circus-maximus.org/programm/"),
]

# Gezielte Google-Suchen: getrennt nach Städten + eigene Party-Suche
SEARCH_TOPICS = [
    "Konzerte in Bonn für Darkwave, Post-Punk, Coldwave, 80s Wave, Goth, EBM, Industrial, Minimal Synth, NNDW, Experimental (z.B. Kult41, Brotfabrik, Namenlos, Bla, Harmonie, Limes)",
    "Konzerte in Köln für Darkwave, Post-Punk, Coldwave, 80s Wave, Goth, EBM, Industrial, Minimal Synth, NNDW, Synth-Punk, Experimental/Sound Art (z.B. MTC, Sonic Ballroom, Tsunami Club, Blue Shell, Gebäude 9, Gloria, 674FM, Privat, AZ Köln)",
    "DJ-Partys und Clubnächte in Bonn und Köln für Darkwave, Post-Punk, 80s Wave, Goth, EBM, Industrial (insbesondere 'A Night Like This' im Namenlos Bonn, 'Dark Night Awake', Wave- und Goth-Partys im MTC, Blue Shell, Tsunami, Privat, Kult41)",
    "Konzerte und DJ-Partys in Düsseldorf und Koblenz (sowie Leverkusen Shadow) für Darkwave, Post-Punk, Coldwave, 80s Wave, Goth, EBM, Industrial, Minimal Synth, NNDW (z.B. Ratinger Hof, Zakk, Salon des Amateurs, Circus Maximus Koblenz)",
]

# Harte Ausschlusswörter (werden immer rausgefiltert)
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

# Städte außerhalb deines Radius direkt aussortieren
EXCLUDED_CITIES = [
    "oberhausen",
    "bochum",
    "dortmund",
    "essen",
    "duisburg",
    "gelsenkirchen",
    "münster",
    "bielefeld",
    "aachen",
    "wuppertal",
]

GENRE_RULES = """
ERLAUBTE GENRES (Konzerte UND DJ-Partys/Clubnächte):
Darkwave, Coldwave, Post-Punk, 80s Wave, Goth Rock, EBM, Industrial, Minimal Synth, NNDW, Synth-Punk sowie elektronischer/avantgardistischer Drone, Noise, Ambient und Sound Art.

STRIKT AUSGESCHLOSSEN:
- Dark-Pop, Alt-Pop, Emo-Pop, TikTok-Pop, Pop-Punk, Nu-Metal (z.B. Mothica)
- Stoner Rock, Doom Metal, Sludge, Heavy/Black/Death Metal, Psychedelic Rock, Classic Rock (z.B. Windhand)
- Hardcore, Skate-Punk, Oi!, Ska, Standard-Indie, Hip-Hop, Techno, House
- Allgemeine Club-Partys: 60s/70s Soul/Garage (z.B. Floorshakers), Indie-Disco, 90er/2000er, Trash-Pop, gemischte Silvester-Partys, Karaoke, Quiz, Comedy

WICHTIG:
- Szene-Partys wie "A Night Like This" oder "Dark Night Awake" UNBEDINGT aufnehmen.
- Fokus NUR auf: Bonn, Köln, Düsseldorf, Koblenz (und direktes Umland wie Leverkusen/Siegburg). Kein Ruhrgebiet (kein Oberhausen, Bochum, Dortmund, Essen).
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
            log("  Timeout, versuche kurz erneut...")
            if attempt == 0:
                time.sleep(4)
    return None

def search_events_via_google(topic, today, api_key, model_name):
    prompt = f"""
Du bist ein präziser Szene-Kurator für Konzerte, DJ-Partys und Clubnächte im Raum Bonn, Köln, Düsseldorf, Koblenz.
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
      "city": "Bonn / Köln / Düsseldorf / Koblenz",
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
Du bist ein präziser Event-Kurator für Konzerte, Partys und Clubnächte im Raum Bonn, Köln, Düsseldorf, Koblenz.
Heute ist der {today}.

Extrahiere aus dem folgenden Rohtext NUR zukünftige Events (ab {today}), die zu den Regeln passen:

{GENRE_RULES}

Antworte AUSSCHLIESSLICH mit einem validen JSON-Objekt:
{{
  "events": [
    {{
      "date": "YYYY-MM-DD",
      "time": "HH:MM oder --:--",
      "title": "Name der Band oder Party",
      "venue": "Club / Location",
      "city": "Bonn / Köln / Düsseldorf / Koblenz",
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
Du bist der finale Filter für einen Darkwave / Post-Punk / Wave / EBM / Industrial / Experimental Event-Kalender für Bonn, Köln, Düsseldorf und Koblenz.

Prüfe jedes Event in dieser JSON-Liste nach folgenden Regeln:
- WIRF NUR Events raus, bei denen du SICHER WEISST, dass sie zu einem ausgeschlossenen Genre gehören (z.B. bekannte Stoner/Doom/Metal-Bands wie Windhand, Pop-Acts wie Mothica, 60s-Soul/Indie-Partys wie Floorshakers, 90er/2000er-Partys, Comedy, Karaoke, Mainstream-Rock).
- BEHALTE unbekannte, kleine oder lokale Underground-/DIY-Bands unbedingt in der Liste! Wenn du eine Band nicht kennst, lass sie DRIN.
- BEHALTE Wave-, Post-Punk-, Goth- und Darkwave-Partys (wie "A Night Like This" oder "Dark Night Awake") unbedingt in der Liste!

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
    if any(word in haystack for word in BLACKLIST):
        return True
    location = f"{event.get('city', '')} {event.get('venue', '')}".lower()
    if any(city in location for city in EXCLUDED_CITIES):
        return True
    return False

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

    # 3. Blacklist, Radius & Duplikate entfernen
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

    # 4. Finaler Türsteher-Check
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
