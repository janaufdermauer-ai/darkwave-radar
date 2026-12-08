from concurrent.futures import ThreadPoolExecutor, as_completed
import re
import requests
from bs4 import BeautifulSoup
from common import (
    HEADERS,
    check_match,
    extract_time,
    is_valid_event_date,
    log,
)

BASE_URL = "https://carlswerk-victoria.com"
SITEMAP_URL = f"{BASE_URL}/sitemap.xml"
MAX_WORKERS = 6

_EVENT_URL_RE = re.compile(
    r"https?://(?:www\.)?carlswerk-victoria\.com/event/(202[5-9]-\d{2}-\d{2})-[a-z0-9\-_]+",
    re.I,
)


def _collect_event_urls_from_sitemap():
    try:
        r = requests.get(SITEMAP_URL, headers=HEADERS, timeout=12)
        r.raise_for_status()
    except Exception as e:
        log(f"  [Carlswerk Sitemap-Fehler] {e}")
        return []

    found = []
    seen = set()
    for m in _EVENT_URL_RE.finditer(r.text):
        url = m.group(0).rstrip("/")
        date_str = m.group(1)
        if not is_valid_event_date(date_str):
            continue
        if url not in seen:
            seen.add(url)
            found.append((url, date_str))
    return found


def _parse_event_meta(url, date_str):
    # Social-Crawler-UA sorgt bei SSR-Meta-Cloud-Functions zuverlässig für volle OG-/Meta-Tags
    meta_headers = {
        **HEADERS,
        "User-Agent": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    }
    try:
        r = requests.get(url, headers=meta_headers, timeout=10)
        r.raise_for_status()
        r.encoding = "utf-8"
    except Exception:
        return None

    soup = BeautifulSoup(r.text, "html.parser")

    def _meta(attr_name, attr_val):
        tag = soup.find("meta", attrs={attr_name: attr_val})
        return " ".join((tag.get("content") or "").split()) if tag else ""

    og_title = _meta("property", "og:title")
    og_desc = _meta("property", "og:description")
    meta_desc = _meta("name", "description")
    page_title = " ".join(soup.title.get_text(" ", strip=True).split()) if soup.title else ""

    raw_title = og_title or page_title
    # Seitensuffix wie " – Carlswerk Victoria" / " | Club Volta" abschneiden
    title = re.split(r"\s+[–\-|]\s+(?:Carlswerk|Club Volta)", raw_title, maxsplit=1, flags=re.I)[0].strip()
    if not title or "carlswerk victoria & club volta" in title.lower():
        # Fallback: Slug aus der URL lesbar machen
        slug = url.rsplit("/", 1)[-1][11:]
        title = slug.replace("-", " ").title()

    if any(w in title.lower() for w in ("abgesagt", "fällt aus", "cancelled", "verlegt")):
        return None

    full_meta = "\n".join(part for part in (title, page_title, og_desc, meta_desc) if part)
    matched, hits = check_match(full_meta)
    if not matched:
        return None

    venue = "Club Volta" if "club volta" in full_meta.lower() else "Carlswerk Victoria"
    time_str = extract_time(full_meta)
    tags_str = ", ".join(dict.fromkeys(hits))[:120]

    return {
        "date": date_str,
        "time": time_str,
        "title": title[:160],
        "venue": venue,
        "city": "Köln",
        "tags": tags_str,
        "source": "carlswerk-victoria.com",
    }


def scrape():
    log(f"\n=== CARLSWERK VICTORIA & CLUB VOLTA ({SITEMAP_URL}) ===")
    entries = _collect_event_urls_from_sitemap()
    if not entries:
        log("  [Carlswerk] Keine kommenden Event-URLs in der Sitemap gefunden.")
        return []

    log(f"  [Carlswerk] {len(entries)} kommende Events in Sitemap gefunden, prüfe Meta-Tags...")
    results = []
    seen = set()

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = [ex.submit(_parse_event_meta, u, d) for u, d in entries]
        for fut in as_completed(futures):
            ev = fut.result()
            if not ev:
                continue
            key = (ev["date"], ev["title"].lower())
            if key in seen:
                continue
            seen.add(key)
            log(f"  [Carlswerk] {ev['date']} | {ev['title']} ({ev['venue']}) -> TREFFER ({ev['tags']})")
            results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
