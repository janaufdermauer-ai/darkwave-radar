import json
import os
import re
import time
from datetime import datetime, timedelta
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
}

KEYWORDS = [
    "post-punk", "postpunk", "post punk",
    "art-punk", "art punk", "art-rock", "art rock",
    "avantgarde", "avant-garde", "dark folk", "neofolk", "dark cabaret", "experimental",
    "darkwave", "dark wave", "coldwave", "cold wave", "minimal wave",
    "new wave", "ndw", "nndw", "no wave", "wave",
    "minimal synth", "synth-punk", "synthpunk", "synthwave", "synth-pop", "synthpop",
    "shoegaze", "dream pop", "dreampop", "chamber pop", "baroque pop", "post-rock", "post rock",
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
    "warhaus", "balthazar", "tindersticks", "nick cave", "timber timbre",
    "interpol", "editors", "health", "soft kill", "twin tribes",
]

# Bandnamen, die auch normale englische/deutsche Wörter sind:
# Matchen nur, wenn sie ganz vorne im Titel als Headliner stehen (z. B. "HEALTH - Tour")
AMBIGUOUS_BANDS = {
    "health",
    "trust",
    "low",
    "air",
    "spleen",
    "editors",
    "suicide",
}

# Absolute K.-o.-Begriffe: fliegen immer raus (auch wenn "post-punk" im Pressetext steht)
STRICT_BLACKLIST = (
    "post-hardcore", "post hardcore",
    "melodic hardcore",
    "visual kei", "visual-kei", "j-rock", "jrock", "j-pop", "k-pop",
    "hip-hop", "hip hop", "nu metal", "nu-metal",
    "reggae", "rocksteady", "dancehall",
    "metalcore", "deathcore", "screamo",
    "take me out", "modern love", "king kong kicks", "dada dance",
    "psychobilly", "rockabilly", "schlager", "karneval",
    "thrash metal", "power metal", "modern metal",
)

# Fremdgenres/Partyreihen: fliegen raus, wenn kein echtes Kern-Genre oder keine Whitelist-Band dabei ist
HARD_EXCLUDE_TERMS = (
    "emocore",
    "pop-punk", "pop punk", "skate-punk", "skate punk",
    "ska-punk", "ska punk", "folk-punk", "folk punk",
    "deutschpunk", "oi!", "streetpunk", "hardcore punk",
    "power-pop", "power pop",
    "hamburger schule", "indie pop", "indie-pop", "deutschpop", "german pop",
    "metal", "death metal", "black metal", "heavy metal",
    "doom metal", "sludge", "stoner rock",
    "indie party", "indie-party", "indie disco", "indie-disco",
    "britpop", "90s party", "90er party", "freestyle", "rap", "bluesrock", "singer-songwriter",
)

CORE_SCENE_TERMS = {
    "post-punk", "postpunk", "post punk",
    "post-rock", "post rock",
    "darkwave", "dark wave", "coldwave", "cold wave", "minimal wave",
    "new wave", "ndw", "nndw", "no wave",
    "dark folk", "neofolk",
    "goth", "gothic", "gothic rock", "deathrock", "batcave",
    "ebm", "minimal synth", "synth-punk", "synthpunk", "synthwave",
    "dark electro", "shoegaze",
    "noise-rock", "noise rock", "noise-punk", "noise punk",
    "harsh noise", "power electronics",
    "gothic tumult", "a night like this", "dark night awake", "spleen",
    "just like heaven",
}

# Begriffe, die alleine NICHT für einen Treffer reichen – aber ab 2 Begriffen in Kombination (z. B. drone + noise)
# oder zusammen mit starken Keywords / Whitelist-Bands matchen
WEAK_ONLY_TERMS = {
    "wave",
    "noise",
    "industrial",
    "art-rock", "art rock",
    "art-punk", "art punk",
    "chamber pop",
    "baroque pop",
    "experimental",
    "avantgarde", "avant-garde",
    "krautrock",
    "drone",
    "dark pop",
}

_HARD_EXCLUDE_RE = re.compile(
    r"(?<!\w)(" + "|".join(re.escape(t) for t in HARD_EXCLUDE_TERMS) + r")(?!\w)",
    re.I,
)

_NON_BAND_EVENT_RE = re.compile(
    r"\b(?:party|clubnacht|disco|dj|karaoke|comedy|kabarett|lesung|poetry\s*slam|quiz|flohmarkt|festival|showcase)\b",
    re.I,
)

_PARTY_KEYWORDS_RE = re.compile(
    r"\b(?:party|clubnacht|disco|dj|dj[- ]?set|tanz|tanznacht|aftershow|special|vinyl|floor|80s|90s|80er|90er|night|nacht)\b",
    re.I,
)

_CONCERT_KEYWORDS_RE = re.compile(
    r"\b(?:live|tour|support|special\s+guest|einlass|vorgruppe)\b|\s\+\s",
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

ARTIST_CACHE_FILE = "cache/artist_cache.json"
_ARTIST_CACHE = None

_TITLE_NOISE_RE = re.compile(
    r"\s*(?:[-–—|/:]|//|\(|\b(?:live|tour|202\d|köln|cologne|bonn|support|guests?|sold out|ausverkauft|verlegt)\b).*$",
    re.I,
)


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


def match_bands_in_title(title):
    """Prüft BAND_WHITELIST nur im Event-Titel mit Wortgrenzen und Schutz für mehrdeutige Wörter."""
    clean_title = re.sub(r"\s+", " ", str(title or "")).strip()
    if not clean_title:
        return []

    low_title = clean_title.lower()
    hits = []

    for band in BAND_WHITELIST:
        b = band.strip().lower()
        if not b:
            continue

        if not re.search(rf"(?<![\w-]){re.escape(b)}(?![\w-])", low_title):
            continue

        if b in AMBIGUOUS_BANDS:
            # Mehrdeutige Namen (z. B. "health", "trust", "low") nur ganz vorne als Headliner zulassen
            if not re.match(rf"^(?:club\s+volta\s*//\s*)?{re.escape(b)}(?:\s*[-–—|/:(]|$)", low_title):
                continue

        hits.append(f"Ref: {band}")

    return list(dict.fromkeys(hits))


def check_match(text, title=None, use_artist_lookup=True):
    low = text.lower()

    if any(b in low for b in STRICT_BLACKLIST):
        return False, []

    kw_hits = list(dict.fromkeys(
        kw for kw in KEYWORDS if re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", low)
    ))

    effective_title = title if title is not None else (text.splitlines()[0] if text.strip() else "")
    band_hits = match_bands_in_title(effective_title)
    has_hard_exclude = bool(_HARD_EXCLUDE_RE.search(low))

    # 1. Direkter Treffer über Text-Keywords oder Band-Whitelist
    if kw_hits or band_hits:
        strong_hits = [kw for kw in kw_hits if kw.lower() not in WEAK_ONLY_TERMS]
        weak_hits = [kw for kw in kw_hits if kw.lower() in WEAK_ONLY_TERMS]
        # Mindestens 1 starkes Keyword, 1 Whitelist-Band ODER >= 2 schwache Keywords (z. B. drone + noise)
        if band_hits or strong_hits or len(weak_hits) >= 2:
            has_core_scene = (
                bool(band_hits)
                or len(weak_hits) >= 2
                or any(kw.lower() in CORE_SCENE_TERMS for kw in kw_hits)
            )
            if not (has_hard_exclude and not has_core_scene):
                return True, kw_hits + band_hits

    # 2. Automatischer Bandcamp/Wikidata-Fallback (nur echte Kern-Szene-Genres oder Whitelist-Bands)
    if (
        use_artist_lookup
        and effective_title
        and not has_hard_exclude
        and not _NON_BAND_EVENT_RE.search(effective_title)
    ):
        ext_genres = lookup_artist_genres(effective_title)
        if ext_genres:
            ext_blob = f"{effective_title}\n{', '.join(ext_genres)}"
            matched, ext_hits = check_match(ext_blob, title=effective_title, use_artist_lookup=False)
            if matched:
                core_hits = [
                    h for h in ext_hits
                    if h.lower() in CORE_SCENE_TERMS or h.startswith("Ref:")
                ]
                if core_hits:
                    return True, core_hits

    return False, []


def classify_event_type(title, text="", tags=None, source=""):
    """Klassifiziert ein Event strukturell in 'festival', 'party' oder 'concert'."""
    t = str(title or "").strip()
    low_t = t.lower()
    tag_list = tags if isinstance(tags, list) else (tags.split(",") if isinstance(tags, str) else [])
    low_all = f"{t}\n{text}\n{' '.join(tag_list)}".lower()

    if "festival" in low_all or "wave-gotik-treffen" in low_t:
        return "festival"

    # 1. Explizite Party-/DJ-Signale im Titel (z. B. "Tanz den Gummitwist", "Depeche Mode Special")
    if _PARTY_KEYWORDS_RE.search(low_t):
        return "party"

    # 2. Explizite Konzert-Signale im Titel oder Band-Whitelist
    if _CONCERT_KEYWORDS_RE.search(low_t) or match_bands_in_title(t):
        return "concert"

    # 3. Bandcamp/Wikidata-Check: Findet sich ein echter Artist zum Titel?
    if lookup_artist_genres(t):
        return "concert"

    # 4. Kein Artist auf Bandcamp/Wikidata gefunden -> Eventreihe / Party (z. B. "Just Like Heaven")
    return "party"


# ==============================================================================
# AUTOMATISCHE GENRE-ANREICHERUNG (CACHE -> BANDCAMP -> WIKIDATA)
# ==============================================================================

def _load_artist_cache():
    global _ARTIST_CACHE
    if _ARTIST_CACHE is None:
        if os.path.exists(ARTIST_CACHE_FILE):
            try:
                with open(ARTIST_CACHE_FILE, "r", encoding="utf-8") as f:
                    _ARTIST_CACHE = json.load(f)
            except Exception:
                _ARTIST_CACHE = {}
        else:
            _ARTIST_CACHE = {}
    return _ARTIST_CACHE


def save_artist_cache():
    if _ARTIST_CACHE is not None:
        parent = os.path.dirname(ARTIST_CACHE_FILE)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(ARTIST_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(_ARTIST_CACHE, f, ensure_ascii=False, indent=2)


def extract_clean_artist_name(title):
    """Extrahiert aus 'TV Cult - Tour 2027 (Köln)' sauber 'TV Cult'."""
    t = re.sub(r"^club\s+volta\s*//\s*", "", str(title or "").strip(), flags=re.I)
    t = _TITLE_NOISE_RE.sub("", t).strip(" -–—|/:•")
    return t


def extract_candidate_artists(title):
    """Zerlegt Titel wie 'Myrtus Sessio 2 mit N+Baltzer & Karla Jacobe' in einzelne Artist-Kandidaten."""
    raw = extract_clean_artist_name(title)
    if not raw:
        return []

    candidates = [raw]

    parts_mit = re.split(r"\b(?:mit|with|w/|feat\.?|ft\.?)\b", raw, flags=re.I)
    for part in parts_mit:
        p = part.strip(" -–—|/:•")
        if p and p not in candidates:
            candidates.append(p)
        for sub in re.split(r"\s*(?:&|,|\s\+\s)\s*", p):
            s = sub.strip(" -–—|/:•")
            if len(s) >= 2 and s not in candidates:
                candidates.append(s)

    return candidates


def _lookup_bandcamp_genres(artist):
    """Fragt die öffentliche Bandcamp-Bandsuche ab (kein API-Key, deckt lokale DIY-Bands & Indie ab)."""
    genres = []
    try:
        r = requests.get(
            "https://bandcamp.com/search",
            params={"q": artist, "item_type": "b"},
            headers=HEADERS,
            timeout=6,
        )
        if not r.ok:
            return []

        soup = BeautifulSoup(r.text, "html.parser")
        target_low = artist.strip().lower()

        for res in soup.select("li.searchresult"):
            heading_el = res.select_one(".heading a") or res.select_one(".heading")
            if not heading_el:
                continue
            found_name = " ".join(heading_el.get_text(" ", strip=True).split()).lower()
            if found_name != target_low:
                continue

            genre_el = res.select_one(".genre")
            if genre_el:
                g_txt = re.sub(r"^genre:\s*", "", genre_el.get_text(" ", strip=True), flags=re.I).strip().lower()
                if g_txt:
                    genres.append(g_txt)

            tags_el = res.select_one(".tags")
            if tags_el:
                t_txt = re.sub(r"^tags:\s*", "", tags_el.get_text(" ", strip=True), flags=re.I)
                for part in t_txt.split(","):
                    tag = part.strip().lower()
                    if tag:
                        genres.append(tag)

            if genres:
                break

        time.sleep(0.25)
    except Exception:
        pass
    return genres


def _lookup_wikidata_genres(artist):
    """Fallback über Wikidata (kostenlos, ohne Key) für etabliertere Bands ohne aktives Bandcamp-Profil."""
    try:
        r = requests.get(
            "https://www.wikidata.org/w/api.php",
            params={
                "action": "wbsearchentities",
                "search": artist,
                "language": "en",
                "format": "json",
                "limit": 3,
            },
            headers={"User-Agent": "DarkwaveRadar/1.0 (https://github.com/darkwave-radar)"},
            timeout=5,
        )
        if not r.ok:
            return []

        qids = [
            item["id"]
            for item in r.json().get("search", [])
            if item.get("label", "").strip().lower() == artist.lower()
            and any(w in item.get("description", "").lower() for w in ("band", "musician", "singer", "project", "duo", "group"))
        ]
        if not qids:
            return []

        ent_r = requests.get(
            "https://www.wikidata.org/w/api.php",
            params={"action": "wbgetentities", "ids": "|".join(qids[:2]), "props": "claims", "format": "json"},
            headers={"User-Agent": "DarkwaveRadar/1.0 (https://github.com/darkwave-radar)"},
            timeout=5,
        )
        if not ent_r.ok:
            return []

        genre_ids = []
        for qid in qids[:2]:
            claims = ent_r.json().get("entities", {}).get(qid, {}).get("claims", {})
            for claim in claims.get("P136", []):
                gid = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id")
                if gid:
                    genre_ids.append(gid)

        if not genre_ids:
            return []

        lbl_r = requests.get(
            "https://www.wikidata.org/w/api.php",
            params={"action": "wbgetentities", "ids": "|".join(dict.fromkeys(genre_ids)), "props": "labels", "languages": "en", "format": "json"},
            headers={"User-Agent": "DarkwaveRadar/1.0 (https://github.com/darkwave-radar)"},
            timeout=5,
        )
        if not lbl_r.ok:
            return []

        genres = []
        for gid, gdata in lbl_r.json().get("entities", {}).items():
            lbl = gdata.get("labels", {}).get("en", {}).get("value", "").strip().lower()
            if lbl:
                genres.append(lbl)
        return genres
    except Exception:
        return []


def lookup_artist_genres(title):
    """Prüft alle Artist-Kandidaten im Titel über Cache -> Bandcamp -> Wikidata."""
    candidates = extract_candidate_artists(title)
    if not candidates:
        return []

    cache = _load_artist_cache()
    collected = []

    for artist in candidates:
        key = artist.lower()
        if key in cache:
            genres = cache[key]
        else:
            genres = _lookup_bandcamp_genres(artist)
            if not genres:
                genres = _lookup_wikidata_genres(artist)
            genres = list(dict.fromkeys(genres))
            cache[key] = genres
            save_artist_cache()

        collected.extend(genres)

    return list(dict.fromkeys(collected))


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
            if not ev.get("type"):
                ev["type"] = classify_event_type(
                    ev.get("title", ""),
                    tags=ev.get("tags", ""),
                    source=ev.get("source", ""),
                )
            unique.append(ev)

    unique.sort(key=lambda x: (x.get("date", ""), x.get("time", "")))
    output = {
        "updated_at": NOW.strftime("%d.%m.%Y, %H:%M Uhr"),
        "events": unique,
    }
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    return unique
