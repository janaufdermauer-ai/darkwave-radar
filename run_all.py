import sys
from common import log, save_events_json
from scrapers import (
    bonn_kult41,
    bonn_namenlos,
    bonn_rpz,
    bonn_alte_vhs,
    bonn_bla,
    bonn_darkparty,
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
    festivals,
)

# Leer lassen [] für ALLE Venues.
# Für isolierte Tests z. B. ["mtc"], [festivals] oder [koeln_livemusichall, koeln_gebaeude9] eintragen
ONLY_VENUES = [koeln_gebaeude9,koeln_blueshell]

SCRAPERS = [
    bonn_kult41.scrape,
    bonn_namenlos.scrape,
    bonn_rpz.scrape,
    bonn_alte_vhs.scrape,
    bonn_bla.scrape,
    bonn_darkparty.scrape,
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
    festivals.scrape,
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


def main():
    active_scrapers = _select_scrapers()
    if not active_scrapers:
        log("\nKein passender Scraper für den Filter gefunden – Abbruch.")
        return

    all_events = []
    for scrape_fn in active_scrapers:
        all_events.extend(scrape_fn())

    if not all_events:
        log("\n0 Treffer – events.json bleibt unverändert.")
        return

    saved = save_events_json(all_events, "events.json")
    log(f"\nFertig! {len(saved)} Events in events.json gespeichert.")


if __name__ == "__main__":
    main()
