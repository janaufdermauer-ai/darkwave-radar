from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin
import requests
from common import (
    HEADERS,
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

    for el in soup.find_all(["a", "div", "article", "li"]):
        raw_href = el.get("href") or el.get("data-href") or el.get("data-url") or ""
        if not raw_href or raw_href.startswith(("#", "mailto:", "tel:")):
            continue

        full = urljoin(BASE_URL, raw_href.strip()).split("#")[0].split("?")[0]
        if not full.startswith(BASE_URL):
            continue

        path = full[len(BASE_URL):].rstrip("/").lower()
        if not path.startswith("/events/"):
            continue
        if any(ext in path for ext in (".jpg", ".jpeg", ".png", ".webp", ".pdf", ".ics")):
            continue

        if full not in seen:
            seen.add(full)
            links.append(full)

    # Backup über WP-API, falls /programm Links per JS rendert
    if not links:
        for api_path in ("/wp-json/wp/v2/event", "/wp-json/wp/v2/events", "/wp-json/wp/v2/posts"):
            try:
                r = requests.get(f"{BASE_URL}{api_path}?per_page=100", headers=HEADERS, timeout=8)
                if r.ok and "application/json" in r.headers.get("content-type", ""):
                    items = r.json()
                    if isinstance(items, list):
                        for item in items:
                            link = str(item.get("link", "")).strip()
                            if link and "/events/" in link and link not in seen:
                                seen.add(link)
                                links.append(link)
                        if links:
                            break
            except Exception:
                continue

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

    h1 = soup.find("h1")
    title = json_title or (" ".join(h1.get_text(" ", strip=True).split()) if h1 else "")
    if not title:
        for line in main_text.splitlines():
            if len(line) >= 3 and not extract_date(line):
                title = line
                break

    if not title or any(w in title.lower() for w in ("abgesagt", "fällt aus", "cancelled", "verlegt")):
        return None

    # Explizite Genre-/Meta-Labels (<span class="label-meta ...">) bevorzugt mit auswerten
    meta_labels = [
        " ".join(sp.get_text(" ", strip=True).split())
        for sp in soup.select("span.label-meta")
    ]
    meta_text = "\n".join(m for m in meta_labels if m)

    searchable = f"{title}\n{meta_text}\n{main_text}"
    matched, hits = check_match(searchable)
    if not matched:
        return None

    time_str = json_time if (json_time and json_time != "--:--") else extract_time(main_text)
    venue = "Yard Club (Kantine)" if "yard club" in f"{meta_text}\n{main_text}".lower() else "Die Kantine"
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
        log("  [Kantine] Keine /events/-Links gefunden.")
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
