import html
import re
import requests
from bs4 import BeautifulSoup
from common import (
    HEADERS,
    check_match,
    is_valid_event_date,
    log,
)

URL = "https://www.blue-shell.de/programm"

_MONTHS = {
    "jan": "01", "januar": "01",
    "feb": "02", "februar": "02",
    "mär": "03", "maerz": "03", "märz": "03",
    "apr": "04", "april": "04",
    "mai": "05",
    "jun": "06", "juni": "06",
    "jul": "07", "juli": "07",
    "aug": "08", "august": "08",
    "sep": "09", "sept": "09", "september": "09",
    "okt": "10", "oktober": "10",
    "nov": "11", "november": "11",
    "dez": "12", "dezember": "12",
}

# Erkennt Wix-Event-Datumsstrings wie "11. Dez. 2026, 19:00"
_WIX_DATE_RE = re.compile(
    r"(\d{1,2})\.\s*(Jan|Feb|Mär|Maerz|März|Apr|Mai|Jun|Jul|Aug|Sep|Sept|Okt|Nov|Dez)[a-zäöü]*\.?\s*(20\d{2})(?:,\s*(\d{1,2}:\d{2}))?",
    re.I,
)

# ISO-Datum wie "2026-12-11T19:00:00" oder "2026-12-11"
_ISO_DATE_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})(?:[T ](\d{2}:\d{2}))?")

# Punkt-Datum wie "11.12.2026"
_DOT_DATE_RE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(20\d{2})\b")

# Erkennt Zeilen in der VORSCHAU wie "31.01. LEGENDARY PINK DODS"
_PREVIEW_LINE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.\s+(.+)$")


def _extract_date_and_time(text):
    m = _WIX_DATE_RE.search(text)
    if m:
        day = int(m.group(1))
        month = _MONTHS.get(m.group(2).lower()[:3])
        year = int(m.group(3))
        if month and 1 <= day <= 31:
            d = f"{year}-{month}-{day:02d}"
            if is_valid_event_date(d):
                return d, (m.group(4) or "")

    m = _ISO_DATE_RE.search(text)
    if m:
        d = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        if is_valid_event_date(d):
            return d, (m.group(4) or "")

    m = _DOT_DATE_RE.search(text)
    if m:
        day = int(m.group(1))
        month = int(m.group(2))
        year = int(m.group(3))
        if 1 <= day <= 31 and 1 <= month <= 12:
            d = f"{year}-{month:02d}-{day:02d}"
            if is_valid_event_date(d):
                return d, ""

    return "", ""


def _extract_from_raw_html(raw_html):
    found = []
    soup = BeautifulSoup(raw_html, "html.parser")

    # 1. Gesamten lesbaren Text (inkl. VORSCHAU 2026/27) prüfen
    visible_lines = [ln.strip() for ln in soup.get_text("\n").splitlines() if ln.strip()]

    in_preview = False
    current_year = 2026
    for ln in visible_lines:
        up = ln.upper()
        if "VORSCHAU" in up:
            in_preview = True
            continue
        if in_preview:
            if ln.startswith("Bei uns im Club") or ln.startswith("Gefördert von"):
                in_preview = False
                continue
            if re.fullmatch(r"20\d{2}", ln):
                current_year = int(ln)
                continue
            m = _PREVIEW_LINE_RE.match(ln)
            if m:
                day, month = int(m.group(1)), int(m.group(2))
                title = " ".join(m.group(3).split())
                if 1 <= day <= 31 and 1 <= month <= 12:
                    date_str = f"{current_year}-{month:02d}-{day:02d}"
                    if is_valid_event_date(date_str):
                        blob = title + (" Legendary Pink Dots" if "legendary pink dods" in title.lower() else "")
                        matched, hits = check_match(blob)
                        if matched:
                            found.append({
                                "date": date_str,
                                "time": "",
                                "title": title[:160],
                                "venue": "Blue Shell",
                                "city": "Köln",
                                "tags": ", ".join(dict.fromkeys(hits))[:120],
                                "source": "blue-shell.de",
                                "url": URL,
                            })

    # 2. Wix-Warmup-JSON & Script-Blöcke nach Event-Titeln + Datumsangaben absuchen
    unescaped = html.unescape(raw_html)
    unescaped = unescaped.replace("\\/", "/")

    for probe in ("SWEET DREAMS", "LEGENDARY PINK DODS", "New Wave", "2027"):
        idx = unescaped.lower().find(probe.lower())
        if idx != -1:
            snippet = " ".join(unescaped[max(0, idx - 120): min(len(unescaped), idx + 180)].split())
            log(f"  [Blue Shell Probe '{probe}'] {snippet}")

    strings = re.findall(r'"([^"\\]{4,220})"', unescaped)

    for idx, s in enumerate(strings):
        date_str, time_str = _extract_date_and_time(s)
        if not date_str:
            continue

        window = strings[max(0, idx - 6): min(len(strings), idx + 7)]
        clean_window = [
            w.strip() for w in window
            if not w.startswith(("http", "/", "{", "[", "wix:", "comp-"))
            and not _extract_date_and_time(w)[0]
            and len(w.strip()) >= 4
        ]
        if not clean_window:
            continue

        title = clean_window[0]
        context = "\n".join(clean_window)
        if any(bad in context.lower() for bad in ("verlegt auf", "abgesagt", "cancelled")):
            continue

        matched, hits = check_match(context)
        if not matched:
            continue

        found.append({
            "date": date_str,
            "time": time_str,
            "title": title[:160],
            "venue": "Blue Shell",
            "city": "Köln",
            "tags": ", ".join(dict.fromkeys(hits))[:120],
            "source": "blue-shell.de",
            "url": URL,
        })

    return found


def scrape():
    log("\n=== BLUE SHELL KÖLN (blue-shell.de) ===")
    try:
        r = requests.get(URL, headers=HEADERS, timeout=15)
        log(f"  [Blue Shell] HTTP {r.status_code} ({len(r.text)} Bytes)")
        if not r.ok:
            return []
        r.encoding = "utf-8"
    except Exception as e:
        log(f"  [Blue Shell Fehler] {e}")
        return []

    items = _extract_from_raw_html(r.text)

    results = []
    seen = set()
    for ev in items:
        key = (ev["date"], ev["title"].lower())
        if key in seen:
            continue
        seen.add(key)
        log(f"  [Blue Shell] {ev['date']} | {ev['title']} -> TREFFER ({ev['tags']})")
        results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
