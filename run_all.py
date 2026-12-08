from common import log, save_events_json
from scrapers import bonn_kult41, bonn_namenlos, koeln_regioactive

SCRAPERS = [
    bonn_kult41.scrape,
    bonn_namenlos.scrape,
    koeln_regioactive.scrape,
]


def main():
    all_events = []
    for scrape_fn in SCRAPERS:
        all_events.extend(scrape_fn())

    if not all_events:
        log("\n0 Treffer – events.json bleibt unverändert.")
        return

    saved = save_events_json(all_events, "events.json")
    log(f"\nFertig! {len(saved)} Events (Bonn & Köln) in events.json gespeichert.")


if __name__ == "__main__":
    main()
