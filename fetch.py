"""OCPI fetch + pagination extraction (Phase 3).
Contains fetch_ocpi_locations and internal pagination helper.
"""
from __future__ import annotations
import json
import logging
import random
import time
from typing import List, Optional
from urllib.parse import urlparse, urlunparse
import pandas as pd
import requests
from constants import DEFAULT_HEADERS, OCPI_LOCATIONS_SUFFIX
from pagination import fetch_paginated_locations, PaginationIncomplete, DataEmptyError, parse_retry_after
from credentials import ensure_token_c_for_instavolt, OCPIRegistrationError  # new import

logger = logging.getLogger("fetch")

class FetchPaginationIncomplete(PaginationIncomplete):
    """Backwards-compatible alias wrapping new PaginationIncomplete."""
    pass

class VersionsNegotiationError(Exception):
    """Raised when OCPI /versions negotiation fails."""
    pass

# ---- Local file shortcut ----

from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent

def _load_local_locations(path_str: str) -> Optional[list]:
    try:
        if path_str.startswith("file://"):
            rel = path_str.replace("file://", "", 1)
        else:
            rel = path_str
        local_path = (BASE_DIR / rel).resolve()
        if not local_path.exists():
            logger.error(f"Static locations file not found: {local_path}")
            return None
        with open(local_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            if "locations" in data and isinstance(data["locations"], list):
                return data["locations"]
            if "data" in data and isinstance(data["data"], list):
                return data["data"]
            if "items" in data and isinstance(data["items"], list):
                return data["items"]
        logger.warning(f"Unrecognised static JSON structure: {local_path}")
        return None
    except Exception as e:
        logger.error(f"Failed to load static locations {path_str}: {e}")
        return None

# ---- Version negotiation helper ----

def negotiate_versions(session: requests.Session, ocpi_base: str, req_headers: dict, timeout: int) -> Optional[List[str]]:
    """Return list with locations endpoint discovered via OCPI /versions negotiation."""
    logger.info(f"Performing OCPI versions discovery at: {ocpi_base}")
    v_resp = session.get(ocpi_base, headers=req_headers, timeout=timeout)
    v_resp.raise_for_status()
    v_payload = v_resp.json()
    versions_list = None
    if isinstance(v_payload, dict):
        if isinstance(v_payload.get('data'), list):
            versions_list = v_payload['data']
        elif isinstance(v_payload.get('versions'), list):
            versions_list = v_payload['versions']
    if versions_list is None and isinstance(v_payload, list):
        versions_list = v_payload
    norm = []
    for v in versions_list or []:
        if isinstance(v, dict):
            ver = v.get('version') or v.get('Version')
            url = v.get('url') or v.get('Url')
            if ver and url:
                norm.append({'version': ver, 'url': url, 'endpoints': v.get('endpoints')})
    def _ver_key(s: str):
        try: return tuple(int(p) for p in s.split('.'))
        except Exception: return (0,)
    norm_sorted = sorted(norm, key=lambda x: _ver_key(x['version']), reverse=True)
    target = next((e for e in norm_sorted if e['version'].startswith('2.')), norm_sorted[0] if norm_sorted else None)
    if not target:
        raise VersionsNegotiationError("No version entries returned")
    endpoints = target.get('endpoints')
    if not endpoints:
        v_detail_url = target['url']
        logger.debug(f"Fetching version detail for {target['version']} at {v_detail_url}")
        vd_resp = session.get(v_detail_url, headers=req_headers, timeout=timeout)
        vd_resp.raise_for_status()
        vd_payload = vd_resp.json()
        if isinstance(vd_payload.get('data'), dict) and isinstance(vd_payload['data'].get('endpoints'), list):
            endpoints = vd_payload['data']['endpoints']
        elif isinstance(vd_payload.get('data'), list):
            endpoints = vd_payload['data']
        elif isinstance(vd_payload.get('endpoints'), list):
            endpoints = vd_payload['endpoints']
        if endpoints is None and isinstance(vd_payload, list):
            endpoints = vd_payload
    loc_url = None
    for ep in endpoints or []:
        if isinstance(ep, dict):
            ident = ep.get('identifier') or ep.get('Identifier') or ep.get('id')
            url_val = ep.get('url') or ep.get('Url')
            if ident == 'locations' and url_val:
                loc_url = url_val; break
        elif isinstance(ep, str) and ep.lower() == 'locations':
            version_root = target['url'].rstrip('/')
            loc_url = version_root + '/locations'; break
    if not loc_url:
        raise VersionsNegotiationError(f"No 'locations' endpoint found in version {target['version']}")
    logger.info(f"Negotiated OCPI version {target['version']} locations endpoint: {loc_url}")
    req_headers.setdefault('OCPI-Version', target['version'])
    return [loc_url]


# ---- AMPECO multi-endpoint fetch ----

def fetch_ampeco_data(
    ocpi_base: str,
    headers: Optional[dict] = None,
    timeout: int = 60,
    retries: int = 2,
    limit: Optional[int] = None,
    throttle_seconds: float = 0.5,
    backoff_base: float = 1.5,
) -> Optional[List[dict]]:
    """
    Fetch AMPECO data from multiple endpoints and merge.
    
    AMPECO requires:
    1. Fetch /locations/v1.0 - location data with public_charge_points_ids
    2. Fetch /evses/v2.0 - EVSE data with connectors and chargePointId
    3. Merge EVSEs into locations by matching chargePointId to public_charge_points_ids
    
    Args:
        ocpi_base: Base URL (e.g., .../resources/locations/v1.0)
        headers: Auth headers
        timeout: Request timeout
        retries: Retry attempts per page
        limit: Optional limit on locations        throttle_seconds: Delay between page fetches
        backoff_base: Base backoff for retries
        
    Returns:
        List of location dicts with merged EVSE data
    """
    from pagination import fetch_ampeco_paginated
    
    session = requests.Session()
    req_headers = DEFAULT_HEADERS.copy()
    if headers:
        req_headers.update(headers)
    
    # Set headers on the session so they're used for all requests
    session.headers.update(req_headers)
    
    # Log headers (redact sensitive values)
    safe_headers = {k: (f"Bearer {v.split()[-1][:8]}..." if k.lower() == "authorization" else v) 
                   for k, v in req_headers.items()}
    logger.info(f"AMPECO request headers: {safe_headers}")
    
    # Construct endpoint URLs
    # ocpi_base might be .../locations/v1.0 or .../charge-points/v1.0
    # We need to extract base and construct both endpoints
    
    base_path = ocpi_base.rsplit("/resources/", 1)[0] if "/resources/" in ocpi_base else ocpi_base.rsplit("/", 2)[0]
    locations_url = f"{base_path}/resources/locations/v1.0"
    evses_url = f"{base_path}/resources/evses/v2.0"
    
    logger.info(f"AMPECO fetch starting:")
    logger.info(f"  Locations URL: {locations_url}")
    logger.info(f"  EVSEs URL: {evses_url}")
    
    try:
        # Fetch all locations
        logger.info("Fetching AMPECO locations...")
        locations = fetch_ampeco_paginated(
            session,
            locations_url,
            retries=retries,
            backoff_base=backoff_base,
            throttle_seconds=throttle_seconds,
            limit=limit
        )
        
        if not locations:
            logger.error("No locations returned from AMPECO")
            return None
        
        logger.info(f"Fetched {len(locations)} locations")
        
        # Fetch all EVSEs
        logger.info("Fetching AMPECO EVSEs...")
        evses = fetch_ampeco_paginated(
            session,
            evses_url,
            retries=retries,
            backoff_base=backoff_base,
            throttle_seconds=throttle_seconds,
            limit=None  # Fetch all EVSEs
        )
        
        if not evses:
            logger.warning("No EVSEs returned from AMPECO - locations will have no EVSE data")
            return locations
        
        logger.info(f"Fetched {len(evses)} EVSEs")
        
        # Build EVSE lookup by chargePointId
        evse_by_cp_id = {}
        for evse in evses:
            cp_id = evse.get("chargePointId")
            if cp_id:
                if cp_id not in evse_by_cp_id:
                    evse_by_cp_id[cp_id] = []
                evse_by_cp_id[cp_id].append(evse)
        
        logger.info(f"Built EVSE lookup for {len(evse_by_cp_id)} charge points")
        
        # Merge EVSEs into locations
        matched_count = 0
        for location in locations:
            # Get the list of EVSE IDs for this location
            evse_ids = location.get("public_charge_points_ids", [])
            location["_ampeco_evses"] = []  # Store merged EVSEs here
            
            # For each EVSE ID, look up the corresponding charge point
            # Note: public_charge_points_ids contains chargePointId values
            for cp_id in evse_ids:
                if cp_id in evse_by_cp_id:
                    location["_ampeco_evses"].extend(evse_by_cp_id[cp_id])
                    matched_count += 1
        
        logger.info(f"Merged EVSEs into locations: {matched_count} matches")
        
        return locations
        
    except Exception as e:
        logger.error(f"AMPECO fetch failed: {e}")
        return None


# ---- Public fetch function ----

def fetch_ocpi_locations(
    ocpi_base: str,
    headers: Optional[dict] = None,
    timeout=60,
    retries=2,
    limit: Optional[int] = None,
    extra_params: Optional[dict] = None,
    extra_query: Optional[dict] = None,
    raw_url: bool = False,
    enable_pagination: bool = False,
    pagination_size: int = 1000,
    pagination_mode: str = "standard",
    throttle_seconds: float = 0.0,
    backoff_base: float = 0.0,
    propagate_version_error: bool = False,
    instavolt_registration: bool = False,  # new flag    
    reset_credentials: bool = False,       # new flag
) -> Optional[List[dict]]:
    urls = None  # ensure defined for later checks
    
    # Check if this is a local file reference (file:// protocol or non-HTTP path ending in .json)
    is_local_file = (
        ocpi_base.startswith("file://") or 
        (not ocpi_base.startswith(("http://", "https://")) and ocpi_base.lower().endswith(".json"))
    )
    
    if raw_url and is_local_file:
        logger.info(f"Loading static locations from local file: {ocpi_base}")
        data = _load_local_locations(ocpi_base)
        if limit is not None and isinstance(data, list):
            return data[:limit]
        return data
    
    # Route to AMPECO-specific handler if pagination_mode is "ampeco"
    if pagination_mode == "ampeco":
        logger.info("Routing to AMPECO multi-endpoint fetch")
        return fetch_ampeco_data(
            ocpi_base,
            headers=headers,
            timeout=timeout,
            retries=retries,
            limit=limit,
            throttle_seconds=throttle_seconds,
            backoff_base=backoff_base
        )
    
    session = requests.Session()
    req_headers = DEFAULT_HEADERS.copy()
    if headers:
        req_headers.update(headers)
    
    # Registration + negotiation path
    if ocpi_base.rstrip('/').endswith('/versions'):
        if instavolt_registration:
            updated_headers, locations_url = ensure_token_c_for_instavolt(
                ocpi_base, 
                headers or {},  # ✅ Pass headers dict (not None)
                reset=reset_credentials
            )
            req_headers.update(updated_headers)  # ✅ CRITICAL FIX: Merge Token C into req_headers
            urls = [locations_url]
        else:
            try:
                urls = negotiate_versions(session, ocpi_base, req_headers, timeout)
            except Exception as re:
                if propagate_version_error:
                    raise VersionsNegotiationError(str(re))
                logger.warning(f"Version negotiation failed: {re}")
                return None
    if urls is None:
        if raw_url:
            urls = [ocpi_base]
            logger.debug(f"Using raw URL (no manipulation): {ocpi_base}")
        else:
            parsed = urlparse(ocpi_base)
            has_trailing_slash = parsed.path.endswith("/")
            path = parsed.path.rstrip("/")
            if path.endswith("/locations"):
                if has_trailing_slash and not ocpi_base.endswith("/"):
                    urls = [ocpi_base + "/"]
                else:
                    urls = [ocpi_base]
            elif any(path.endswith(v) for v in ["/2.3", "/2.2.1", "/2.2", "/2.1.1"]):
                new_path = path + "/locations"
                urls = [urlunparse(parsed._replace(path=new_path))]
            else:
                new_path = path + OCPI_LOCATIONS_SUFFIX
                urls = [urlunparse(parsed._replace(path=new_path))]
    if enable_pagination:
        return fetch_paginated_locations(
            urls,
            session,
            req_headers,
            limit,
            extra_params,
            extra_query,
            pagination_size,
            timeout,            
            retries,
            throttle_seconds=throttle_seconds,
            backoff_base=backoff_base,
        )
    last_err = None
    rate_limit_retries = 0
    max_429_retries = 3  # Separate budget for rate limits
    
    for url in urls:
        for attempt in range(retries + 1):
            try:
                req_params = {}
                if (limit is not None) and (limit > 0):
                    req_params["limit"] = limit
                if extra_params:
                    req_params.update(extra_params)
                if extra_query:
                    req_params.update(extra_query)
                r = session.get(url, headers=req_headers, params=req_params, timeout=timeout)
                preq = r.request
                logger.debug(f"Outgoing request: {preq.method} {preq.url}")
                logger.debug("Outgoing headers:\n" + "\n".join(f"  {k}: {v}" for k,v in preq.headers.items()))
                
                # Handle 429 Rate Limit before other status checks
                if r.status_code == 429:
                    if rate_limit_retries >= max_429_retries:
                        logger.error(f"429 Rate limit retries exhausted ({max_429_retries} attempts)")
                        logger.error(f"  Last response headers: {dict(r.headers)}")
                        logger.error(f"  Response body: {r.text[:500]}")
                        raise Exception(f"Rate limit exceeded after {max_429_retries} retries")
                    
                    retry_after_hdr = r.headers.get("Retry-After")
                    sleep_secs = parse_retry_after(retry_after_hdr, default_backoff=30.0)
                    
                    # Enhanced logging for rate limits
                    logger.warning(f"429 Rate Limit Hit (attempt {rate_limit_retries+1}/{max_429_retries})")
                    logger.warning(f"  Retry-After header: {retry_after_hdr}")
                    logger.warning(f"  Waiting {sleep_secs:.1f}s before retry")
                    logger.debug(f"  Response headers: {dict(r.headers)}")
                    logger.debug(f"  Response body (first 500 chars): {r.text[:500]}")
                    
                    time.sleep(sleep_secs)
                    rate_limit_retries += 1
                    continue  # Retry same URL without incrementing main attempt counter
                
                if r.status_code == 401:
                    logger.warning(f"401 Unauthorized body: {r.text[:300]}")
                    logger.warning("Response headers from server:\n" + "\n".join(f"  {k}: {v}" for k,v in r.headers.items()))
                if r.status_code == 404 and attempt == 0:
                    alt = url.replace("/2.2/locations", "/2.2.1/locations")
                    logger.debug(f"Trying alternate path: {alt}")
                    r = session.get(alt, headers=req_headers, params=req_params, timeout=timeout)
                    if r.status_code == 401:
                        logger.warning(f"401 Unauthorized body (alt): {r.text[:300]}")
                
                # Log non-2xx responses for diagnostics
                if r.status_code >= 400:
                    logger.debug(f"HTTP {r.status_code} response")
                    logger.debug(f"  Response headers: {dict(r.headers)}")
                    logger.debug(f"  Response body: {r.text[:1000]}")
                
                r.raise_for_status()
                data = r.json()
                if isinstance(data, dict) and "data" in data:
                    return data["data"]
                if isinstance(data, list):
                    return data
                if isinstance(data, dict) and "locations" in data:
                    return data["locations"]
                logger.warning(f"Unexpected OCPI response structure at {url}")
                return None
            except Exception as e:
                last_err = e
                logger.warning(f"Attempt {attempt+1} failed for {url}: {e}")
    logger.error(f"Failed to fetch locations from {ocpi_base}: {last_err}")
    return None
