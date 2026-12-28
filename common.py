import json
import os
import re
from datetime import datetime, timedelta
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
}

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ESSENTIALS_FILE = os.path.join(BASE_DIR, "essentials.json")


def log(msg):
    print(msg, flush=True)


def _load_essentials():
    """Lädt Bandlisten und mehrdeutige Namen aus essentials.json."""
    if not os.path.exists(ESSENTIALS_FILE):
        return [], [], set()
    try:
        with open(ESSENTIALS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        dw = list(dict.fromkeys(str(b).strip().lower() for b in data.get("darkwave", []) if str(b).strip()))
        ps = list(dict.fromkeys(str(b).strip().lower() for b in data.get("psych", []) if str(b).strip()))
        amb = {str(b).strip().lower() for b in data.get("ambiguous", []) if str(b).strip()}
        return dw, ps, amb
    except Exception as e:
        log(f"  [Essentials Fehler] {ESSENTIALS_FILE}: {e}")
        return [], [], set()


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

DARKWAVE_CORE_TERMS = {
    "post-punk", "postpunk", "post punk",
    "post-rock", "post rock",
    "darkwave", "dark wave", "coldwave", "cold wave", "minimal wave",
    "new wave", "ndw", "nndw", "no wave",
    "dark folk", "neofolk",
    "goth rock", "gothic rock", "gothic wave", "deathrock", "batcave",
    "ebm", "minimal synth", "synth-punk", "synthpunk", "synthwave",
    "dark electro", "shoegaze",
    "noise-rock", "noise rock", "noise-punk", "noise punk",
    "harsh noise", "power electronics",
    "gothic tumult", "a night like this", "dark night awake", "spleen",
    "just like heaven",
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

PSYCH_EXCLUDE_TERMS = (
    "post punk", "post-punk", "synthpop", "synth-pop", "ebm", "dark electro", "minimal wave", "coldwave", "cold wave",
    "ndw", "nndw", "schlager", "karneval", "hip-hop", "hip hop", "rap", "freestyle",
    "pop-punk", "pop punk", "ska-punk", "ska punk", "deutschpop", "german pop",
    "death metal", "black metal", "metalcore", "deathcore", "power metal", "thrash metal", "modern metal",
)

# Externe Band-Listen aus essentials.json laden
DARKWAVE_BANDS, PSYCH_BANDS, AMBIGUOUS_BANDS = _load_essentials()

# Gemeinsame Basis-Listen (für Rückwärtskompatibilität & schnelle Checks)
KEYWORDS = list(dict.fromkeys(DARKWAVE_KEYWORDS + PSYCH_KEYWORDS))
BAND_WHITELIST = list(dict.fromkeys(DARKWAVE_BANDS + PSYCH_BANDS))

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

_PARTY_KEYWORDS_RE = re.compile(
    r"\b(?:party|clubnacht|disco|dj|dj[- ]?set|tanz|tanznacht|aftershow|special|vinyl|floor|80s|90s|80er|90er|night|nacht)\b",
    re.I,
)

MONTHS = {
    "januar": 1, "jan": 1, "februar": 2, "feb": 2, "märz": 3, "maerz": 3, "mär": 3,
    "april": 4, "apr": 4, "mai": 5, "juni": 6, "jun": 6, "juli": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9, "oktober": 10, "okt": 10,
    "november": 11, "nov": 11, "dezember": 12, "dez": 12,
}

NOW = datetime.now()
TODAY = NOW.strftime("%Y-%m-%d")
MAX_FUTURE_DATE = (NOW + timedelta(days=365)).strftime("%Y-%m-%d")


def is_valid_event_date(date_str):
    if not date_str or "????" in date_str:
        return False
    return TODAY <= date_str <= MAX_FUTURE_DATE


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

        hits.append(band)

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


def check_match(text, title=None, use_artist_lookup=False):
    low = text.lower()
    effective_title = title if title is not None else (text.splitlines()[0] if text.strip() else "")

    dw_ok, dw_hits = _match_against_profile(low, effective_title, DARKWAVE_PROFILE)
    ps_ok, ps_hits = _match_against_profile(low, effective_title, PSYCH_PROFILE)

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


def _dedup_key(ev):
    ev_date = ev.get("date", "")
    venue = str(ev.get("venue", "")).strip().lower()
    title_low = str(ev.get("title", "")).strip().lower()

    for band in BAND_WHITELIST:
        if re.search(rf"(?<![\w-]){re.escape(band)}(?![\w-])", title_low):
            return (ev_date, venue, band)

    norm = re.sub(
        r"\s*(?:[-–—|/:·‧•+]|//|\(|\b(?:live|tour|202\d|ausverkauft|sold\s+out|verlegt)\b).*$",
        "",
        title_low,
        flags=re.I,
    ).strip()
    return (ev_date, venue, norm)


def save_events_json(events, filename="events.json"):
    seen = {}
    for ev in events:
        ev_date = ev.get("date", "")
        if not is_valid_event_date(ev_date):
            continue
        key = _dedup_key(ev)
        if key not in seen:
            seen[key] = ev
        else:
            old_ev = seen[key]
            if len(str(ev.get("title", ""))) < len(str(old_ev.get("title", ""))):
                seen[key] = ev

    unique = list(seen.values())
    for ev in unique:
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

    unique.sort(key=lambda x: (x.get("date", ""), x.get("time", "")))
    output = {
        "updated_at": NOW.strftime("%d.%m.%Y, %H:%M Uhr"),
        "events": unique,
    }
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    return unique
