import sys
import time
from common import log, save_events_json
from scrapers import (
    bonn_kult41,
    bonn_namenlos,
    bonn_rpz,
    bonn_alte_vhs,
    konzertsuche,
    koeln_blueshell,
    koeln_em_druegge_pitter,
    koeln_carlswerk,
    koeln_gebaeude9,
    koeln_asimmetric,
    koeln_sonicballroom,
    rhine_askapunk,
    koeln_tsunami_club,
    koeln_livemusichall,
    koeln_mtc,
    koeln_cbe,
    koeln_helios37,
    koeln_bumann,
    koeln_stollwerck,
    koeln_garagen,
)

# Leer lassen [] für ALLE Venues.
# Für isolierte Tests z. B. ["mtc"], [festivals] oder [koeln_livemusichall, koeln_gebaeude9] eintragen
ONLY_VENUES = []

SCRAPERS = [
    bonn_kult41.scrape,
    bonn_namenlos.scrape,
    bonn_rpz.scrape,
    bonn_alte_vhs.scrape,
    koeln_blueshell.scrape,
    koeln_gebaeude9.scrape,
    koeln_tsunami_club.scrape,
    koeln_sonicballroom.scrape,
    koeln_asimmetric.scrape,
    rhine_askapunk.scrape,
    konzertsuche.scrape,
    koeln_em_druegge_pitter.scrape,
    koeln_carlswerk.scrape,
    koeln_livemusichall.scrape,
    koeln_mtc.scrape,
    koeln_cbe.scrape,
    koeln_helios37.scrape,
    koeln_bumann.scrape,
    koeln_stollwerck.scrape,
    koeln_garagen.scrape,
]


def _normalize_filter(item):
    if isinstance(item, str):
        return item.strip().lower()
    if hasattr(item, "__name__") and hasattr(item, "__file__"):  # Modul wie koeln_mtc
        return item.__name__.lower()
    if hasattr(item, "__module__"):  # Funktion wie koeln_mtc.scrape
        return item.__module__.lower()
    return ""


def _select_scrapers():
    cli_filters = [arg.strip().lower() for arg in sys.argv[1:] if arg.strip()]
    raw_filters = cli_filters if cli_filters else ONLY_VENUES
    filters = [f for f in (_normalize_filter(v) for v in raw_filters) if f]

    if not filters:
        return SCRAPERS

    selected = [
        fn for fn in SCRAPERS
        if any(f in fn.__module__.lower() for f in filters)
    ]
    log(f"Isolierter Testmodus aktiv ({', '.join(filters)}) -> {[fn.__module__ for fn in selected]}")
    return selected


def _scraper_label(scrape_fn):
    mod = getattr(scrape_fn, "__module__", "") or getattr(scrape_fn, "__name__", "scraper")
    return mod.split(".")[-1]


def main():
    active_scrapers = _select_scrapers()
    if not active_scrapers:
        log("\nKein passender Scraper für den Filter gefunden – Abbruch.")
        return

    all_events = []
    timings = []
    run_start = time.perf_counter()

    for scrape_fn in active_scrapers:
        name = _scraper_label(scrape_fn)
        t0 = time.perf_counter()
        try:
            events = scrape_fn() or []
            elapsed = time.perf_counter() - t0
            all_events.extend(events)
            timings.append((name, elapsed, len(events), "OK"))
            log(f"  -> [{name}] fertig in {elapsed:.2f}s ({len(events)} Events)")
        except Exception as exc:
            elapsed = time.perf_counter() - t0
            timings.append((name, elapsed, 0, f"FEHLER: {exc}"))
            log(f"  -> [{name}] abgebrochen nach {elapsed:.2f}s ({exc})")

    total_elapsed = time.perf_counter() - run_start

    log("\n=== LAUFZEIT-ÜBERSICHT (langsamste zuerst) ===")
    for name, elapsed, count, status in sorted(timings, key=lambda item: item[1], reverse=True):
        log(f"  {name:<24} | {elapsed:6.2f}s | {count:3d} Events | {status}")
    log(f"  {'GESAMT':<24} | {total_elapsed:6.2f}s | {len(all_events):3d} Events")

    if not all_events:
        log("\n0 Treffer – events.json bleibt unverändert.")
        return

    saved = save_events_json(all_events, "events.json")
    log(f"\nFertig! {len(saved)} Events in events.json gespeichert.")


if __name__ == "__main__":
    main()
