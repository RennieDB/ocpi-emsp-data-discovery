"""Pagination & backoff utilities (Phase 4).
Provides:
- Exceptions: PaginationIncomplete, DataEmptyError
- fetch_paginated_locations: standard offset pagination with 429/backoff handling
"""
from __future__ import annotations
import logging
import random
import time
from typing import List, Optional, Dict, Any
import requests

logger = logging.getLogger("pagination")

class DataEmptyError(Exception):
    """Raised when expected data block is empty or response structure invalid."""

class PaginationIncomplete(Exception):
    """Raised when pagination stops prematurely after retries; carries partial data."""
    def __init__(self, partial_data: Optional[List[dict]], message: str):
        super().__init__(message)
        self.partial_data = partial_data or []
        self.message = message

# Backoff sleep helper (simple exponential + jitter)
def _compute_backoff(base: float, attempt: int, jitter: float = 0.3) -> float:
    b = base or 1.5
    return b * (attempt + 1) + random.uniform(0, jitter)

def fetch_paginated_locations(
    urls: List[str],
    session: requests.Session,
    req_headers: Dict[str, str],
    limit: Optional[int],
    extra_params: Optional[Dict[str, Any]],
    extra_query: Optional[Dict[str, Any]],
    pagination_size: int,
    timeout: int,
    retries: int,
    throttle_seconds: float = 0.0,
    backoff_base: float = 0.0,
) -> Optional[List[dict]]:
    """Perform offset-based pagination across provided URLs returning accumulated location dicts.
    Raises PaginationIncomplete if a page ultimately fails; caller decides error handling.
    """
    all_locations: List[dict] = []
    for url in urls:
        offset = 0
        total_fetched = 0
        page_count = 0
        logger.info(
            f"Starting paginated fetch from {url} (page_size={pagination_size}, throttle={throttle_seconds}s, backoff_base={backoff_base})"
        )
        while True:
            page_count += 1
            attempt = 0
            while attempt <= retries:
                try:
                    req_params = {"offset": offset, "limit": pagination_size}
                    if extra_params: req_params.update(extra_params)
                    if extra_query: req_params.update(extra_query)
                    if limit is not None and total_fetched >= limit:
                        logger.info(f"Reached overall limit {limit}")
                        return all_locations[:limit]
                    r = session.get(url, headers=req_headers, params=req_params, timeout=timeout)
                    preq = r.request
                    logger.debug(f"Outgoing request: {preq.method} {preq.url}")
                    logger.debug("Outgoing headers:\n" + "\n".join(f"  {k}: {v}" for k,v in preq.headers.items()))
                    if r.status_code == 429:
                        retry_after_hdr = r.headers.get("Retry-After")
                        if retry_after_hdr:
                            try:
                                sleep_secs = float(retry_after_hdr)
                            except ValueError:
                                sleep_secs = _compute_backoff(backoff_base, attempt)
                        else:
                            sleep_secs = _compute_backoff(backoff_base, attempt)
                        logger.warning(
                            f"429 Too Many Requests (page {page_count} attempt {attempt+1}); sleeping {sleep_secs:.2f}s"
                        )
                        time.sleep(sleep_secs)
                        attempt += 1
                        continue
                    if r.status_code == 401:
                        logger.warning(f"401 Unauthorized body: {r.text[:300]}")
                    r.raise_for_status()
                    data = r.json()
                    if isinstance(data, dict) and "data" in data:
                        page_locations = data["data"]
                    elif isinstance(data, list):
                        page_locations = data
                    elif isinstance(data, dict) and "locations" in data:
                        page_locations = data["locations"]
                    else:
                        logger.warning(f"Unexpected response structure (page {page_count}); stopping.")
                        return all_locations if all_locations else None
                    fetched_this_page = len(page_locations or [])
                    if fetched_this_page == 0:
                        logger.info(f"Empty page at offset {offset}; end of data.")
                        return all_locations
                    all_locations.extend(page_locations)
                    total_fetched += fetched_this_page
                    logger.debug(
                        f"Page {page_count}: got {fetched_this_page} (total {total_fetched}) offset {offset}"
                    )
                    offset += fetched_this_page
                    if limit is not None and total_fetched >= limit:
                        logger.info(f"Reached overall limit {limit}")
                        return all_locations[:limit]
                    if throttle_seconds > 0:
                        time.sleep(throttle_seconds)
                    break  # success -> exit attempt loop
                except Exception as e:
                    if attempt == retries:
                        logger.error(
                            f"Page {page_count} failed after {retries+1} attempts: {e}"
                        )
                        raise PaginationIncomplete(
                            all_locations, f"Pagination incomplete at page {page_count}: {e}"
                        )
                    sleep_secs = _compute_backoff(backoff_base or 1.0, attempt, jitter=0.2)
                    logger.warning(
                        f"Attempt {attempt+1} failed for page {page_count}: {e}; sleeping {sleep_secs:.2f}s before retry"
                    )
                    time.sleep(sleep_secs)
                    attempt += 1
        return all_locations
    logger.error("Pagination: no URLs processed successfully")
    return None
