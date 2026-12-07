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
    "Konzerte und DJ-Partys in Köln für Darkwave, Post-Punk, Coldwave, 80s Wave, Goth, EBM, Industrial, Minimal Synth, NNDW, Experimental (z.B. MTC, Sonic Ballroom, Tsunami Club, Blue Shell, Gebäude 9, Gloria, 674FM, Privat, AZ Köln)",
    "Konzerte und DJ-Partys in Bonn für Darkwave, Post-Punk, Wave, Goth, Experimental, Indie-Wave (insbesondere Namenlos Bonn wie 'A Night Like This', Kult41, Brotfabrik Bonn)",
    "Konzerte, Festivals und Partys in NRW (Leverkusen Shadow, Oberhausen Kulttempel, Aachen Musikbunker, Düsseldorf, Ruhrgebiet) für Darkwave, Post-Punk, Coldwave, EBM, Industrial, Goth",
]

def get_available_model(api_key):
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
    res = requests.get(url, timeout=20)
    res.raise_for_status()
    models = res.json().get("models", [])
    for m in models:
        name = m.get("name", "")
        methods = m.get("supportedGenerationMethods", [])
        if "generateContent" in methods and "flash" in name.lower() and "lite" not in name.lower() and "tts" not in name.lower():
            return name
    for m in models:
        if "generateContent" in m.get("supportedGenerationMethods", []) and "flash" in m.get("name", "").lower():
            return m.get("name")
    raise RuntimeError("Kein passendes Gemini-Modell gefunden.")

def parse_json_response(text):
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE)
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not match:
        return []
    return json.loads(match.group(0)).get("events", [])

def call_gemini(payload, api_key, model_name):
    url = f"https://generativelanguage.googleapis.com/v1beta/{model_name}:generateContent?key={api_key}"
    for attempt in range(3):
        try:
            res = requests.post(url, json=payload, timeout=60)
            if res.status_code in (429, 503):
                print(f"  Server beschäftigt ({res.status_code}), warte 15s...")
                time.sleep(15)
                continue
            res.raise_for_status()
            parts = res.json()["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts)
            return parse_json_response(text)
        except requests.exceptions.Timeout:
            print("  Timeout, versuche erneut...")
            time.sleep(10)
    return []

def search_events_via_google(topic, today, api_key, model_name):
    prompt = f"""
Du bist ein extrem präziser Szene-Kurator für Konzerte, DJ-Partys und Clubnächte.
Heute ist der {today}.

Suche über Google nach kommenden, bestätigten Terminen (ab {today} für die nächsten 3 Monate) für folgendes Thema:
{topic}

WICHTIG:
- Nimm sowohl Konzerte als auch passende DJ-Partys / Clubnächte auf (z.B. Wave-Partys, Post-Punk-Nächte).
- Ignoriere reinen Mainstream-Pop, Standard-Rock, Metal, Hip-Hop oder Techno.
- Gib NUR Events mit konkretem Datum aus (keine allgemeinen Hinweise ohne Datum).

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
    return call_gemini(payload, api_key, model_name)

def fetch_text(url):
    try:
        r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg"]):
            tag.decompose()
        lines = [line.strip() for line in soup.get_text("\n").splitlines() if line.strip()]
        return "\n".join(lines)[:20000]
    except Exception as e:
        print(f"Fehler bei {url}: {e}")
        return ""

def extract_from_raw(name, raw_text, today, api_key, model_name):
    prompt = f"""
Du bist ein präziser Event-Kurator für Konzerte, Partys und Clubnächte in Köln / Bonn / NRW.
Heute ist der {today}.

Extrahiere aus dem folgenden Rohtext NUR zukünftige Events (ab {today}) – sowohl Konzerte als auch DJ-Partys und Clubnächte – aus diesen Genres:
Darkwave, Coldwave, Post-Punk, 80s Wave, Industrial, EBM, Goth, Minimal Synth, Drone, Noise, Experimental, Sound Art, NNDW, Synth-Punk.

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
    return call_gemini(payload, api_key, model_name)

def main():
    api_key = os.environ["GEMINI_API_KEY"]
    model_name = get_available_model(api_key)
    print(f"Verwende Modell: {model_name}")

    today = datetime.now().strftime("%Y-%m-%d")
    all_events = []

    # 1. Live Google-Suche über Gemini
    for i, topic in enumerate(SEARCH_TOPICS, 1):
        print(f"Google-Suche {i}/{len(SEARCH_TOPICS)}...")
        try:
            found = search_events_via_google(topic, today, api_key, model_name)
            print(f"  -> {len(found)} Events gefunden")
            all_events.extend(found)
            time.sleep(5)
        except Exception as e:
            print(f"Fehler bei Suche {i}: {e}")

    # 2. Club-Websites & DIY-Kalender direkt auslesen
    for name, url in DIRECT_SOURCES:
        print(f"Lade {name}...")
        content = fetch_text(url)
        if not content:
            continue
        try:
            found = extract_from_raw(name, content, today, api_key, model_name)
            print(f"  -> {len(found)} Events gefunden")
            all_events.extend(found)
            time.sleep(3)
        except Exception as e:
            print(f"Fehler bei {name}: {e}")

    # Duplikate entfernen & sortieren
    seen = set()
    unique_events = []
    for e in all_events:
        date = str(e.get("date", "")).strip()
        title = str(e.get("title", "")).strip()
        if not date or not title or date < today:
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

if __name__ == "__main__":
    main()
