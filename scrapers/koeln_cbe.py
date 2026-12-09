import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin
from common import (
    STRICT_BLACKLIST,
    check_match,
    classify_event_type,
    extract_date,
    fetch_soup,
    is_valid_event_date,
    log,
)

BASE_URL = "https://www.clubbahnhofehrenfeld.de"
EVENTS_URL = f"{BASE_URL}/events"

_VENUE_MAP = {
    "cbe": "Club Bahnhof Ehrenfeld",
    "club bahnhof ehrenfeld": "Club Bahnhof Ehrenfeld",
    "yuca": "YUCA",
}


def _parse_date_and_venue(meta_text):
    clean = " ".join(str(meta_text or "").split())
    date_str = extract_date(clean)

    venue = "Club Bahnhof Ehrenfeld"
    if " - " in clean:
        _, right = clean.split(" - ", 1)
        v_low = right.strip().lower()
        if v_low in _VENUE_MAP:
            venue = _VENUE_MAP[v_low]
        elif v_low and v_low != "null":
            venue = right.strip()

    return date_str, venue


def _collect_overview_cards(soup):
    cards = []
    seen_urls = set()

    for article in soup.select("main article"):
        parent_link = article.find_parent("a", href=re.compile(r"^/events/"))
        inner_link = article.find("a", href=re.compile(r"^/events/"))
        link_el = parent_link or inner_link
        href = link_el.get("href", "").strip() if link_el else ""
        full_url = urljoin(BASE_URL, href) if href else EVENTS_URL

        if full_url in seen_urls:
            continue
        seen_urls.add(full_url)

        title_el = article.select_one(".content h2.title") or article.select_one(".content h2")
        title = " ".join(title_el.get_text(" ", strip=True).split()) if title_el else ""
        if not title:
            continue

        tag_nodes = [
            " ".join(el.get_text(" ", strip=True).split())
            for el in article.select(".content .tags > div, .content .tags > span")
            if " ".join(el.get_text(" ", strip=True).split())
        ]

        meta_str = tag_nodes[0] if tag_nodes else ""
        site_category = tag_nodes[1] if len(tag_nodes) > 1 else ""
        status_badges = " ".join(tag_nodes[2:]).lower()

        if site_category.lower() in ("abgesagt", "cancelled"):
            continue
        if any(w in status_badges for w in ("abgesagt", "cancelled", "fällt aus")):
            continue

        date_str, venue = _parse_date_and_venue(meta_str)
        if not is_valid_event_date(date_str):
            continue

        cards.append({
            "date": date_str,
            "title": title,
            "venue": venue,
            "site_category": site_category,
            "url": full_url,
        })

    return cards


def _fetch_detail_text(url):
    if not url or url == EVENTS_URL:
        return ""
    detail_soup = fetch_soup(url, timeout=8)
    if not detail_soup:
        return ""
    main_el = detail_soup.find("main") or detail_soup.body or detail_soup
    return "\n".join(line.strip() for line in main_el.get_text("\n").splitlines() if line.strip())


def scrape():
    log("\n=== CLUB BAHNHOF EHRENFELD (clubbahnhofehrenfeld.de) ===")
    soup = fetch_soup(EVENTS_URL, timeout=12)
    if not soup:
        return []

    cards = _collect_overview_cards(soup)
    log(f"  [CBE] {len(cards)} zukünftige Event-Kacheln gefunden.")

    # 1. Vorfiltern & direkte Titel-Matches sofort mitnehmen
    direct_matches = {}
    need_detail = []
    seen = set()

    for idx, card in enumerate(cards):
        title = card["title"]
        date_str = card["date"]
        site_cat = card["site_category"].lower()

        key = (date_str, title.lower())
        if key in seen:
            continue
        seen.add(key)

        if any(b in title.lower() for b in STRICT_BLACKLIST):
            continue

        # Culture Events (Talks, Lesungen, Samba-Runden) direkt überspringen
        if site_cat == "culture event":
            continue

        matched, hits = check_match(title, title=title, use_artist_lookup=False)
        if matched:
            direct_matches[idx] = (hits, "")
        else:
            need_detail.append((idx, card))

    # 2. Detailseiten für die verbleibenden Kandidaten parallel (8 Threads) laden
    detail_texts = {}
    if need_detail:
        with ThreadPoolExecutor(max_workers=8) as pool:
            future_map = {
                pool.submit(_fetch_detail_text, card["url"]): idx
                for idx, card in need_detail
            }
            for fut in as_completed(future_map):
                idx = future_map[fut]
                try:
                    detail_texts[idx] = fut.result()
                except Exception:
                    detail_texts[idx] = ""

    # 3. Auswerten
    results = []
    for idx, card in enumerate(cards):
        title = card["title"]
        date_str = card["date"]
        url = card["url"]
        site_cat = card["site_category"]

        if idx in direct_matches:
            hits, detail_text = direct_matches[idx]
        elif idx in detail_texts:
            detail_text = detail_texts[idx]
            low_detail = detail_text.lower()
            if any(b in low_detail for b in STRICT_BLACKLIST):
                continue
            if any(w in low_detail for w in ("abgesagt", "fällt aus", "cancelled")):
                continue

            blob = f"{title}\n{detail_text}".strip()
            matched, hits = check_match(blob, title=title, use_artist_lookup=True)
            if not matched:
                continue
        else:
            continue

        tags_list = list(dict.fromkeys(hits))
        if site_cat.lower() == "party" and "party" not in [t.lower() for t in tags_list]:
            tags_list.append("party")

        ev_type = "party" if site_cat.lower() == "party" else classify_event_type(
            title,
            text=detail_text,
            tags=tags_list,
            source="clubbahnhofehrenfeld.de",
        )

        tags_str = ", ".join(tags_list)[:120]
        log(f"  [CBE] {date_str} | {title} ({card['venue']}) -> TREFFER ({tags_str})")

        results.append({
            "date": date_str,
            "time": "--:--",
            "title": title[:160],
            "venue": card["venue"],
            "city": "Köln",
            "type": ev_type,
            "tags": tags_str,
            "source": "clubbahnhofehrenfeld.de",
            "url": url,
        })

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
