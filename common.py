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

PSYCH_EXCLUDE_TERMS = (
    "post punk", "post-punk", "synthpop", "synth-pop", "ebm", "dark electro", "minimal wave", "coldwave", "cold wave",
    "ndw", "nndw", "schlager", "karneval", "hip-hop", "hip hop", "rap", "freestyle",
    "pop-punk", "pop punk", "ska-punk", "ska punk", "deutschpop", "german pop",
    "death metal", "black metal", "metalcore", "deathcore", "power metal", "thrash metal", "modern metal",
)

# Gemeinsame Basis-Listen (für Rückwärtskompatibilität & schnelle Checks)
KEYWORDS = list(dict.fromkeys(DARKWAVE_KEYWORDS + PSYCH_KEYWORDS))
BAND_WHITELIST = list(dict.fromkeys(DARKWAVE_BANDS + PSYCH_BANDS))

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
    "august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9, "oktober": 10, "okt": 10,
    "november": 11, "nov": 11, "dezember": 12, "dez": 12,
}

NOW = datetime.now()
TODAY = NOW.strftime("%Y-%m-%d")
MAX_FUTURE_DATE = (NOW + timedelta(days=365)).strftime("%Y-%m-%d")

ARTIST_CACHE_FILE = "cache/artist_cache.json"
EMPTY_CACHE_TTL_SECONDS = 24 * 3600  # 1 Tag statt 7 Tage für leere Lookups
EMPTY_CACHE_RETRY_CAP = 50           # Max. erneute Lookups für leere Einträge pro Run
_EMPTY_RETRY_COUNT = 0
_ARTIST_CACHE = None

_TITLE_NOISE_RE = re.compile(
    r"\s*(?:[-–—|/:]|//|\(|\b(?:live|tour|202\d|köln|cologne|bonn|support|guests?|sold out|ausverkauft|verlegt)\b).*
