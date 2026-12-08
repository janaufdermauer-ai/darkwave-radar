def scrape():
    log("\n=== KONZERTSUCHE.DE (Köln Venues) ===")
    cache = _load_cache()
    per_venue = []
    seen_urls = set()

    for page_url, venue_name, city_name in TARGETS:
        soup = _polite_get_soup(page_url, timeout=12)
        if not soup:
            continue
        venue_items = []
        for k_url, preview in _collect_konzert_candidates(soup):
            if k_url in seen_urls:
                continue
            seen_urls.add(k_url)
            if _is_obviously_irrelevant(preview, k_url):
                continue
            venue_items.append((k_url, preview, venue_name, city_name))
        per_venue.append(venue_items)

    # Round-Robin: abwechselnd aus jeder Venue nehmen (Kantine, Yard Club, Stadtgarten, CBE...)
    all_targets = []
    max_len = max((len(v) for v in per_venue), default=0)
    for i in range(max_len):
        for v in per_venue:
            if i < len(v):
                all_targets.append(v[i])

    if not all_targets:
        log("  [Konzertsuche] Keine /konzert/-Links gefunden.")
        return []

    results = []
    seen = set()
    to_fetch = []

    for k_url, preview, venue_name, city_name in all_targets:
        cached = cache.get(k_url)
        if cached:
            ev = cached.get("event")
            if ev and is_valid_event_date(ev.get("date", "")):
                key = (ev["date"], ev["title"].lower())
                if key not in seen:
                    seen.add(key)
                    results.append(ev)
            continue
        to_fetch.append((k_url, preview, venue_name, city_name))

    # Potenzielle Whitelist-/Keyword-Treffer aus dem Linktitel zuerst prüfen
    to_fetch.sort(key=lambda item: 0 if check_match(item[1])[0] else 1)

    batch = to_fetch[:MAX_NEW_PER_RUN]
    log(
        f"  [Konzertsuche] {len(all_targets)} Links | {len(results)} aus Cache | "
        f"prüfe {len(batch)} von {len(to_fetch)} neuen..."
    )

    consecutive_errors = 0
    for k_url, preview, venue_name, city_name in batch:
        ev = _parse_konzert_detail(k_url, preview, venue_name, city_name)
        if ev == "ERROR":
            consecutive_errors += 1
            if consecutive_errors >= 3:
                log("  [Konzertsuche] Mehrfach 429 – beende Batch sauber, Rest folgt im nächsten Lauf.")
                break
            continue

        consecutive_errors = 0
        cache[k_url] = {"ts": time.time(), "event": ev}
        _save_cache(cache)

        if not ev:
            continue

        key = (ev["date"], ev["title"].lower())
        if key in seen:
            continue
        seen.add(key)
        log(f"  [Konzertsuche] {ev['date']} | {ev['title']} ({ev['venue']}) -> TREFFER ({ev['tags']})")
        results.append(ev)

    results.sort(key=lambda x: (x["date"], x["time"]))
    return results
