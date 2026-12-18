from datetime import datetime
import json
import re
import unicodedata
from pathlib import Path


def log(msg: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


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


def _strip_accents(text: str) -> str:
    s = unicodedata.normalize("NFD", text or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return s.lower().replace("å", "a").replace("ø", "o").replace("ß", "ss")


def normalize_venue(venue: str) -> str:
    v = re.sub(r"[^a-z0-9]+", " ", _strip_accents(venue)).strip()
    return VENUE_ALIASES.get(v, v)


def _clean_title_tokens(title: str) -> tuple[str, str]:
    """
    Liefert (vollstaendiger_titel_normalisiert, hauptact_normalisiert).
    Entfernt dabei Ortszusätze in Klammern wie [Haugesund] oder (UK).
    """
    s = _strip_accents(title)
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", s)
    full_norm = re.sub(r"[^a-z0-9]+", " ", s).strip()

    lead_raw = re.split(r"\s*(?:/|\+|&|,|feat\.|with|support:?|special guest)\s*", s)[0]
    lead_norm = re.sub(r"[^a-z0-9]+", " ", lead_raw).strip()
    return full_norm, lead_norm


def _is_party_title(title: str) -> bool:
    t = _strip_accents(title)
    return bool(re.search(r"\b(party|dj|clubnacht|tanz|disco|aftershow)\b", t))


def _is_same_event(ev_a: dict, ev_b: dict) -> bool:
    """Prüft konservativ, ob zwei Einträge eindeutig dasselbe Event beschreiben."""
    if (ev_a.get("date") or "").strip() != (ev_b.get("date") or "").strip():
        return False

    if normalize_venue(ev_a.get("venue", "")) != normalize_venue(ev_b.get("venue", "")):
        return False

    # Konzert und Party am selben Abend im selben Laden nicht versehentlich verschmelzen
    if _is_party_title(ev_a.get("title", "")) != _is_party_title(ev_b.get("title", "")):
        return False

    full_a, lead_a = _clean_title_tokens(ev_a.get("title", ""))
    full_b, lead_b = _clean_title_tokens(ev_b.get("title", ""))

    if not full_a or not full_b:
        return False

    # 1. Vollständiger bereinigter Titel identisch
    if full_a == full_b:
        return True

    # 2. Hauptact identisch (mind. 3 Zeichen, um Zufallstreffer zu vermeiden)
    if len(lead_a) >= 3 and lead_a == lead_b:
        return True

    return False


def _has_real_url(ev: dict) -> bool:
    u = (ev.get("url") or "").strip()
    return bool(u) and u != "#" and "duckduckgo.com" not in u


def _pick_better_event(existing: dict, candidate: dict) -> dict:
    """Behält den hochwertigeren Eintrag (Direkt-URL > Uhrzeit > Tags) und ergänzt fehlende Felder."""
    ex_url = _has_real_url(existing)
    ca_url = _has_real_url(candidate)

    if ca_url and not ex_url:
        winner, loser = dict(candidate), existing
    elif ex_url and not ca_url:
        winner, loser = dict(existing), candidate
    else:
        ex_score = (1 if existing.get("time") else 0) + len(existing.get("tags") or "")
        ca_score = (1 if candidate.get("time") else 0) + len(candidate.get("tags") or "")
        winner, loser = (dict(candidate), existing) if ca_score > ex_score else (dict(existing), candidate)

    if not winner.get("time") and loser.get("time"):
        winner["time"] = loser["time"]
    if not winner.get("tags") and loser.get("tags"):
        winner["tags"] = loser["tags"]
    if not _has_real_url(winner) and _has_real_url(loser):
        winner["url"] = loser["url"]

    return winner


def deduplicate_events(events: list[dict]) -> list[dict]:
    """Entfernt ausschließlich eindeutig doppelte Events über alle Scraper hinweg."""
    unique: list[dict] = []

    for ev in events:
        matched_idx = None
        for idx, existing in enumerate(unique):
            if _is_same_event(existing, ev):
                matched_idx = idx
                break

        if matched_idx is None:
            unique.append(ev)
        else:
            unique[matched_idx] = _pick_better_event(unique[matched_idx], ev)

    return unique


def save_events_json(events: list[dict], path: str = "events.json") -> None:
    target = Path(path)
    target.write_text(
        json.dumps(events, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
