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
from pagination import fetch_paginated_locations, PaginationIncomplete, DataEmptyError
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
    if raw_url and (ocpi_base.startswith("file://") or ocpi_base.lower().endswith(".json")):
        logger.info(f"Loading static locations from local file: {ocpi_base}")
        data = _load_local_locations(ocpi_base)
        if limit is not None and isinstance(data, list):
            return data[:limit]
        return data
    session = requests.Session()
    req_headers = DEFAULT_HEADERS.copy()
    if headers:
        req_headers.update(headers)
    # Registration + negotiation path
    if ocpi_base.rstrip('/').endswith('/versions'):
        try:
            if instavolt_registration and headers:
                try:
                    # ensure_token_c_for_instavolt mutates header dict
                    headers = ensure_token_c_for_instavolt(ocpi_base, headers, reset=reset_credentials, logger=logger)
                    req_headers = DEFAULT_HEADERS.copy(); req_headers.update(headers)
                except OCPIRegistrationError as re:
                    logger.error(f"InstaVolt credential exchange failed: {re}")
                    if propagate_version_error:
                        raise VersionsNegotiationError(str(re))
                    return None
            urls = negotiate_versions(session, ocpi_base, req_headers, timeout)
            raw_url = True if urls else raw_url
        except VersionsNegotiationError as ve:
            if propagate_version_error:
                raise
            logger.error(f"Versions negotiation failed: {ve}")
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
    for url in urls:
        for attempt in range(retries + 1):
            try:
                req_params = {}
                if (limit is not None) and (limit > 0):
                    req_params["limit"] = limit
                if extra_params: req_params.update(extra_params)
                if extra_query: req_params.update(extra_query)
                r = session.get(url, headers=req_headers, params=req_params, timeout=timeout)
                preq = r.request
                logger.debug(f"Outgoing request: {preq.method} {preq.url}")
                logger.debug("Outgoing headers:\n" + "\n".join(f"  {k}: {v}" for k,v in preq.headers.items()))
                if r.status_code == 401:
                    logger.warning(f"401 Unauthorized body: {r.text[:300]}")
                if r.status_code == 404 and attempt == 0:
                    alt = url.replace("/2.2/locations", "/2.2.1/locations")
                    logger.debug(f"Trying alternate path: {alt}")
                    r = session.get(alt, headers=req_headers, params=req_params, timeout=timeout)
                    if r.status_code == 401:
                        logger.warning(f"401 Unauthorized body (alt): {r.text[:300]}")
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
