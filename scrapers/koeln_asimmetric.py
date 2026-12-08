from datetime import datetime
import re
from common import (
    NOW,
    check_match,
    extract_time,
    fetch_soup,
    is_valid_event_date,
    log,
)

URL = "https://asimmetric.de/"

MONTHS_DE = {
    "jan": 1, "januar": 1,
    "feb": 2, "februar": 2,
    "mär": 3, "maerz": 3, "märz": 3, "mrz": 3,
    "apr": 4, "april": 4,
    "mai": 5,
    "jun": 6, "juni": 6,
    "jul": 7, "juli": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "okt": 10, "oktober": 10,
    "nov": 11, "november": 11,
    "dez": 12, "dezember": 12,
}

_MONTH_PAT = "|".join(MONTHS_DE.keys())
_EVENT_START_RE = re.compile(
    rf"^(\d{{1,2}})\.\s*({_MONTH_PAT})\.?(?:\s+(?:Mo|Di|Mi|Do|Fr|Sa|So)\w*)?$",
    flags=re.IGNORECASE,
)


def _parse_asimmetric_date(line):
    m = _EVENT_START_RE.match(line.strip())
    if not m:
        return ""
    day = int(m.group(1))
    month = MONTHS_DE[m.group(2).lower()]
    year = NOW.year
    if month < NOW.month - 2:
        year += 1
    try:
        iso = datetime(year, month, day).strftime("%Y-%m-%d")
        return iso if is_valid_event_date(iso) else ""
    except ValueError:
        return ""


def _extract_title(body_lines):
    for ln in body_lines:
        # Uhrzeit-/Kategoriezeile ("20:00 Uhr", "17:00 Uhr KONZERT", "21:00 Uhr DJ") überspringen
        if re.match(r"^\d{1,2}:\d{2}\s*Uhr\b", ln, re.I):
            continue
        if ln.startswith("Details anzeigen zu "):
            return ln.replace("Details anzeigen zu ", "").rstrip(" +").strip()
        if len(ln) >= 2 and not re.match(r"^(?:KONZERT|DJ|QUIZ|Queer Bar Night)$", ln, re.I):
            return ln
    return ""


def scrape():
    log(f"\n=== ASIMMETRIC BAR KÖLN ({URL}) ===")
    soup = fetch_soup(URL, timeout=12)
    if not soup:
        return []

    root = soup.find(["main", "section"]) or soup.body or soup
    raw_lines = [
        " ".join(ln.split())
        for ln in root.get_text("\n", strip=True).splitlines()
        if " ".join(ln.split())
    ]

    # Event-Blöcke exakt an Datumszeilen ("21. Dez Mo") schneiden, Footer abschneiden
    blocks = []
    current = []
    for line in raw_lines:
        if _EVENT_START_RE.match(line):
            if current:
                blocks.append(current)
            current = [line]
        elif current:
            if line.startswith("Konzertanfragen:") or line.startswith("ASIMMETRIC BAR"):
                blocks.append(current)
                current = []
                break
            current.append(line)
    if current:
        blocks.append(current)

    results = []
    seen = set()

    for lines in blocks:
        date_str = _parse_asimmetric_date(lines[0])
        if not date_str:
            continue

        body_lines = [
            ln for ln in lines[1:]
            if not ln.startswith("Details anzeigen zu ")
            and "Kalenderdatei herunterladen" not in ln
            and "Google Kalender" not in ln
        ]

        title = _extract_title(lines[1:])
        if not title or any(w in title.lower() for w in ("fällt aus", "abgesagt", "cancelled")):
            continue

        block_text = f"{title}\n" + "\n".join(body_lines)
        matched, hits = check_match(block_text)
        if not matched:
            continue

        time_str = extract_time(block_text)
        key = (date_str, title.lower())
        if key in seen:
            continue
        seen.add(key)

        tags_str = ", ".join(dict.fromkeys(hits))[:120]
        log(f"  [Asimmetric] {date_str} | {title} -> TREFFER ({tags_str})")
        results.append({
            "date": date_str,
            "time": time_str,
            "title": title[:160],
            "venue": "Asimmetric Bar",
            "city": "Köln",
            "tags": tags_str,
            "source": "asimmetric.de",
        })

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
