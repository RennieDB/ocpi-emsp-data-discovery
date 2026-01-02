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
from email.utils import parsedate_to_datetime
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

def parse_retry_after(header_value: Optional[str], default_backoff: float = 30.0) -> float:
    """
    Parse Retry-After header per RFC 7231.
    Supports both delay-seconds (integer) and HTTP-date formats.
    
    Args:
        header_value: Value of Retry-After header (e.g., "27" or "Wed, 21 Oct 2015 07:28:00 GMT")
        default_backoff: Fallback value if parsing fails
        
    Returns:
        Sleep duration in seconds (float)
    """
    if not header_value:
        return default_backoff
    
    # Try parsing as integer seconds first
    try:
        return float(header_value)
    except ValueError:
        pass
    
    # Try parsing as HTTP-date format
    try:
        retry_time = parsedate_to_datetime(header_value)
        now = time.time()
        # Convert to timestamp and compute delta
        retry_timestamp = retry_time.timestamp()
        delta = retry_timestamp - now
        # Ensure non-negative and reasonable (cap at 5 minutes)
        return max(1.0, min(delta, 300.0))
    except (ValueError, TypeError, OverflowError) as e:
        logger.warning(f"Failed to parse Retry-After header '{header_value}': {e}")
        return default_backoff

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
                        sleep_secs = parse_retry_after(retry_after_hdr, default_backoff=backoff_base or 30.0)
                        
                        # Enhanced logging for rate limits
                        logger.warning(f"429 Rate Limit Hit (page {page_count}, attempt {attempt+1}/{retries+1})")
                        logger.warning(f"  Retry-After header: {retry_after_hdr}")
                        logger.warning(f"  Waiting {sleep_secs:.1f}s before retry")
                        logger.debug(f"  Response headers: {dict(r.headers)}")
                        logger.debug(f"  Response body (first 500 chars): {r.text[:500]}")
                        
                        time.sleep(sleep_secs)
                        attempt += 1
                        continue
                    
                    if r.status_code == 401:
                        logger.warning(f"401 Unauthorized body: {r.text[:300]}")
                    
                    # Log non-2xx responses for diagnostics
                    if r.status_code >= 400:
                        logger.debug(f"HTTP {r.status_code} response")
                        logger.debug(f"  Response headers: {dict(r.headers)}")
                        logger.debug(f"  Response body: {r.text[:1000]}")
                    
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


def fetch_ampeco_paginated(
    session: requests.Session,
    base_url: str,
    retries: int = 3,
    backoff_base: Optional[float] = None,
    throttle_seconds: float = 0.0,
    limit: Optional[int] = None
) -> Optional[List[dict]]:
    """
    Fetch all pages from AMPECO API using page-based pagination.
    
    AMPECO uses Laravel-style pagination with:
    - Response: {data: [...], links: {next: "url"}, meta: {...}}
    - Follow links.next until it's null
    
    Args:
        session: requests.Session with auth headers configured
        base_url: Initial URL (e.g., .../locations/v1.0)
        retries: Number of retry attempts per page
        backoff_base: Base backoff duration for retries
        throttle_seconds: Delay between successful page fetches
        limit: Optional max records to fetch
        
    Returns:
        List of all data items, or None if initial fetch fails
        
    Raises:
        PaginationIncomplete: If pagination fails mid-stream
    """
    all_data = []
    next_url = base_url
    page_count = 0
    
    logger.info(f"AMPECO pagination starting at {base_url}")
    
    while next_url:
        page_count += 1
        attempt = 0
        
        while attempt <= retries:
            try:
                logger.info(f"Fetching AMPECO page {page_count}: {next_url}")
                r = session.get(next_url, timeout=60)
                
                # Handle 429 rate limiting before raise_for_status
                if r.status_code == 429:
                    retry_after_hdr = r.headers.get("Retry-After")
                    sleep_secs = parse_retry_after(retry_after_hdr, default_backoff=backoff_base or 30.0)
                    logger.warning(
                        f"429 Rate Limit Hit (AMPECO page {page_count}, attempt {attempt+1}/{retries+1})"
                    )
                    logger.warning(f"  Retry-After header: {retry_after_hdr}")
                    logger.warning(f"  Calculated wait time: {sleep_secs:.1f}s")
                    logger.warning(f"  Response headers: {dict(r.headers)}")
                    logger.warning(f"  Response body: {r.text[:200]}")
                    time.sleep(sleep_secs)
                    attempt += 1
                    continue
                
                # Log diagnostic info for non-2xx responses
                if r.status_code >= 300:
                    logger.warning(f"Non-2xx response: {r.status_code}")
                    logger.warning(f"  Headers: {dict(r.headers)}")
                    logger.warning(f"  Body excerpt: {r.text[:300]}")
                
                r.raise_for_status()
                payload = r.json()
                
                # Extract data array
                data_list = payload.get("data", [])
                if not isinstance(data_list, list):
                    raise DataEmptyError(f"AMPECO response 'data' is not a list: {type(data_list)}")
                
                all_data.extend(data_list)
                logger.info(f"  Page {page_count}: fetched {len(data_list)} records (total: {len(all_data)})")
                
                # Check limit
                if limit and len(all_data) >= limit:
                    logger.info(f"Reached limit of {limit} records")
                    return all_data[:limit]
                
                # Get next page URL from links.next
                links = payload.get("links", {})
                next_url = links.get("next")
                
                if next_url:
                    logger.info(f"  Next page URL: {next_url}")
                    if throttle_seconds > 0:
                        time.sleep(throttle_seconds)
                else:
                    logger.info(f"  No more pages (links.next is null)")
                
                break  # Success - exit retry loop
                
            except Exception as e:
                if attempt == retries:
                    logger.error(
                        f"AMPECO page {page_count} failed after {retries+1} attempts: {e}"
                    )
                    raise PaginationIncomplete(
                        all_data, f"AMPECO pagination incomplete at page {page_count}: {e}"
                    )
                sleep_secs = _compute_backoff(backoff_base or 1.5, attempt, jitter=0.3)
                logger.warning(
                    f"  Attempt {attempt+1} failed for page {page_count}: {e}; sleeping {sleep_secs:.2f}s"
                )
                time.sleep(sleep_secs)
                attempt += 1
    
    logger.info(f"AMPECO pagination complete: {len(all_data)} total records from {page_count} pages")
    return all_data
