import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from common import (
    STRICT_BLACKLIST,
    check_match,
    extract_date,
    extract_time,
    fetch_html,
    is_valid_event_date,
    log,
)

URLS = [
    ("https://www.bumannundsohn.de/live", False),
    ("https://www.bumannundsohn.de/programm?category=Party", True),
]

_TIME_24_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_PARTY_KEYWORDS = ("party", "dj", "clubnacht", "disco", "rave", "aftershow")


def _extract_time_24hr(article):
    t_el = article.select_one(".event-time-24hr-start") or article.select_one(".event-time-24hr")
    if t_el:
        m = _TIME_24_RE.search(t_el.get_text(" ", strip=True))
        if m:
            return f"{int(m.group(1)):02d}:{m.group(2)}"
    return extract_time(article.get_text(" ", strip=True))


def _parse_article(article, base_url, is_party_page):
    link_el = article.select_one("h1.eventlist-title a[href]") or article.select_one("a.eventlist-title-link[href]")
    title = " ".join(link_el.get_text(" ", strip=True).split()) if link_el else ""
    href = link_el["href"].strip() if link_el and link_el.has_attr("href") else ""

    if not title or href.rstrip("/").endswith("/review"):
        return None
    if "eventlist-event--multiday" in article.get("class", []) and not is_party_page:
        return None

    ev_url = urljoin(base_url, href) if href else base_url

    dt_el = article.select_one("time.event-date[datetime]")
    date_str = (dt_el.get("datetime") or "").strip()[:10] if dt_el else ""
    if not is_valid_event_date(date_str):
        date_str = extract_date(article.get_text(" ", strip=True))
    if not is_valid_event_date(date_str):
        return None

    time_str = _extract_time_24hr(article)

    cats = [
        " ".join(a.get_text(" ", strip=True).split())
        for a in article.select(".eventlist-cats a")
    ]
    excerpt_el = article.select_one(".eventlist-excerpt")
    excerpt = " ".join(excerpt_el.get_text(" ", strip=True).split()) if excerpt_el else ""

    blob = "\n".join(x for x in (title, ", ".join(cats), excerpt) if x)
    low_blob = blob.lower()

    if any(w in low_blob for w in ("abgesagt", "cancelled", "verlegt auf", "sold-out", "sold out")):
        return None
    if any(bad in low_blob for bad in STRICT_BLACKLIST):
        return None

    matched, hits = check_match(blob, title=title)
    if not matched:
        return None

    tags_list = list(dict.fromkeys(hits))
    for c in cats:
        c_low = c.lower()
        if c_low not in ("event", "karneval") and c_low not in [t.lower() for t in tags_list]:
            tags_list.append(c_low)

    is_party = is_party_page or any(w in low_blob for w in _PARTY_KEYWORDS)
    if is_party and "party" not in [t.lower() for t in tags_list]:
        tags_list.append("party")

    entry = {
        "date": date_str,
        "time": time_str,
        "title": title[:160],
        "venue": "Bumann & Sohn",
        "city": "Köln",
        "tags": ", ".join(tags_list)[:120],
        "source": "bumannundsohn.de",
        "url": ev_url,
    }
    if is_party:
        entry["type"] = "PARTY"
    return entry


def scrape():
    log("\n=== BUMANN & SOHN KÖLN (bumannundsohn.de) ===")
    results = []
    seen = set()

    for url, is_party_page in URLS:
        try:
            html = fetch_html(url)
        except Exception as e:
            log(f"  [Bumann & Sohn Fehler] {url}: {e}")
            continue

        soup = BeautifulSoup(html, "html.parser")
        upcoming = soup.select(".eventlist--upcoming article.eventlist-event")
        log(f"  [Bumann & Sohn] {len(upcoming)} Upcoming-Events geladen ({url}).")

        for article in upcoming:
            entry = _parse_article(article, url, is_party_page)
            if not entry:
                continue
            key = (entry["date"], entry["title"].lower())
            if key in seen:
                continue
            seen.add(key)
            log(f"  [Bumann & Sohn] {entry['date']} | {entry['title']} -> TREFFER ({entry['tags']})")
            results.append(entry)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
