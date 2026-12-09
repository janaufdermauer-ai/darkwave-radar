import json
import re
from datetime import datetime, timedelta
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
}

KEYWORDS = [
    "post-punk", "postpunk", "post punk",
    "art-punk", "art punk", "art-rock", "art rock",
    "avantgarde", "avant-garde", "dark folk", "neofolk", "experimental",
    "darkwave", "dark wave", "coldwave", "cold wave", "minimal wave",
    "new wave", "ndw", "nndw", "no wave", "wave",
    "minimal synth", "synth-punk", "synthpunk", "synthwave", "synth-pop", "synthpop",
    "shoegaze", "dream pop", "dreampop", "post-rock", "post rock",
    "goth", "gothic", "deathrock", "batcave",
    "ebm", "industrial", "dark electro", "elektro-punk", "dark pop",
    "drone", "noise-rock", "noise rock", "noise-punk", "noise punk",
    "harsh noise", "power electronics", "noise", "krautrock",
    "gothic tumult", "a night like this", "dark night awake", "spleen",
    "just like heaven",
]

BAND_WHITELIST = [
    "and the banshees", "siouxsie",
    "joy division", "the cure", "bauhaus", "sisters of mercy",
    "molchat doma", "lebanon hanover", "she past away", "boy harsher",
    "killing joke", "gang of four", "christian death",
    "clan of xymox", "front 242", "deutsch-amerikanische freundschaft",
    "grauzone", "malaria!", "xmal deutschland",
]

# Absolute K.-o.-Begriffe: fliegen immer raus (auch wenn "post-punk" im Pressetext steht)
STRICT_BLACKLIST = (
    "post-hardcore", "post hardcore", "melodic hardcore",
    "metalcore", "deathcore", "screamo",
    "take me out", "modern love", "king kong kicks", "dada dance",
)

# Fremdgenres/Partyreihen: fliegen raus, wenn kein echtes Kern-Genre dabei ist
HARD_EXCLUDE_TERMS = (
    "emocore",
    "pop-punk", "pop punk", "skate-punk", "skate punk",
    "ska-punk", "ska punk", "folk-punk", "folk punk",
    "deutschpunk", "oi!", "streetpunk", "hardcore punk",
    "power-pop", "power pop",
    "metal", "death metal", "black metal", "thrash metal",
    "heavy metal", "power metal", "nu metal", "modern metal",
    "doom metal", "sludge", "stoner rock",
    "indie party", "indie-party", "indie disco", "indie-disco",
    "britpop", "90s party", "90er party",
    "hip-hop", "hip hop", "freestyle", "rap",
    "reggae", "rocksteady", "dancehall",
    "rockabilly", "psychobilly", "bluesrock",
    "schlager", "karneval", "singer-songwriter",
)

CORE_SCENE_TERMS = {
    "post-punk", "postpunk", "post punk",
    "darkwave", "dark wave", "coldwave", "cold wave", "minimal wave",
    "new wave", "ndw", "nndw", "no wave",
    "goth", "gothic", "gothic rock", "deathrock", "batcave",
    "ebm", "minimal synth", "synth-punk", "synthpunk", "synthwave",
    "industrial", "dark electro", "shoegaze",
    "noise-rock", "noise rock", "noise-punk", "noise punk",
    "harsh noise", "power electronics",
    "gothic tumult", "a night like this", "dark night awake", "spleen",
    "just like heaven",
}

# Begriffe, die alleine NICHT für einen Treffer reichen (z. B. "Power of Noise" oder "New Wave" nicht, aber "wave" / "noise" solo)
WEAK_ONLY_TERMS = {"wave", "noise"}

_HARD_EXCLUDE_RE = re.compile(
    r"(?<!\w)(" + "|".join(re.escape(t) for t in HARD_EXCLUDE_TERMS) + r")(?!\w)",
    re.I,
)

MONTHS = {
    "januar": 1, "jan": 1, "februar": 2, "feb": 2, "märz": 3, "maerz": 3, "mär": 3,
    "april": 4, "apr": 4, "mai": 5, "juni": 6, "jun": 6, "juli": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "oktober": 10, "okt": 10,
    "november": 11, "nov": 11, "dezember": 12, "dez": 12,
}

NOW = datetime.now()
TODAY = NOW.strftime("%Y-%m-%d")
MAX_FUTURE_DATE = (NOW + timedelta(days=365)).strftime("%Y-%m-%d")


def is_valid_event_date(date_str):
    if not date_str or "????" in date_str:
        return False
    return TODAY <= date_str <= MAX_FUTURE_DATE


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
    m = re.search(r"\b(202[5-9])-(\d{2})-(\d{2})\b", text)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.search(r"\b(\d{1,2})\.?\s+([a-zäöü]{3,9})\.?(?:\s+(202[5-9]))?\b", text.lower())
    if m and m.group(2) in MONTHS:
        d, mo = int(m.group(1)), MONTHS[m.group(2)]
        y = int(m.group(3)) if m.group(3) else NOW.year + (1 if mo < NOW.month else 0)
        if 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(202[5-9]|2[5-9])\b", text)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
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

    # Absolute K.-o.-Begriffe (z. B. Post-Hardcore, Metalcore, Indie-Partyreihen)
    if any(b in low for b in STRICT_BLACKLIST):
        return False, []

    kw_hits = list(dict.fromkeys(kw for kw in KEYWORDS if re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", low)))
    band_hits = [f"Ref: {b}" for b in BAND_WHITELIST if b in low]

    if not kw_hits and not band_hits:
        return False, []

    # Nacktes "noise" oder "wave" alleine reicht nie für ein Match
    only_weak = (not band_hits) and all(kw.lower() in WEAK_ONLY_TERMS for kw in kw_hits)
    if only_weak:
        return False, []

    has_core_scene = bool(band_hits) or any(kw.lower() in CORE_SCENE_TERMS for kw in kw_hits)

    # Fremdgenres (inkl. Metal) fliegen raus, solange kein echtes Kern-Genre / keine Whitelist-Band dabei ist
    if _HARD_EXCLUDE_RE.search(low) and not has_core_scene:
        return False, []

    return True, kw_hits + band_hits


def save_events_json(events, filename="events.json"):
    unique = []
    seen = set()
    for ev in events:
        ev_date = ev.get("date", "")
        if not is_valid_event_date(ev_date):
            continue
        key = (ev_date, ev.get("title", "").lower())
        if key not in seen:
            seen.add(key)
            unique.append(ev)

    unique.sort(key=lambda x: (x.get("date", ""), x.get("time", "")))
    output = {
        "updated_at": NOW.strftime("%d.%m.%Y, %H:%M Uhr"),
        "events": unique,
    }
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    return unique
