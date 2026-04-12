"""
Scrape property listings from repossessedhousesforsale.com and save to api/listings.json.
"""

from __future__ import annotations

import json
import logging
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BASE_ORIGIN = "https://repossessedhousesforsale.com"
START_URL = f"{BASE_ORIGIN}/properties/"
REQUEST_TIMEOUT = 45
REQUEST_DELAY_SEC = 0.35
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s %(message)s",
)
logger = logging.getLogger(__name__)


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _listings_json_path() -> Path:
    return _project_root() / "api" / "listings.json"


def fetch_page(url: str) -> Optional[BeautifulSoup]:
    """
    Fetch a single page and return parsed HTML, or None after one retry on failure.
    """
    last_error: Optional[BaseException] = None
    for attempt in range(2):
        try:
            response = requests.get(
                url,
                headers=HEADERS,
                timeout=REQUEST_TIMEOUT,
            )
            response.raise_for_status()
            return BeautifulSoup(response.text, "html.parser")
        except requests.RequestException as exc:
            last_error = exc
            logger.warning("Request failed (attempt %s/%s): %s", attempt + 1, 2, exc)
            if attempt == 0:
                time.sleep(1.5)
    logger.error("Giving up on URL after retry: %s — %s", url, last_error)
    return None


def _normalize_price(raw: Optional[str]) -> Optional[int]:
    if not raw:
        return None
    digits = re.sub(r"[^\d]", "", raw.strip())
    if not digits:
        return None
    try:
        return int(digits)
    except ValueError:
        return None


def _rel_has_next(rel_attr: Any) -> bool:
    if rel_attr is None:
        return False
    if isinstance(rel_attr, str):
        parts = rel_attr.lower().split()
    elif isinstance(rel_attr, list):
        parts = [str(p).lower() for p in rel_attr]
    else:
        parts = [str(rel_attr).lower()]
    return "next" in parts


def discover_next_page_url(soup: BeautifulSoup, current_url: str) -> Optional[str]:
    for link_tag in soup.find_all("link", href=True):
        if _rel_has_next(link_tag.get("rel")):
            href = (link_tag.get("href") or "").strip()
            if not href:
                continue
            return urljoin(current_url, href)
    anchor = soup.select_one("a.next.page-numbers[href]")
    if anchor and anchor.get("href"):
        return urljoin(current_url, anchor["href"])
    return None


def discover_property_page_urls(soup: BeautifulSoup) -> Optional[List[str]]:
    """
    Prefer #map-pagination (?pg=) — WordPress /properties/page/N/ repeats page-1 content
    for this site, so rel=next alone is unreliable for unique listings.
    Returns None if no usable pager was found.
    """
    pager = soup.select_one("#map-pagination")
    if not pager:
        return None

    max_pg = 1
    for node in pager.select("a.page-numbers[href]"):
        href = (node.get("href") or "").strip()
        parsed = urlparse(href)
        qs = parse_qs(parsed.query)
        if "pg" in qs:
            try:
                max_pg = max(max_pg, int(qs["pg"][0]))
            except (ValueError, IndexError, TypeError):
                pass
        text = node.get_text(strip=True)
        if text.isdigit():
            max_pg = max(max_pg, int(text))

    for span in pager.select("span.page-numbers"):
        text = span.get_text(strip=True)
        if text.isdigit():
            max_pg = max(max_pg, int(text))

    if max_pg < 1:
        max_pg = 1

    urls: List[str] = [START_URL]
    for pg in range(2, max_pg + 1):
        urls.append(f"{BASE_ORIGIN}/properties/?pg={pg}")
    logger.info("Discovered %s paginated URLs via map-pagination (max pg=%s)", len(urls), max_pg)
    return urls


def _listing_root_divs(soup: BeautifulSoup) -> List[Any]:
    roots: List[Any] = []
    for div in soup.find_all("div", attrs={"itemscope": True, "itemtype": True}):
        try:
            it = (div.get("itemtype") or "").strip()
        except (AttributeError, TypeError):
            continue
        if "schema.org/House" in it:
            roots.append(div)
    return roots


def parse_listing(element: Any) -> Optional[Dict[str, Any]]:
    """
    Parse one listing root element (schema.org House). Returns None if invalid.
    """
    try:
        title_el = element.select_one("a.archive-properties-title-link")
        if not title_el:
            return None
        title = title_el.get_text(strip=True)
        if not title:
            return None
        href = (title_el.get("href") or "").strip()
        if not href:
            return None
        link = urljoin(BASE_ORIGIN + "/", href)
        parsed = urlparse(link)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return None
        if "/properties/" not in parsed.path:
            return None

        loc_el = element.select_one('span[itemprop="address"]')
        location = loc_el.get_text(" ", strip=True) if loc_el else ""
        if not location:
            location = ""

        price_el = element.select_one(
            'div[itemprop="additionalProperty"] div[itemprop="value"]'
        )
        price = _normalize_price(price_el.get_text()) if price_el else None

        return {
            "title": title,
            "price": price,
            "location": location,
            "link": link,
        }
    except (AttributeError, TypeError, ValueError) as exc:
        logger.debug("Skipping malformed listing: %s", exc)
        return None


def scrape_all_pages() -> List[Dict[str, Any]]:
    """
    Scrape every properties archive page: prefer ?pg= URLs from #map-pagination,
    otherwise fall back to rel=next and stop after duplicate-only pages.
    """
    results: List[Dict[str, Any]] = []
    seen_links: Set[str] = set()

    logger.info("Fetching index %s", START_URL)
    first_soup = fetch_page(START_URL)
    if first_soup is None:
        logger.error("Could not load the first page; nothing scraped.")
        return results

    page_urls = discover_property_page_urls(first_soup)
    use_pg_mode = page_urls is not None

    if use_pg_mode:
        url_sequence: List[Optional[str]] = list(page_urls)
    else:
        url_sequence = [START_URL]

    idx = 0
    empty_streak = 0
    visited: Set[str] = set()

    while idx < len(url_sequence):
        url = url_sequence[idx]
        idx += 1
        if not url:
            continue
        if url in visited:
            logger.error("Pagination loop detected; stopping at %s", url)
            break
        visited.add(url)

        logger.info("Fetching %s", url)
        if url != START_URL:
            time.sleep(REQUEST_DELAY_SEC)
        soup = first_soup if url == START_URL else fetch_page(url)
        if soup is None:
            logger.error("Failed to fetch page; stopping scrape.")
            break

        containers = _listing_root_divs(soup)
        page_new = 0
        for block in containers:
            row = parse_listing(block)
            if not row:
                continue
            lk = row["link"]
            if lk in seen_links:
                continue
            seen_links.add(lk)
            results.append(row)
            page_new += 1

        logger.info(
            "Added %s new listings from this page (running total: %s)",
            page_new,
            len(results),
        )

        if page_new == 0:
            empty_streak += 1
        else:
            empty_streak = 0

        if use_pg_mode:
            continue

        if empty_streak >= 2:
            logger.info("Stopping rel=next crawl: two pages added no new listings.")
            break

        next_url = discover_next_page_url(soup, url)
        if not next_url or next_url == url:
            break
        if next_url not in visited:
            url_sequence.append(next_url)

    return results


def save_to_json(data: List[Dict[str, Any]]) -> Path:
    path = _listings_json_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    logger.info("Wrote %s records to %s", len(data), path)
    return path


def main() -> int:
    listings = scrape_all_pages()
    save_to_json(listings)
    print(f"Total listings scraped: {len(listings)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
