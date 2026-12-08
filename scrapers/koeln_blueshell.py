from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import re
import time
from urllib.parse import urljoin
from bs4 import BeautifulSoup
import requests
from common import (
    HEADERS,
    NOW,
    check_match,
    clean_main_text,
    extract_date,
    extract_json_ld_meta,
    extract_time,
    fetch_soup,
    is_valid_event_date,
    log,
)

PROGRAMM_URL = "https://www.blue-shell.de/programm"
SITEMAP_INDEX_URLS = [
    "https://www.blue-shell.de/sitemap.xml",
    "https://www.blue-shell.de/event-pages-sitemap.xml",
]
MAX_WORKERS = 4

MONTHS_MAP = {
    "januar": 1, "january": 1, "jan": 1,
    "februar": 2, "february": 2, "feb": 2,
    "märz": 3, "maerz": 3, "march": 3, "mär": 3, "mrz": 3, "mar": 3,
    "april": 4, "apr": 4,
    "mai": 5, "may": 5,
    "juni": 6, "june": 6, "jun": 6,
    "juli": 7, "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9,
    "oktober": 10, "october": 10, "okt": 10, "oct": 10,
    "november": 11, "nov": 11,
    "dezember": 12, "december": 12, "dez": 12, "dec": 12,
}


def _parse_full_date_string(raw_str):
    if not raw_str:
        return "", "--:--"

    cleaned = re.sub(r"\s+", " ", raw_str).strip()
    date_str = extract_date(cleaned)
    time_str = extract_time(cleaned)

    if not date_str:
        month_pat = "|".join(MONTHS_MAP.keys())
        low = cleaned.lower()
        m1 = re.search(rf"\b(\d{{1,2}})\.?\s+({month_pat})\.?,?\s*(20\d{{2}})?\b", low)
        if m1:
            day = int(m1.group(1))
            month = MONTHS_MAP[m1.group(2)]
            year = int(m1.group(3)) if m1.group(3) else (NOW.year + (1 if month < NOW.month - 1 else 0))
            try:
                date_str = datetime(year, month, day).strftime("%Y-%m-%d")
            except ValueError:
                date_str = ""
        else:
            m2 = re.search(rf"\b({month_pat})\.?\s+(\d{{1,2}}),?\s*(20\d{{2}})?\b", low)
            if m2:
                month = MONTHS_MAP[m2.group(1)]
                day = int(m2.group(2))
                year = int(m2.group(3)) if m2.group(3) else (NOW.year + (1 if month < NOW.month - 1 else 0))
                try:
                    date_str = datetime(year, month, day).strftime("%Y-%m-%d")
                except ValueError:
                    date_str = ""

    return date_str, time_str


def _extract_rescheduled_date(title_text):
    m = re.search(r"verlegt\s+auf\s+(?:den\s+)?([^\)\n]+)", title_text, flags=re.IGNORECASE)
    if not m:
        return ""
    resched_date, _ = _parse_full_date_string(m.group(1))
    return resched_date


def _clean_title(raw_title):
    t = raw_title.replace("\ufffd", "")
    t = re.sub(
        r"\s+(?:Mo|Di|Mi|Do|Fr|Sa|So)\.?\s+\d{1,2}\.\d{1,2}\.\d{2,4}\b.*$",
        "",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"\s+Einlass\s+\d{1,2}(?::\d{2})?\s*Uhr.*$", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+", " ", t).strip(" -–—|")
    return t


def _collect_event_urls(session):
    urls = set()
    xml_queue = list(SITEMAP_INDEX_URLS)
    visited_xml = set()

    while xml_queue:
        sm_url = xml_queue.pop(0)
        if sm_url in visited_xml:
            continue
        visited_xml.add(sm_url)

        try:
            r = session.get(sm_url, headers=HEADERS, timeout=10)
            if r.status_code != 200:
                continue

            for loc in re.findall(r"<loc>(https?://[^<]+)</loc>", r.text, flags=re.IGNORECASE):
                clean = loc.split("#")[0].split("?")[0].rstrip("/")
                if clean.endswith(".xml") and "event" in clean.lower():
                    xml_queue.append(clean)
                elif "blue-shell.de/events/" in clean:
                    slug = clean.split("/events/")[-1]
                    if slug and "/" not in slug:
                        urls.add(clean)
        except Exception:
            continue

    if not urls:
        soup = fetch_soup(PROGRAMM_URL)
        if soup:
            for a in soup.find_all("a", href=True):
                clean = urljoin(PROGRAMM_URL, a["href"]).split("#")[0].split("?")[0].rstrip("/")
                if "blue-shell.de/events/" in clean:
                    slug = clean.split("/events/")[-1]
                    if slug and "/" not in slug:
                        urls.add(clean)

    return sorted(urls)


def _fetch_event_detail(session, url):
    is_target = "this-eternal-decay" in url.lower()
    html_text = ""
    last_status = 0

    for attempt in range(3):
        try:
            r = session.get(url, headers=HEADERS, timeout=8)
            last_status = r.status_code
            if r.status_code == 429:
                time.sleep(1.5 * (attempt + 1))
                continue
            r.raise_for_status()
            r.encoding = "utf-8"
            html_text = r.text
            time.sleep(0.08)
            break
        except Exception:
            time.sleep(0.5)

    if not html_text:
        if is_target:
            log(f"  [DEBUG TED] ABBRUCH: kein HTML geladen (status={last_status})")
        return None

    sub_soup = BeautifulSoup(html_text, "html.parser")
    full_text = clean_main_text(sub_soup)

    ricos_text = "\n".join(
        p.get_text(" ", strip=True)
        for p in sub_soup.find_all(attrs={"data-ricos-paragraph": True})
    )
    meta_text = "\n".join(
        (m.get("content") or "").strip()
        for m in sub_soup.find_all("meta")
        if m.get("content")
    )
    ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)

    h1 = sub_soup.find("h1") or sub_soup.find("h2")
    raw_title = ld_title or (h1.get_text(" ", strip=True) if h1 else "")
    title = _clean_title(raw_title)

    hook_el = sub_soup.find(attrs={"data-hook": "event-full-date"})
    hook_text = hook_el.get_text(" ", strip=True) if hook_el else ""
    hook_date, hook_time = _parse_full_date_string(hook_text)

    resched_date = _extract_rescheduled_date(raw_title) or _extract_rescheduled_date(full_text)
    date = resched_date or hook_date or ld_date or extract_date(full_text)

    searchable = f"{title}\n{ricos_text}\n{full_text}\n{meta_text}"
    matched, hits = check_match(searchable)
    filtered_hits = [h for h in hits if h.lower() != "noise"]

    if is_target:
        log(
            f"  [DEBUG TED] status={last_status} len={len(html_text)} | "
            f"title={title!r} | hook={hook_text!r} -> date={date!r} (valid={is_valid_event_date(date)}) | "
            f"ricos={ricos_text[:150]!r} | hits={filtered_hits}"
        )

    if not title or len(title) < 2:
        return None
    if any(w in raw_title.lower() for w in ("fällt aus", "abgesagt", "cancelled")):
        return None
    if not is_valid_event_date(date):
        return None
    if not matched or not filtered_hits:
        return None

    time_str = hook_time if (hook_time and hook_time != "--:--") else (
        ld_time if (ld_time and ld_time != "--:--") else extract_time(searchable)
    )

    return {
        "date": date,
        "time": time_str,
        "title": title,
        "venue": "Blue Shell",
        "city": "Köln",
        "tags": ", ".join(filtered_hits[:4]),
        "source": "blue-shell.de",
        "_hits_preview": ", ".join(filtered_hits[:3]),
    }


def scrape():
    log(f"\n=== BLUE SHELL KÖLN ({PROGRAMM_URL}) ===")
    results = []

    with requests.Session() as session:
        event_urls = _collect_event_urls(session)
        log(f"Gefundene Event-Seiten (Blue Shell): {len(event_urls)}")
        if not event_urls:
            return []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = [
                executor.submit(_fetch_event_detail, session, url)
                for url in event_urls
            ]
            for future in as_completed(futures):
                item = future.result()
                if item:
                    preview = item.pop("_hits_preview", "")
                    log(f"  [Blue Shell] {item['date']} | {item['title']} -> TREFFER ({preview})")
                    results.append(item)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
