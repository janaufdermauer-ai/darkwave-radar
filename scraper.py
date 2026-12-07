import json
import os
import time
from datetime import datetime
import requests
from bs4 import BeautifulSoup

SOURCES = [
    # Szene & DIY
    ("rhine.askapunk.de", "https://rhine.askapunk.de/"),
    ("punkstelle.de", "https://www.punkstelle.de/"),
    # Köln (Clubs, Off-Spaces & größere Venues)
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

def get_available_model(api_key):
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
    res = requests.get(url, timeout=20)
    res.raise_for_status()
    models = res.json().get("models", [])
    # Zuerst nach einem schnellen Flash-Lite-Modell suchen
    for m in models:
        name = m.get("name", "")
        methods = m.get("supportedGenerationMethods", [])
        if "generateContent" in methods and "flash-lite" in name.lower():
            return name
    # Fallback auf normales Flash
    for m in models:
        name = m.get("name", "")
        methods = m.get("supportedGenerationMethods", [])
        if "generateContent" in methods and "flash" in name.lower() and "tts" not in name.lower():
            return name
    raise RuntimeError("Kein passendes Gemini-Modell gefunden.")

def fetch_text(url):
    try:
        r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg"]):
            tag.decompose()
        lines = [line.strip() for line in soup.get_text("\n").splitlines() if line.strip()]
        return "\n".join(lines)[:18000]
    except Exception as e:
        print(f"Fehler bei {url}: {e}")
        return ""

def extract_events(raw_text, today, api_key, model_name):
    url = f"https://generativelanguage.googleapis.com/v1beta/{model_name}:generateContent?key={api_key}"

    prompt = f"""
Du bist ein präziser Konzert-Kurator für die Region Köln / Bonn / NRW.
Heute ist der {today}.

Extrahiere aus dem folgenden Rohtext NUR zukünftige Events (ab {today}), die stilistisch zu folgenden Genres passen:
Darkwave, Coldwave, Post-Punk, Industrial, EBM, Goth, Minimal Synth, Drone, Noise, Experimental, Sound Art, NNDW, Synth-Punk.

Ignoriere reinen Mainstream-Rock, Metal, Hip-Hop, Pop, Techno oder Standard-Indie.
Wenn ein Event im Raum Köln, Bonn, Leverkusen, Düsseldorf, Aachen oder Ruhrgebiet stattfindet und passt, nimm es auf.

Gib das Ergebnis ausschließlich als JSON-Objekt mit diesem Schema zurück:
{{
  "events": [
    {{
      "date": "YYYY-MM-DD",
      "time": "HH:MM oder --:--",
      "title": "Name der Band oder Party",
      "venue": "Club / Location",
      "city": "Köln / Bonn / ...",
      "tags": "Kurz-Genre, z.B. Darkwave, Post-Punk",
      "source": "Name der Quelle"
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

    for attempt in range(2):
        try:
            res = requests.post(url, json=payload, timeout=45)
            if res.status_code in (429, 503):
                time.sleep(10)
                continue
            res.raise_for_status()
            text = res.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text).get("events", [])
        except requests.exceptions.Timeout:
            if attempt == 0:
                time.sleep(5)
                continue
            raise
    return []

def main():
    api_key = os.environ["GEMINI_API_KEY"]
    model_name = get_available_model(api_key)
    print(f"Verwende Modell: {model_name}")

    today = datetime.now().strftime("%Y-%m-%d")
    all_events = []

    for name, url in SOURCES:
        print(f"Lade {name}...")
        content = fetch_text(url)
        if not content:
            continue
        try:
            found = extract_events(f"=== QUELLE: {name} ===\n{content}", today, api_key, model_name)
            print(f"  -> {len(found)} passende Events gefunden")
            all_events.extend(found)
            time.sleep(2)
        except Exception as e:
            print(f"KI-Fehler bei {name}: {e}")

    seen = set()
    unique_events = []
    for e in all_events:
        key = (e.get("date", ""), e.get("title", "").lower()[:20])
        if key not in seen and e.get("date", "") >= today:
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
