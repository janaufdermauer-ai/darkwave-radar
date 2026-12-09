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
    koeln_mtc.py,
)

# Für den isolierten Blue-Shell-Test auf True lassen – danach wieder auf False setzen!
ONLY_BLUESHELL = False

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
]


def main():
    active_scrapers = [koeln_blueshell.scrape] if ONLY_BLUESHELL else SCRAPERS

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
