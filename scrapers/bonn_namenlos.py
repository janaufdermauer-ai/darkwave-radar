import re
import time
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from common import (
    TODAY, log, clean_main_text,
    extract_date, extract_time, extract_json_ld_meta, check_match
)

URL = "https://www.regioactive.de/location/bonn/namenlos-lJmncPFdnK"


def fetch_rendered_html(page, url):
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(1500)
        status = resp.status if resp else 0
        html = page.content()
        if status == 200 and len(html) > 1000:
            return html
        log(f"  [Warnung] Browser-Status {status} bei {url}")
    except Exception as e:
        log(f"  [Fehler] Browser-Abruf bei {url}: {e}")
    return ""


def scrape():
    log(f"\n=== NAMENLOS / REGIOACTIVE ({URL}) ===")
    results = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            locale="de-DE",
            viewport={"width": 1280, "height": 800},
        )
        page = context.new_page()

        raw = fetch_rendered_html(page, URL)
        if not raw:
            browser.close()
            return []

        soup = BeautifulSoup(raw, "html.parser")
        for tag in soup(["nav", "header", "footer"]):
            tag.decompose()

        event_links = []
        seen_urls = set()

        for a in soup.find_all("a", href=True):
            full_url = urljoin(URL, a["href"]).split("#")[0].split("?")[0]
            if "regioactive.de/" not in full_url:
                continue
            if not any(seg in full_url for seg in ("/konzert/", "/party/", "/veranstaltung/", "/event/")):
                continue
            if full_url in seen_urls:
                continue
            seen_urls.add(full_url)

            parent = a.find_parent(["article", "li", "div", "tr"]) or a
            snippet = " ".join(parent.get_text(" ", strip=True).split())[:350]
            event_links.append((full_url, snippet))

        log(f"Gefundene Event-Unterseiten: {len(event_links)}")

        for url, snippet in event_links:
            sub_raw = fetch_rendered_html(page, url)
            if not sub_raw:
                continue

            sub_soup = BeautifulSoup(sub_raw, "html.parser")
            full_text = clean_main_text(sub_soup)
            ld_title, ld_date, ld_time = extract_json_ld_meta(sub_soup)
            h1 = sub_soup.find("h1") or sub_soup.find("h2")
            title = ld_title or (h1.get_text(" ", strip=True) if h1 else "")
            title = re.sub(r"\s+", " ", title).strip()
            if not title:
                continue

            date = ld_date or extract_date(url) or extract_date(snippet) or extract_date(full_text)
            time_str = ld_time or extract_time(snippet) or extract_time(full_text)
            matched, hits = check_match(f"{title}\n{snippet}\n{full_text}")

            if not matched:
                log(f"  [Namenlos] {date or '????-??-??'} | {title} -> übersprungen")
                continue
            if date and date < TODAY:
                continue

            display_date = date or "????-??-??"
            log(f"  [Namenlos] {display_date} | {title} -> TREFFER ({', '.join(hits[:3])})")
            results.append({
                "date": display_date,
                "time": time_str,
                "title": title,
                "venue": "Namenlos",
                "city": "Bonn",
                "tags": ", ".join(hits[:4]),
                "source": "Regioactive",
            })
            time.sleep(0.3)

        browser.close()

    return results
