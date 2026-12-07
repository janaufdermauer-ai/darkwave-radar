import json
import os
import re
import time
from datetime import datetime
import requests
from bs4 import BeautifulSoup

# Nur echte, reine HTML-DIY-Kalender (keine kaputten JavaScript-Clubseiten mehr)
DIRECT_SOURCES = [
    ("rhine.askapunk.de", "https://rhine.askapunk.de/"),
    ("punkstelle.de", "https://www.punkstelle.de/"),
]

# 7 gezielte Profi-Suchen (getrennt nach Städten, Partys, Off-Spaces & Plattformen)
SEARCH_QUERIES = [
    "Suche gezielt nach kommenden Terminen für 'A Night Like This' im Namenlos Bonn, 'Dark Night Awake' sowie weiteren Darkwave-, 80s-Wave-, Post-Punk- und Goth-Partys in Bonn und Köln.",
    "Suche auf Rausgegangen, Songkick und Clubseiten nach kommenden Konzerten in BONN (Kult41, Brotfabrik, Namenlos, Bla, Harmonie) aus den Genres Darkwave, Post-Punk, Coldwave, Wave, Goth, EBM, Industrial, Minimal Synth, NNDW, Experimental.",
    "Suche auf Rausgegangen, Songkick und Clubseiten nach kommenden Konzerten in KÖLN (MTC, Sonic Ballroom, Tsunami Club, Blue Shell, Gebäude 9, Gloria, Privat) aus den Genres Darkwave, Post-Punk, Coldwave, Goth, EBM, Industrial, Minimal Synth, NNDW.",
    "Suche gezielt nach kommenden Darkwave-, Post-Punk-, Wave-, Goth- und EBM-DJ-Partys / Clubnächten in KÖLN (MTC, Blue Shell, Tsunami, Privat, Luxor, Kunstbar, etc.).",
    "Suche gezielt auf Rausgegangen, Resident Advisor und im Web nach kommenden Konzerten, DJ-Abenden und Experimental-/Wave-/Post-Punk-/Synth-Events in kleineren Kölner Off-Spaces und Bars: Asymmetric Bar, 674FM, Limes, AZ Köln, Jaki, King Georg, Bumann & Sohn.",
    "Suche auf Rausgegangen, Songkick und Clubseiten nach kommenden Konzerten und Wave/Goth-Partys in DÜSSELDORF (Ratinger Hof, Zakk, Salon des Amateurs, Pitchers) und LEVERKUSEN (Shadow) für Darkwave, Post-Punk, Coldwave, EBM, Industrial, Goth.",
    "Suche nach kommenden Konzerten und Wave/Goth/Post-Punk-Partys in KOBLENZ (z.B. Circus Maximus, Florinsmarkt, Dreams) und direkt um Bonn herum.",
]

# Harte Ausschlusswörter
BLACKLIST = [
    "floorshaker", "mothica", "windhand", "karaoke", "pub quiz", "quiz",
    "90er", "2000er", "trash", "comedy", "poetry slam", "kabarett",
    "60s soul", "northern soul", "indie disco", "chart", "ü30", "ü40",
]

# Alles außerhalb deines Radius fliegt hart raus
EXCLUDED_CITIES = [
    "oberhausen", "bochum", "dortmund", "essen", "duisburg",
    "gelsenkirchen", "münster", "bielefeld", "aachen", "wuppertal",
]

GENRE_RULES = """
ERLAUBTE GENRES (Konzerte UND DJ-Partys/Clubnächte):
Authentischer Darkwave, Coldwave, Post-Punk, 80s Wave, Goth Rock, EBM, Industrial, Minimal Synth, NNDW, Synth-Punk sowie elektronischer/avantgardistischer Drone, Noise, Ambient und Sound Art.

STRIKT AUSGESCHLOSSEN (niemals aufnehmen!):
- Dark-Pop, Alt-Pop, Emo-Pop, Pop-Punk, Nu-Metal (z.B. Mothica)
- Stoner Rock, Doom Metal, Sludge, Heavy/Black/Death Metal, Classic Rock (z.B. Windhand)
- Hardcore, Skate-Punk, Oi!, Ska, Standard-Indie, Hip-Hop, Techno, House
- Allgemeine Partys: 60s/70s Soul/Garage (z.B. Floorshakers), Indie-Disco, 90er/2000er, Trash-Pop, Comedy, Karaoke.

RADIUS:
NUR Bonn, Köln, Düsseldorf, Koblenz (und direktes Umland wie Leverkusen/Siegburg). Kein Ruhrgebiet!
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
    # Bevorzuge das schlauste Modell (Pro) für die Google-Suche, Flash als schnellen Fallback
    pro_model = next((m for m in models if "2.5-pro" in m.lower() or "pro" in m.lower()), None)
    flash_model = next((m for m in models if "flash" in m.lower() and "lite" not in m.lower()), None)
    lite_model = next((m for m in models if "flash-lite" in m.lower()), None)

    search_model = pro_model or flash_model or lite_model
    fallback_model = flash_model or lite_model or pro_model

    if not search_model:
        raise RuntimeError("Kein passendes Gemini-Modell gefunden.")
    return search_model, fallback_model

def parse_json_response(text):
    try:
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE)
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            return []
        return json.loads(match.group(0)).get("events", [])
    except Exception:
        return []

def call_gemini(payload, api_key, primary_model, fallback_model, timeout=55):
    # Versucht erst das schlaue Modell; bei Limit/503/Timeout sofort Fallback auf Flash
    for model in [primary_model, fallback_model]:
        url = f"https://generativelanguage.googleapis.com/v1beta/{model}:generateContent?key={api_key}"
        try:
            res = requests.post(url, json=payload, timeout=timeout)
            if res.status_code in (429, 503):
                log(f"  {model} beschäftigt ({res.status_code}), wechsle/warte...")
                time.sleep(5)
                continue
            res.raise_for_status()
            parts = res.json()["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts)
            return parse_json_response(text)
        except Exception as e:
            log(f"  Fehler mit {model}: {e}")
            time.sleep(3)
    return []

def search_events_via_google(query, today, api_key, primary_model, fallback_model):
    prompt = f"""
Du bist ein extrem kenntnisreicher Szene-Kurator für Konzerte, DJ-Partys und Clubnächte.
Heute ist der {today}.

AUFGABE:
{query}

Zeitraum: ab {today} für die nächsten 3 Monate.
Nutze die Google-Suche intensiv, um echte, bestätigte Termine mit konkretem Datum zu finden.

{GENRE_RULES}

Antworte AUSSCHLIESSLICH mit einem validen JSON-Objekt (ohne Markdown-Erklärung drumherum):
{{
  "events": [
    {{
      "date": "YYYY-MM-DD",
      "time": "HH:MM oder --:--",
      "title": "Name der Band oder Party",
      "venue": "Club / Location",
      "city": "Bonn / Köln / Düsseldorf / Koblenz / Leverkusen",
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
    return call_gemini(payload, api_key, primary_model, fallback_model, timeout=55)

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

def extract_from_raw(name, raw_text, today, api_key, model_name, fallback_model):
    prompt = f"""
Du bist ein präziser Szene-Kurator für Bonn, Köln, Düsseldorf und Koblenz.
Heute ist der {today}.

Extrahiere aus dem folgenden DIY-Kalender NUR zukünftige Events (ab {today}) aus unserem Radius und unseren Genres.
Unbekannte lokale Underground-Bands aus diesen DIY-Kalendern (Post-Punk, Wave, Noise, Experimental) unbedingt aufnehmen!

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
    return call_gemini(payload, api_key, model_name, fallback_model, timeout=35)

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
    search_model, fallback_model = get_models(api_key)
    log(f"Starte Profi-Suche -> Primär: {search_model} | Fallback: {fallback_model}")

    today = datetime.now().strftime("%Y-%m-%d")
    all_events = []

    # 1. Die 7 gezielten Google-Suchen (mit Pro + automatischem Flash-Fallback)
    for i, query in enumerate(SEARCH_QUERIES, 1):
        log(f"Suche {i}/{len(SEARCH_QUERIES)}...")
        found = search_events_via_google(query, today, api_key, search_model, fallback_model)
        log(f"  -> {len(found)} Events gefunden")
        all_events.extend(found)
        time.sleep(3)

    # 2. Die 2 echten DIY-Kalender direkt auslesen
    for name, url in DIRECT_SOURCES:
        log(f"Lade DIY-Kalender {name}...")
        content = fetch_text(url)
        if not content:
            continue
        found = extract_from_raw(name, content, today, api_key, fallback_model, search_model)
        log(f"  -> {len(found)} Events gefunden")
        all_events.extend(found)
        time.sleep(2)

    # 3. Blacklist, Radius & Duplikate filtern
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

    unique_events.sort(key=lambda x: (x.get("date", ""), x.get("time", "")))

    output = {
        "updated_at": datetime.now().strftime("%d.%m.%Y, %H:%M Uhr"),
        "events": unique_events,
    }

    with open("events.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    log(f"Fertig! {len(unique_events)} Events in events.json gespeichert.")

if __name__ == "__main__":
    main()
