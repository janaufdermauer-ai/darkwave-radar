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

# ==============================================================================
# PROFIL 1: DARKWAVE / POST-PUNK / EBM / SYNTH / WAVE
# ==============================================================================

DARKWAVE_KEYWORDS = [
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

DARKWAVE_BANDS = [
    "and the banshees", "siouxsie",
    "joy division", "the cure", "bauhaus", "sisters of mercy",
    "molchat doma", "lebanon hanover", "she past away", "boy harsher",
    "killing joke", "gang of four", "christian death",
    "clan of xymox", "front 242", "deutsch-amerikanische freundschaft",
    "grauzone", "malaria!", "xmal deutschland",
    "warhaus", "balthazar", "tindersticks", "nick cave", "timber timbre",
    "interpol", "editors", "health", "soft kill", "twin tribes",
]

DARKWAVE_CORE_TERMS = {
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
    "just like heaven",}
import unicodedata

# Optionale Venue-Aliase, falls zwei Scraper denselben Club leicht anders schreiben
VENUE_ALIASES = {
    "gebaeude 9": "gebaude 9",
    "gebäude 9": "gebaude 9",
    "carlswerk victoria": "carlswerk victoria",
    "carlswerk": "carlswerk victoria",
    "sonic ballroom": "sonic ballroom",
    "kult41": "kult41",
    "kult 41": "kult41",
    "asimetric bar": "asimetric bar",
    "asimetric": "asimetric bar",
}

DARKWAVE_WEAK_TERMS = {
    "wave",
    "noise",
    "industrial",
    "art-rock", "art rock",
    "art-punk", "art punk",
    "chamber pop",
    "baroque pop",
    "experimental",
    "avantgarde", "avant-garde",
    "drone",
    "dark pop",
    "krautrock",
}

DARKWAVE_EXCLUDE_TERMS = (
    "emocore",
    "pop-punk", "pop punk", "skate-punk", "skate punk",
    "ska-punk", "ska punk", "folk-punk", "folk punk",
    "deutschpunk", "oi!", "streetpunk", "hardcore punk",
    "power-pop", "power pop",
    "hamburger schule", "indie pop", "indie-pop", "deutschpop", "german pop",
    "death metal", "black metal", "heavy metal", "doom metal", "stoner rock", "sludge",
    "indie party", "indie-party", "indie disco", "indie-disco",
    "britpop", "90s party", "90er party", "freestyle", "rap",
)

# ==============================================================================
# PROFIL 2: PSYCH ROCK / STONER / FUZZ / DESERT / SPACE / DOOM
# ==============================================================================

PSYCH_KEYWORDS = [
    "psych rock", "psych-rock", "psychedelic rock", "neo-psychedelia", "neo psychedelia",
    "heavy psych", "acid rock", "acid-rock", "space rock", "space-rock",
    "stoner rock", "stoner-rock", "stoner metal", "stoner doom",
    "desert rock", "desert-rock", "fuzz rock",
    "doom metal", "sludge", "sludge metal",
    "occult rock", "retro rock", "vintage rock", "70s rock",
    "krautrock", "garage psych", "garage rock", "surf rock",
    "prog rock", "progressive rock",
    "psychedelic", "stoner", "fuzz", "doom", "drone",
]
def _strip_accents(text: str) -> str:
    s = unicodedata.normalize("NFD", text or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return s.lower().replace("å", "a").replace("ø", "o").replace("ß", "ss")

PSYCH_BANDS = [
    "green lung", "colour haze", "kadavar", "all them witches", "king buffalo",
    "elder", "uncle acid", "electric wizard", "sleep", "om", "high on fire",
    "monolord", "windhand", "pallbearer", "conan", "bongripper", "eyehategod",
    "kyuss", "fu manchu", "nebula", "brant bjork", "truckfighters", "1000mods",
    "planet of zeus", "samsara blues experiment", "my sleeping karma",
    "causa sui", "motorpsycho", "earthless", "kikagaku moyo", "minami deutsch",
    "king gizzard", "osees", "thee oh sees", "ty segall", "fuzz",
    "wand", "slift", "black angels", "the black angels", "brian jonestown massacre",
    "wooden shjips", "moon duo", "dead meadow", "black mountain", "graveyard",
    "witchcraft", "blues pills", "radio moscow", "earth", "sunn o)))", "boris", "russian circles",
]

PSYCH_CORE_TERMS = {
    "psych rock", "psych-rock", "psychedelic rock", "neo-psychedelia", "neo psychedelia",
    "heavy psych", "acid rock", "acid-rock", "space rock", "space-rock",
    "stoner rock", "stoner-rock", "stoner metal", "stoner doom",
    "desert rock", "desert-rock", "fuzz rock",
    "doom metal", "sludge", "sludge metal",
    "occult rock", "retro rock", "vintage rock", "70s rock",
    "krautrock", "garage psych",
}

PSYCH_WEAK_TERMS = {
    "psychedelic",
    "stoner",
    "fuzz",
    "doom",
    "drone",
    "garage rock",
    "surf rock",
    "prog rock",
    "progressive rock",
}
def normalize_venue(venue: str) -> str:
    v = re.sub(r"[^a-z0-9]+", " ", _strip_accents(venue)).strip()
    return VENUE_ALIASES.get(v, v)

PSYCH_EXCLUDE_TERMS = (
    "post punk", "post-punk", "synthpop", "synth-pop", "ebm", "dark electro", "minimal wave", "coldwave", "cold wave",
    "ndw", "nndw", "schlager", "karneval", "hip-hop", "hip hop", "rap", "freestyle",
    "pop-punk", "pop punk", "ska-punk", "ska punk", "deutschpop", "german pop",
    "death metal", "black metal", "metalcore", "deathcore", "power metal", "thrash metal", "modern metal",
)

# Gemeinsame Basis-Listen (für Rückwärtskompatibilität & schnelle Checks)
KEYWORDS = list(dict.fromkeys(DARKWAVE_KEYWORDS + PSYCH_KEYWORDS))
BAND_WHITELIST = list(dict.fromkeys(DARKWAVE_BANDS + PSYCH_BANDS))
def _clean_title_tokens(title: str) -> tuple[str, str]:
    """
    Liefert (vollstaendiger_titel_normalisiert, hauptact_normalisiert).
    Entfernt dabei Ortszusätze in Klammern wie [Haugesund] oder (UK).
    """
    s = _strip_accents(title)
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", s)
    full_norm = re.sub(r"[^a-z0-9]+", " ", s).strip()

AMBIGUOUS_BANDS = {
    "health", "trust", "low", "air", "spleen", "editors", "suicide",
    "sleep", "om", "earth", "fuzz", "wand", "boris", "conan", "elder", "nebula",
}

STRICT_BLACKLIST = (
    "post-hardcore", "post hardcore", "melodic hardcore",
    "visual kei", "visual-kei", "j-rock", "jrock", "j-pop", "k-pop",
    "hip-hop", "hip hop", "nu metal", "nu-metal",
    "reggae", "rocksteady", "dancehall",
    "metalcore", "deathcore", "screamo",
    "take me out", "modern love", "king kong kicks", "dada dance",
    "psychobilly", "rockabilly", "schlager", "karneval", "90s party", "90er party", "80s party", "80er party", 
)

_DARKWAVE_EXCLUDE_RE = re.compile(
    r"(?<!\w)(" + "|".join(re.escape(t) for t in DARKWAVE_EXCLUDE_TERMS) + r")(?!\w)",
    re.I,
)
_PSYCH_EXCLUDE_RE = re.compile(
    r"(?<!\w)(" + "|".join(re.escape(t) for t in PSYCH_EXCLUDE_TERMS) + r")(?!\w)",
    re.I,
)

DARKWAVE_PROFILE = {
    "keywords": DARKWAVE_KEYWORDS,
    "bands": DARKWAVE_BANDS,
    "core_terms": DARKWAVE_CORE_TERMS,
    "weak_terms": DARKWAVE_WEAK_TERMS,
    "exclude_re": _DARKWAVE_EXCLUDE_RE,
}

PSYCH_PROFILE = {
    "keywords": PSYCH_KEYWORDS,
    "bands": PSYCH_BANDS,
    "core_terms": PSYCH_CORE_TERMS,
    "weak_terms": PSYCH_WEAK_TERMS,
    "exclude_re": _PSYCH_EXCLUDE_RE,
}

_NON_BAND_EVENT_RE = re.compile(
    r"\b(?:party|clubnacht|disco|dj|karaoke|comedy|kabarett|lesung|poetry\s*slam|quiz|flohmarkt|festival|showcase)\b",
    re.I,
)

_PARTY_KEYWORDS_RE = re.compile(
    r"\b(?:party|clubnacht|disco|dj|dj[- ]?set|tanz|tanznacht|aftershow|special|vinyl|floor|80s|90s|80er|90er|night|nacht)\b",
    re.I,
)

MONTHS = {
    "januar": 1, "jan": 1, "februar": 2, "feb": 2, "märz": 3, "maerz": 3, "mär": 3,
    "april": 4, "apr": 4, "mai": 5, "juni": 6, "jun": 6, "juli": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "oktober": 10, "okt": 10,
    "november": 11, "nov": 11, "dezember": 12, "dez": 12,
}
    lead_raw = re.split(r"\s*(?:/|\+|&|,|feat\.|with|support:?|special guest)\s*", s)[0]
    lead_norm = re.sub(r"[^a-z0-9]+", " ", lead_raw).strip()
    return full_norm, lead_norm

NOW = datetime.now()
TODAY = NOW.strftime("%Y-%m-%d")
MAX_FUTURE_DATE = (NOW + timedelta(days=365)).strftime("%Y-%m-%d")

ARTIST_CACHE_FILE = "cache/artist_cache.json"
_ARTIST_CACHE = None
def _is_party_title(title: str) -> bool:
    t = _strip_accents(title)
    return bool(re.search(r"\b(party|dj|clubnacht|tanz|disco|aftershow)\b", t))

_TITLE_NOISE_RE = re.compile(
    r"\s*(?:[-–—|/:]|//|\(|\b(?:live|tour|202\d|köln|cologne|bonn|support|guests?|sold out|ausverkauft|verlegt)\b).*$",
    re.I,
)


def is_valid_event_date(date_str):
    if not date_str or "????" in date_str:
def _is_same_event(ev_a: dict, ev_b: dict) -> bool:
    """Prüft konservativ, ob zwei Einträge eindeutig dasselbe Event beschreiben."""
    if (ev_a.get("date") or "").strip() != (ev_b.get("date") or "").strip():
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


def match_bands_in_title(title, whitelist=None):
    clean_title = re.sub(r"\s+", " ", str(title or "")).strip()
    if not clean_title:
        return []

    low_title = clean_title.lower()
    active_list = whitelist if whitelist is not None else BAND_WHITELIST
    hits = []

    for band in active_list:
        b = band.strip().lower()
        if not b:
            continue

        if not re.search(rf"(?<![\w-]){re.escape(b)}(?![\w-])", low_title):
            continue

        if b in AMBIGUOUS_BANDS:
            if not re.match(rf"^(?:club\s+volta\s*//\s*|carlswerk\s+victoria\s*//\s*)?{re.escape(b)}(?:\s*[-–—|/:(]|//|$)", low_title):
                continue

        hits.append(f"Ref: {band}")

    return list(dict.fromkeys(hits))


def _match_against_profile(low_text, effective_title, profile):
    if any(b in low_text for b in STRICT_BLACKLIST):
        return False, []

    kw_hits = list(dict.fromkeys(
        kw for kw in profile["keywords"]
        if re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", low_text)
    ))

    band_hits = match_bands_in_title(effective_title, whitelist=profile["bands"])
    has_hard_exclude = bool(profile["exclude_re"].search(low_text))

    if kw_hits or band_hits:
        strong_hits = [kw for kw in kw_hits if kw.lower() not in profile["weak_terms"]]
        weak_hits = [kw for kw in kw_hits if kw.lower() in profile["weak_terms"]]
        if band_hits or strong_hits or len(weak_hits) >= 2:
            has_core = (
                bool(band_hits)
                or len(weak_hits) >= 2
                or any(kw.lower() in profile["core_terms"] for kw in kw_hits)
            )
            if not (has_hard_exclude and not has_core):
                return True, kw_hits + band_hits

    return False, []


def check_match(text, title=None, use_artist_lookup=True):
    low = text.lower()
    effective_title = title if title is not None else (text.splitlines()[0] if text.strip() else "")

    dw_ok, dw_hits = _match_against_profile(low, effective_title, DARKWAVE_PROFILE)
    ps_ok, ps_hits = _match_against_profile(low, effective_title, PSYCH_PROFILE)

    if dw_ok or ps_ok:
        return True, list(dict.fromkeys(dw_hits + ps_hits))

    if (
        use_artist_lookup
        and effective_title
        and not _NON_BAND_EVENT_RE.search(effective_title)
    ):
        ext_genres = lookup_artist_genres(effective_title)
        if ext_genres:
            ext_low = f"{effective_title}\n{', '.join(ext_genres)}".lower()
            dw_ok, dw_hits = _match_against_profile(ext_low, effective_title, DARKWAVE_PROFILE)
            ps_ok, ps_hits = _match_against_profile(ext_low, effective_title, PSYCH_PROFILE)
            if dw_ok or ps_ok:
                return True, list(dict.fromkeys(dw_hits + ps_hits))

    return False, []


def classify_event_scene(title, tags=None):
    """Bestimmt die Welt ('darkwave', 'psych' oder 'both') anhand isolierter Profile."""
    tag_list = tags if isinstance(tags, list) else (tags.split(",") if isinstance(tags, str) else [])
    blob_low = f"{title or ''}\n{' '.join(str(t) for t in tag_list)}".lower()
    eff_title = str(title or "").strip()

    dw_ok, _ = _match_against_profile(blob_low, eff_title, DARKWAVE_PROFILE)
    ps_ok, _ = _match_against_profile(blob_low, eff_title, PSYCH_PROFILE)

    if dw_ok and ps_ok:
        return "both"
    if ps_ok:
        return "psych"
    return "darkwave"


def classify_event_type(title, text="", tags=None, source=""):
    """Klassifiziert ein Event strukturell in 'festival', 'party' oder 'concert'."""
    t = str(title or "").strip()
    low_t = t.lower()
    tag_list = tags if isinstance(tags, list) else (tags.split(",") if isinstance(tags, str) else [])
    low_all = f"{t}\n{text}\n{' '.join(tag_list)}".lower()

    if "festival" in low_all or "wave-gotik-treffen" in low_t:
        return "festival"

    if _PARTY_KEYWORDS_RE.search(low_t) or any(
        _PARTY_KEYWORDS_RE.search(str(tag)) for tag in tag_list
    ):
        return "party"

    return "concert"


# ==============================================================================
# AUTOMATISCHE GENRE-ANREICHERUNG (CACHE -> BANDCAMP -> WIKIDATA)
# ==============================================================================
    if normalize_venue(ev_a.get("venue", "")) != normalize_venue(ev_b.get("venue", "")):
        return False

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
    # Konzert und Party am selben Abend im selben Laden nicht versehentlich verschmelzen
    if _is_party_title(ev_a.get("title", "")) != _is_party_title(ev_b.get("title", "")):
        return False

    full_a, lead_a = _clean_title_tokens(ev_a.get("title", ""))
    full_b, lead_b = _clean_title_tokens(ev_b.get("title", ""))

def save_artist_cache():
    if _ARTIST_CACHE is not None:
        parent = os.path.dirname(ARTIST_CACHE_FILE)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(ARTIST_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(_ARTIST_CACHE, f, ensure_ascii=False, indent=2)
    if not full_a or not full_b:
        return False

    # 1. Vollständiger bereinigter Titel identisch
    if full_a == full_b:
        return True

def extract_clean_artist_name(title):
    t = re.sub(r"^(?:club\s+volta|carlswerk\s+victoria)\s*//\s*", "", str(title or "").strip(), flags=re.I)
    t = _TITLE_NOISE_RE.sub("", t).strip(" -–—|/:•")
    return t
    # 2. Hauptact identisch (mind. 3 Zeichen, um Zufallstreffer zu vermeiden)
    if len(lead_a) >= 3 and lead_a == lead_b:
        return True

    return False

def extract_candidate_artists(title):
    raw = extract_clean_artist_name(title)
    if not raw:
        return []

    candidates = [raw]
    parts_mit = re.split(r"\b(?:mit|with|w/|feat\.?|ft\.?)\b", raw, flags=re.I)
    if len(parts_mit) > 1:
        after_mit = parts_mit[1].strip(" -–—|/:•")
        first_act = re.split(r"\s*(?:&|,|\s\+\s)\s*", after_mit)[0].strip(" -–—|/:•")
        if len(first_act) >= 2 and first_act not in candidates:
            candidates.append(first_act)
def _has_real_url(ev: dict) -> bool:
    u = (ev.get("url") or "").strip()
    return bool(u) and u != "#" and "duckduckgo.com" not in u

    return candidates[:2]

def _pick_better_event(existing: dict, candidate: dict) -> dict:
    """Behält den hochwertigeren Eintrag (Direkt-URL > Uhrzeit > Tags) und ergänzt fehlende Felder."""
    ex_url = _has_real_url(existing)
    ca_url = _has_real_url(candidate)

def _lookup_bandcamp_genres(artist):
    genres = []
    try:
        r = requests.get(
            "https://bandcamp.com/search",
            params={"q": artist, "item_type": "b"},
            headers=HEADERS,
            timeout=5,
        )
        if not r.ok:
            return []
    if ca_url and not ex_url:
        winner, loser = dict(candidate), existing
    elif ex_url and not ca_url:
        winner, loser = dict(existing), candidate
    else:
        ex_score = (1 if existing.get("time") else 0) + len(existing.get("tags") or "")
        ca_score = (1 if candidate.get("time") else 0) + len(candidate.get("tags") or "")
        winner, loser = (dict(candidate), existing) if ca_score > ex_score else (dict(existing), candidate)

        soup = BeautifulSoup(r.text, "html.parser")
        target_low = artist.strip().lower()
    if not winner.get("time") and loser.get("time"):
        winner["time"] = loser["time"]
    if not winner.get("tags") and loser.get("tags"):
        winner["tags"] = loser["tags"]
    if not _has_real_url(winner) and _has_real_url(loser):
        winner["url"] = loser["url"]

        for res in soup.select("li.searchresult"):
            heading_el = res.select_one(".heading a") or res.select_one(".heading")
            if not heading_el:
                continue
            found_name = " ".join(heading_el.get_text(" ", strip=True).split()).lower()
            if found_name != target_low:
                continue
    return winner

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
def deduplicate_events(events: list[dict]) -> list[dict]:
    """Entfernt ausschließlich eindeutig doppelte Events über alle Scraper hinweg."""
    unique: list[dict] = []

            if genres:
    for ev in events:
        matched_idx = None
        for idx, existing in enumerate(unique):
            if _is_same_event(existing, ev):
                matched_idx = idx
                break

        time.sleep(0.2)
    except Exception:
        pass
    return genres


def _lookup_wikidata_genres(artist):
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
            timeout=4,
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
            timeout=4,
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
            timeout=4,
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
    candidates = extract_candidate_artists(title)
    if not candidates:
        return []

    cache = _load_artist_cache()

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

        if genres:
            return genres

    return []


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
            if not ev.get("scene"):
                ev["scene"] = classify_event_scene(
                    ev.get("title", ""),
                    tags=ev.get("tags", ""),
                )
        if matched_idx is None:
            unique.append(ev)
        else:
            unique[matched_idx] = _pick_better_event(unique[matched_idx], ev)

    unique.sort(key=lambda x: (x.get("date", ""), x.get("time", "")))
    output = {
        "updated_at": NOW.strftime("%d.%m.%Y, %H:%M Uhr"),
        "events": unique,
    }
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    return unique
