from concurrent.futures import ThreadPoolExecutor, as_completed
import re
from urllib.parse import urljoin
from common import (
    check_match,
    clean_main_text,
    extract_date,
    extract_json_ld_meta,
    extract_time,
    fetch_soup,
    is_valid_event_date,
    log,
)

BASE_URL = "https://kantine.com"
PROGRAMM_URL = "https://kantine.com/programm"
MAX_WORKERS = 5


def _collect_event_links(soup):
    links = []
    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "/events/" not in href:
            continue
        full = urljoin(BASE_URL, href).split("#")[0].split("?")[0].rstrip("/")
        if full.endswith("/events"):
            continue
        if full not in seen:
            seen.add(full)
            links.append(full)
    return links


def _parse_event_detail(url):
    soup = fetch_soup(url, timeout=10)
    if not soup:
        return None

    json_title, json_date, json_time = extract_json_ld_meta(soup)
    main_text = clean_main_text(soup)

    date_str = json_date if is_valid_event_date(json_date) else extract_date(main_text)
    if not is_valid_event_date(date_str):
        return None

    h1 = soup.find(["h1", "h3"])
    title = json_title or (" ".join(h1.get_text(" ", strip=True).split()) if h1 else "")
    if not title or any(w in title.lower() for w in ("abgesagt", "fällt aus", "cancelled", "verlegt")):
        return None

    # "Beginn:" bevorzugen, sonst "Einlass:", sonst extract_time
    m_beginn = re.search(r"beginn:\s*([01]?\d|2[0-3]):([0-5]\d)", main_text, re.I)
    m_einlass = re.search(r"einlass:\s*([01]?\d|2[0-3]):([0-5]\d)", main_text, re.I)
    if m_beginn:
        time_str = f"{int(m_beginn.group(1)):02d}:{m_beginn.group(2)}"
    elif json_time and json_time != "--:--":
        time_str = json_time
    elif m_einlass:
        time_str = f"{int(m_einlass.group(1)):02d}:{m_einlass.group(2)}"
    else:
        time_str = extract_time(main_text)

    matched, hits = check_match(f"{title}\n{main_text}")
    if not matched:
        return None

    venue = "Yard Club (Kantine)" if "yard club" in main_text.lower() else "Die Kantine"
    tags_str = ", ".join(dict.fromkeys(hits))[:120]

    return {
        "date": date_str,
        "time": time_str,
        "title": title[:160],
        "venue": venue,
        "city": "Köln",
        "tags": tags_str,
        "source": "kantine.com",
    }


def scrape():
    log(f"\n=== KANTINE / YARD CLUB KÖLN ({PROGRAMM_URL}) ===")
    soup = fetch_soup(PROGRAMM_URL, timeout=12)
    if not soup:
        return []

    links = _collect_event_links(soup)
    if not links:
        log("  [Kantine] Keine /events/-Links im statischen HTML gefunden.")
        return []

    results = []
    seen = set()

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = [ex.submit(_parse_event_detail, u) for u in links]
        for fut in as_completed(futures):
            ev = fut.result()
            if not ev:
                continue
            key = (ev["date"], ev["title"].lower())
            if key in seen:
                continue
            seen.add(key)
            log(f"  [Kantine] {ev['date']} | {ev['title']} ({ev['venue']}) -> TREFFER ({ev['tags']})")
            results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
