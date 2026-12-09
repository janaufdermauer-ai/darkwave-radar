from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import re
from urllib.parse import quote, urljoin
from bs4 import BeautifulSoup
import requests
from common import (
    HEADERS,
    NOW,
    check_match,
    classify_event_type,
    extract_date,
    extract_time,
    fetch_soup,
    is_valid_event_date,
    log,
)

BASE_URLS = [
    "https://www.sonic-ballroom.de/index.php/konzerte",
    "https://www.sonic-ballroom.de/index.php/parties",
]
MAX_PAGES_PER_SECTION = 10
MAX_WORKERS = 4

MONTHS_DE = {
    "januar": 1, "jan": 1,
    "februar": 2, "feb": 2,
    "märz": 3, "maerz": 3, "mär": 3, "mrz": 3,
    "april": 4, "apr": 4,
    "mai": 5,
    "juni": 6, "jun": 6,
    "juli": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10,
    "november": 11, "nov": 11,
    "dezember": 12, "dez": 12,
}

_MONTH_PAT = "|".join(MONTHS_DE.keys())
_DATE_LINE_RE = re.compile(
    rf"^(?:HEUTE|(?:Mo|Di|Mi|Do|Fr|Sa|So)\w*,?\s*\d{{1,2}}\.\s*(?:{_MONTH_PAT}))\b",
    flags=re.IGNORECASE,
)


def _extract_sonic_date(text):
    d = extract_date(text)
    if d and is_valid_event_date(d):
        return d

    if re.search(r"\bHEUTE\b", text):
        today_str = NOW.strftime("%Y-%m-%d")
        if is_valid_event_date(today_str):
            return today_str

    m = re.search(
        rf"\b(?:(?:Mo|Di|Mi|Do|Fr|Sa|So)\w*,?\s*)?(\d{{1,2}})\.\s+({_MONTH_PAT})\b(?:\s+(20\d{{2}}))?",
        text,
        flags=re.IGNORECASE,
    )
    if not m:
        return ""

    day = int(m.group(1))
    month = MONTHS_DE[m.group(2).lower()]
    if m.group(3):
        year = int(m.group(3))
    else:
        year = NOW.year
        if month < NOW.month - 2:
            year += 1

    try:
        candidate = datetime(year, month, day).strftime("%Y-%m-%d")
        return candidate if is_valid_event_date(candidate) else ""
    except ValueError:
        return ""


def _extract_sonic_time(text):
    t = extract_time(text)
    if t and t != "--:--":
        return t

    m = re.search(
        r"(?:Beginn|Einlass)\s*:?\s*(\d{1,2})(?:[.:](\d{2}))?\s*(?:h|uhr)?",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2)) if m.group(2) else 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return f"{hour:02d}:{minute:02d}"

    return "--:--"


def _clean_title(raw_title):
    t = raw_title.replace("\ufffd", "")
    t = re.sub(
        rf"^(?:HEUTE|(?:Mo|Di|Mi|Do|Fr|Sa|So)\w*,?\s*\d{{1,2}}\.\s*(?:{_MONTH_PAT}))\s*[-–—:|]?\s*",
        "",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"\s+", " ", t).strip(" -–—|:")
    return t


def _collect_pagination_urls(soup, base_url):
    pages = [base_url]
    pag_containers = soup.find_all(["ul", "div", "nav"], class_=re.compile(r"paginat", re.I))
    search_roots = pag_containers if pag_containers else [soup]

    for root in search_roots:
        for a in root.find_all("a", href=True):
            href = a["href"].strip()
            if not href or href.startswith("#") or href.lower().startswith("javascript"):
                continue
            full = urljoin(base_url, href).split("#")[0]
            if full.startswith(base_url) and full != base_url and full not in pages:
                pages.append(full)

    return pages[:MAX_PAGES_PER_SECTION]


def _parse_sonic_soup(soup, page_url):
    events = []
    seen = set()

    root = soup.find(["main", "section"]) or soup.body or soup
    raw_lines = [
        " ".join(line.split())
        for line in root.get_text("\n", strip=True).splitlines()
        if " ".join(line.split())
    ]

    blocks = []
    current = []
    for line in raw_lines:
        if _DATE_LINE_RE.match(line):
            if current:
                blocks.append(current)
            current = [line]
        elif current:
            if re.match(r"^(?:←\s*Zurück|Sonic Ballroom\s*\||Impressum\b)", line, re.I):
                blocks.append(current)
                current = []
                break
            current.append(line)
    if current:
        blocks.append(current)

    for lines in blocks:
        header_line = lines[0]
        date = _extract_sonic_date(header_line)
        if not date:
            continue

        title = _clean_title(header_line)
        body_lines = lines[1:]

        if not title or len(title) < 2:
            for ln in body_lines:
                cleaned_ln = _clean_title(ln)
                if (
                    cleaned_ln
                    and len(cleaned_ln) >= 3
                    and not _extract_sonic_date(cleaned_ln)
                    and not re.match(r"^(?:einlass|beginn|eintritt|links|#)\b", cleaned_ln, re.I)
                ):
                    title = cleaned_ln[:140]
                    break

        if not title or len(title) < 2:
            continue

        if any(w in title.lower() for w in ("fällt aus", "abgesagt", "cancelled")):
            continue

        block_text = "\n".join(lines)
        matched, hits = check_match(block_text, title=title)
        if not matched:
            continue

        filtered_hits = [h for h in hits if h.lower() != "noise"]
        if not filtered_hits:
            continue

        key = (date, title.lower())
        if key in seen:
            continue
        seen.add(key)

        time_str = _extract_sonic_time(block_text)
        ev_type = "party" if "/parties" in page_url else classify_event_type(
            title, text=block_text, tags=filtered_hits, source="sonic-ballroom.de"
        )
        anchor_text = title.split("[")[0].split("/")[0].strip() or title
        event_url = f"{page_url}#:~:text={quote(anchor_text[:70])}"

        events.append({
            "date": date,
            "time": time_str,
            "title": title,
            "venue": "Sonic Ballroom",
            "city": "Köln",
            "type": ev_type,
            "tags": ", ".join(filtered_hits[:4]),
            "source": "sonic-ballroom.de",
            "url": event_url,
        })

    return events


def _fetch_page(session, url):
    try:
        r = session.get(url, headers=HEADERS, timeout=10)
        r.raise_for_status()
        r.encoding = "utf-8"
        return url, BeautifulSoup(r.text, "html.parser")
    except Exception:
        return url, fetch_soup(url, timeout=10)


def scrape():
    log("\n=== SONIC BALLROOM KÖLN ===")
    results = []
    seen = set()

    with requests.Session() as session:
        page_urls = []
        for base in BASE_URLS:
            _, first_soup = _fetch_page(session, base)
            if not first_soup:
                continue
            for p_url in _collect_pagination_urls(first_soup, base):
                if p_url not in page_urls:
                    page_urls.append(p_url)

        if not page_urls:
            return []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = [executor.submit(_fetch_page, session, u) for u in page_urls]
            for fut in as_completed(futures):
                page_url, soup = fut.result()
                if not soup:
                    continue
                for item in _parse_sonic_soup(soup, page_url):
                    key = (item["date"], item["title"].lower())
                    if key not in seen:
                        seen.add(key)
                        log(f"  [Sonic Ballroom] {item['date']} | {item['title']} -> TREFFER ({item['tags']})")
                        results.append(item)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
