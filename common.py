from datetime import datetime, timedelta
import json
import re
from urllib.parse import urlparse
import requests
from bs4 import BeautifulSoup

NOW = datetime.now()
TODAY = NOW.strftime("%Y-%m-%d")
MAX_FUTURE_DATE = (NOW + timedelta(days=183)).strftime("%Y-%m-%d")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
}

KEYWORDS = [
    "post-punk", "post punk", "postpunk",
    "dark wave", "darkwave", "cold wave", "coldwave", "synth wave", "synthwave", "new wave", "wave",
    "goth", "gothic", "batcave", "deathrock",
    "ebm", "industrial", "minimal synth", "dark electro", "aggrotech",
    "shoegaze", "indie", "alternative", "krautrock", "noise", "garage", "art-punk", "art punk",
    "80s", "eighties", "schwarze szene", "schwarz",
]

MONTH_NAMES_DE = {
    "januar": 1, "jan": 1,
    "februar": 2, "feb": 2,
    "märz": 3, "maerz": 3, "mär": 3, "mrz": 3,
    "april": 4, "apr": 4,
    "mai": 5,
    "juni": 6, "jun": 6,
    "juli": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9,
    "oktober": 10, "okt": 10,
    "november": 11, "nov": 11,
    "dezember": 12, "dez": 12,
}

STOP_WORDS = {
    "und", "the", "live", "konzert", "party", "mit", "im", "in", "am", "der", "die", "das",
    "special", "night", "club", "bonn", "köln", "koeln", "presents", "present",
}


def log(msg):
    print(msg, flush=True)


def is_valid_event_date(date_str):
    if not date_str or not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
        return False
    return TODAY <= date_str <= MAX_FUTURE_DATE


def fetch_soup(url, timeout=10):
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        r.encoding = r.apparent_encoding or "utf-8"
        return BeautifulSoup(r.text, "html.parser")
    except Exception as e:
        log(f"  [Fehler] {url}: {e}")
        return None


def clean_main_text(soup):
    if not soup:
        return ""
    copy = BeautifulSoup(str(soup), "html.parser")
    for tag in copy(["nav", "header", "footer", "script", "style", "aside", "form"]):
        tag.decompose()
    return "\n".join(line.strip() for line in copy.get_text("\n").splitlines() if line.strip())


def extract_json_ld_meta(soup):
    title, date_str, time_str = "", "", ""
    if not soup:
        return title, date_str, time_str

    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string or script.get_text() or ""
        if not raw.strip():
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue

        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            graph = item.get("@graph")
            candidates = graph if isinstance(graph, list) else [item]
            for entry in candidates:
                if not isinstance(entry, dict):
                    continue
                etype = str(entry.get("@type", "")).lower()
                if "event" in etype or entry.get("startDate"):
                    if not title and entry.get("name"):
                        title = str(entry.get("name")).strip()
                    start = str(entry.get("startDate", "")).strip()
                    m_date = re.match(r"^(\d{4}-\d{2}-\d{2})", start)
                    if m_date and not date_str:
                        date_str = m_date.group(1)
                    m_time = re.search(r"T(\d{2}:\d{2})", start)
                    if m_time and not time_str:
                        time_str = m_time.group(1)
    return title, date_str, time_str


def extract_date(text):
    if not text:
        return ""

    # ISO-Format YYYY-MM-DD
    m_iso = re.search(r"\b(20\d{2})-(\d{2})-(\d{2})\b", text)
    if m_iso:
        try:
            return datetime(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))).strftime("%Y-%m-%d")
        except ValueError:
            pass

    # Deutsches Format TT.MM.JJJJ oder TT.MM.JJ
    m_de = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{2,4})\b", text)
    if m_de:
        day = int(m_de.group(1))
        month = int(m_de.group(2))
        yr_raw = m_de.group(3)
        year = int(yr_raw) + 2000 if len(yr_raw) == 2 else int(yr_raw)
        try:
            return datetime(year, month, day).strftime("%Y-%m-%d")
        except ValueError:
            pass

    # Deutsches Format ohne Jahr TT.MM.
    m_short = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(?!\d)", text)
    if m_short:
        day = int(m_short.group(1))
        month = int(m_short.group(2))
        year = NOW.year + (1 if month < NOW.month - 1 else 0)
        try:
            return datetime(year, month, day).strftime("%Y-%m-%d")
        except ValueError:
            pass

    # Ausgeschriebene deutsche Monate wie "14. März 2026" oder "21. Dez."
    m_word = re.search(
        r"\b(\d{1,2})\.?\s*(januar|jan|februar|feb|märz|maerz|mär|mrz|april|apr|mai|juni|jun|juli|jul|august|aug|september|sept|sep|oktober|okt|november|nov|dezember|dez)\.?(?:\s+(\d{2,4}))?\b",
        text.lower(),
    )
    if m_word:
        day = int(m_word.group(1))
        month = MONTH_NAMES_DE[m_word.group(2)]
        yr_raw = m_word.group(3)
        if yr_raw:
            year = int(yr_raw) + 2000 if len(yr_raw) == 2 else int(yr_raw)
        else:
            year = NOW.year + (1 if month < NOW.month - 1 else 0)
        try:
            return datetime(year, month, day).strftime("%Y-%m-%d")
        except ValueError:
            pass

    return ""


def extract_time(text):
    if not text:
        return "--:--"
    m = re.search(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\s*(?:uhr)?\b", text, flags=re.IGNORECASE)
    if m:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    m_ab = re.search(r"\bab\s+([01]?\d|2[0-3])\s*uhr\b", text, flags=re.IGNORECASE)
    if m_ab:
        return f"{int(m_ab.group(1)):02d}:00"
    return "--:--"


def check_match(text):
    if not text:
        return False, []
    low = text.lower()
    hits = []
    for kw in KEYWORDS:
        pattern = r"(?<!\w)" + re.escape(kw.lower()) + r"(?!\w)"
        if re.search(pattern, low):
            hits.append(kw)
    return len(hits) > 0, hits


def _title_tokens(title):
    words = re.findall(r"[a-z0-9äöüß]+", title.lower())
    return {w for w in words if len(w) > 2 and w not in STOP_WORDS}


def save_events_json(events, filename="events.json"):
    unique = []
    single_room_venues = {"kult41", "namenlos", "bla", "alte vhs", "rpz bonn"}

    for ev in events:
        ev_date = ev.get("date", "")
        if not is_valid_event_date(ev_date):
            continue

        ev_title = ev.get("title", "").strip()
        if not ev_title:
            continue

        ev_venue = ev.get("venue", "").strip().lower()
        ev_tokens = _title_tokens(ev_title)
        is_duplicate = False

        for existing in unique:
            if existing.get("date") != ev_date:
                continue
            ex_title = existing.get("title", "").strip()
            ex_venue = existing.get("venue", "").strip().lower()
            ex_tokens = _title_tokens(ex_title)

            if ev_title.lower() == ex_title.lower():
                is_duplicate = True
            elif ev_tokens and ex_tokens and (ev_tokens <= ex_tokens or ex_tokens <= ev_tokens):
                is_duplicate = True
            elif len(ev_tokens & ex_tokens) >= 2:
                is_duplicate = True
            elif ev_venue in single_room_venues and ev_venue == ex_venue:
                is_duplicate = True

            if is_duplicate:
                log(
                    f"  [Duplikat übersprungen] {ev_date} | {ev_title} ({ev.get('source')}) "
                    f"-> bereits vorhanden als '{ex_title}' ({existing.get('source')})"
                )
                break

        if not is_duplicate:
            unique.append(ev)

    unique.sort(key=lambda x: (x.get("date", ""), x.get("time", "")))
    output = {
        "updated_at": NOW.strftime("%d.%m.%Y, %H:%M Uhr"),
        "events": unique,
    }
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    return unique
