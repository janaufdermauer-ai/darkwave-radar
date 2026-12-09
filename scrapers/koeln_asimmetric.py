from datetime import datetime
import re
from urllib.parse import quote
from common import (
    NOW,
    check_match,
    classify_event_type,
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
_SINGLE_LINE_DATE_RE = re.compile(
    rf"^(\d{{1,2}})\.\s*({_MONTH_PAT})\.?(?:\s+(?:Mo|Di|Mi|Do|Fr|Sa|So)\w*)?$",
    flags=re.IGNORECASE,
)
_DAY_ONLY_RE = re.compile(r"^(\d{1,2})\.$")
_MONTH_ONLY_RE = re.compile(rf"^({_MONTH_PAT})\.?$", flags=re.IGNORECASE)
_WEEKDAY_ONLY_RE = re.compile(r"^(?:Mo|Di|Mi|Do|Fr|Sa|So)$", flags=re.IGNORECASE)


def _build_iso_date(day, month_str):
    month = MONTHS_DE[month_str.lower()]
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
        if _WEEKDAY_ONLY_RE.match(ln):
            continue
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

    blocks = []
    current_date = ""
    current_lines = []
    i = 0

    while i < len(raw_lines):
        line = raw_lines[i]

        if line.startswith("Konzertanfragen:") or line.startswith("ASIMMETRIC BAR"):
            if current_date and current_lines:
                blocks.append((current_date, current_lines))
            break

        m_single = _SINGLE_LINE_DATE_RE.match(line)
        m_day = _DAY_ONLY_RE.match(line)
        m_month = _MONTH_ONLY_RE.match(raw_lines[i + 1]) if (m_day and i + 1 < len(raw_lines)) else None

        if m_single:
            if current_date and current_lines:
                blocks.append((current_date, current_lines))
            current_date = _build_iso_date(int(m_single.group(1)), m_single.group(2))
            current_lines = []
            i += 1
            continue

        if m_day and m_month:
            if current_date and current_lines:
                blocks.append((current_date, current_lines))
            current_date = _build_iso_date(int(m_day.group(1)), m_month.group(1))
            current_lines = []
            i += 2
            continue

        if current_date:
            current_lines.append(line)
        i += 1

    if current_date and current_lines:
        blocks.append((current_date, current_lines))

    results = []
    seen = set()

    for date_str, lines in blocks:
        body_lines = [
            ln for ln in lines
            if not _WEEKDAY_ONLY_RE.match(ln)
            and not ln.startswith("Details anzeigen zu ")
            and "Kalenderdatei herunterladen" not in ln
            and "Google Kalender" not in ln
        ]

        title = _extract_title(lines)
        if not title or any(w in title.lower() for w in ("fällt aus", "abgesagt", "cancelled")):
            continue

        block_text = f"{title}\n" + "\n".join(body_lines)
        matched, hits = check_match(block_text, title=title)
        if not matched:
            continue

        time_str = extract_time(block_text)
        key = (date_str, title.lower())
        if key in seen:
            continue
        seen.add(key)

        tags_str = ", ".join(dict.fromkeys(hits))[:120]
        ev_type = classify_event_type(title, text=block_text, tags=hits, source="asimmetric.de")
        event_url = f"{URL}#:~:text={quote(title[:80])}"

        log(f"  [Asimmetric] {date_str} | {title} -> TREFFER ({tags_str})")
        results.append({
            "date": date_str,
            "time": time_str,
            "title": title[:160],
            "venue": "Asimmetric Bar",
            "city": "Köln",
            "type": ev_type,
            "tags": tags_str,
            "source": "asimmetric.de",
            "url": event_url,
        })

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
