# ev_ocpi_pipeline.py
# Python 3.10+
import argparse
import datetime as dt
import json
import logging
import os
import sys
import re
import time  # ADDED: for backoff/throttle sleep
import random  # ADDED: jitter for backoff
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
import requests
import yaml
from shapely.geometry import shape, Point, Polygon
from urllib.parse import urlparse, urlunparse

# -------- Testing defaults (can be overridden via CLI) --------
DEFAULT_LIMIT = 1000  # default cap for /locations while testing (no pagination yet)
DEFAULT_SINCE_HOURS = 72  # default lookback for delta mode (hours)

# ---------- Constants ----------
RUN_TS = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CACHE_DIR = DATA_DIR / "cache"
OUT_DIR = DATA_DIR / "output"
LOG_DIR = BASE_DIR / "logs"
CONFIG_DIR = BASE_DIR / "config"

EVROAM_API = "https://www.evroam.org.uk/_functions/getRegister"  # public
OCPI_LOCATIONS_SUFFIX = "/ocpi/2.2/locations"  # common, but allow override per CPO

DEFAULT_HEADERS = {
    "User-Agent": "ev-ocpi-pipeline/1.0 (+contact: your.email@example.com)"
}

# Corrected placeholder regex: {{SECRET:KEY}} or {{ENV:VAR}}
SECRET_PATTERN = re.compile(r"\{\{\s*(SECRET|ENV)\s*:\s*([A-Za-z0-9_]+)\s*\}\}")

# NEW: custom exception to signal incomplete pagination (e.g., persistent 429)
class PaginationIncomplete(Exception):
    def __init__(self, partial_data: Optional[List[dict]], message: str):
        super().__init__(message)
        self.partial_data = partial_data or []
        self.message = message

# --- OCPI to OCM Mapping Tables ---
OCPI_TO_OCM_PLUG = {
    "IEC_62196_T2": {"ConnectionTypeID": 25, "Title": "Type 2 (Socket Only)", "FormalName": "IEC 62196-2 Type 2"},
    "IEC_62196_T2_COMBO": {"ConnectionTypeID": 33, "Title": "CCS (Type 2)", "FormalName": "IEC 62196-3 Configuration FF"},
    "CHADEMO": {"ConnectionTypeID": 2, "Title": "CHAdeMO", "FormalName": "CHAdeMO"},
    # Add more as needed
}

OCPI_TO_OCM_CURRENT = {
    "AC_1_PHASE": {"CurrentTypeID": 10, "Title": "AC (Single-Phase)"},
    "AC_3_PHASE": {"CurrentTypeID": 20, "Title": "AC (Three-Phase)"},
    "DC": {"CurrentTypeID": 30, "Title": "DC"},
}

# --- Human-readable labels for popup summaries (aligned with OCM/Zap-Map wording) ---
HUMAN_STANDARD = {
    "IEC_62196_T2": "Type 2 (socket)",
    "IEC_62196_T2_COMBO": "CCS (Type 2)",
    "CHADEMO": "CHAdeMO"
}

# --- Colour palette for dominant power level (QGIS/Folium/Leaflet) ---
# 7-bucket scheme: DC_350+, DC_150-349, DC_45-149, DC_<45, AC_22kW, AC_<=7kW, Unknown
COLOR_BY_LEVEL = {
    "DC_350+":   "#FF4500",  # vivid orange-red (ultra-rapid 350kW+)
    "DC_150-349":"#FF7F00",  # orange        (rapid 150–349)
    "DC_45-149": "#8E23F1",  # purple        (rapid 45–149 (<150 actually))
    "DC_<45":    "#9d7fd3",  # new bucket    (sub-rapid <45 kW DC)
    "AC_22kW":   "#1F77B4",  # blue          (fast 11/22 grouped here)
    "AC_<=7kW":  "#2CA02C",  # green         (destination/slow)
    "Unknown":   "#7F7F7F"   # grey
}
# Stroke colour mapping by site status
STROKE_BY_STATUS = {
    "On Site": "#00AA00",      # green
    "InOperative": "#FF0000",  # red
    "Planned": "#FFBF00",      # amber
    "Removed": "#808080",      # grey
    "Unknown": "#000000"       # black
}

# --- OCPI → OCM connector current & level helpers ---
def ocpi_to_ocm_level(power_kw):
    if power_kw is None or pd.isna(power_kw):
        return {"LevelID": None, "Title": "Unknown"}
    elif power_kw < 7:
        return {"LevelID": 1, "Title": "Level 1: Low (<7kW)"}
    elif power_kw < 22:
        return {"LevelID": 2, "Title": "Level 2: Medium (7-22kW)"}
    else:
        return {"LevelID": 3, "Title": "Level 3: High (Over 22kW)"}

def normalise_connectors_to_ocm(conns_df):
    def map_row(row):
        ocpi_standard = row.get("standard")
        ocpi_power = row.get("max_electric_power")
        ocpi_current = row.get("power_type")
        plug_info = OCPI_TO_OCM_PLUG.get(ocpi_standard, {})
        current_info = OCPI_TO_OCM_CURRENT.get(ocpi_current, {})
        level_info = ocpi_to_ocm_level(ocpi_power)
        row["OCM_ConnectionTypeID"] = plug_info.get("ConnectionTypeID")
        row["OCM_ConnectionTitle"] = plug_info.get("Title")
        row["OCM_ConnectionFormalName"] = plug_info.get("FormalName")
        row["OCM_CurrentTypeID"] = current_info.get("CurrentTypeID")
        row["OCM_CurrentTypeTitle"] = current_info.get("Title")
        row["OCM_LevelID"] = level_info.get("LevelID")
        row["OCM_LevelTitle"] = level_info.get("Title")
        row["OCM_PowerKW"] = ocpi_power
        return row
    return conns_df.apply(map_row, axis=1)

# -------- Logging --------
def setup_logging(verbosity: int) -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"run_{RUN_TS}.log"
    level = logging.WARNING
    if verbosity == 1:
        level = logging.INFO
    elif verbosity >= 2:
        level = logging.DEBUG
    logging.basicConfig(
        level=level,
        #format="%(asctime)s \n %(levelname)s \n %(name)s \n %(message)s",
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_path, encoding="utf-8")
        ],
    )
    # Always log to console for critical info
    print(f"=== OCPI Pipeline Run Started: {RUN_TS} ===")
    print(f"Log file: {log_path}")
    return log_path

logger = logging.getLogger("pipeline")

# -------- Config I/O --------
def load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}

def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)

def load_secrets(path: Path) -> dict:
    """Load secrets from YAML; return {} if missing."""
    if not path.exists() or path.stat().st_size == 0:
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}

def resolve_placeholders(value: str, secrets: dict) -> str:
    """Resolve {{SECRET:KEY}} or {{ENV:VAR}} placeholders in header values."""
    def repl(m):
        kind, name = m.group(1), m.group(2)
        if kind == "SECRET":
            if name in secrets:
                return str(secrets[name])
            raise KeyError(f"Missing SECRET '{name}' in secrets.yml")
        else:  # ENV
            env_val = os.getenv(name)
            if env_val is None:
                raise KeyError(f"Missing ENV '{name}' in environment")
            return env_val
    return SECRET_PATTERN.sub(repl, value)

def is_cache_fresh(cache_path: Path, max_age_days: int) -> bool:
    """Check if cache file is fresh enough (not older than max_age_days)."""
    if not cache_path.exists():
        return False
    
    try:
        # Get file modification time
        cache_mtime = cache_path.stat().st_mtime
        cache_age_seconds = dt.datetime.now().timestamp() - cache_mtime
        cache_age_days = cache_age_seconds / (24 * 3600)  # Convert to days
        
        return cache_age_days <= max_age_days
    except Exception as e:
        logger.warning(f"Could not check cache age for {cache_path}: {e}")
        return False

# --- helper: load local JSON for static CPOs ---
def _load_local_locations(path_str: str) -> Optional[list]:
    try:
        # Support file:// prefix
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
        # Accept either list (already OCPI-like) or dict with 'locations' or 'data'
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            if "locations" in data and isinstance(data["locations"], list):
                return data["locations"]
            if "data" in data and isinstance(data["data"], list):
                return data["data"]
            # If custom schema, adapt minimally (expects array under 'items')
            if "items" in data and isinstance(data["items"], list):
                return data["items"]
        logger.warning(f"Unrecognised static JSON structure: {local_path}")
        return None
    except Exception as e:
        logger.error(f"Failed to load static locations {path_str}: {e}")
        return None

# -------- EV Roam Discovery --------
def fetch_evroam_register() -> List[dict]:
    """Return list of items with title, operatorId, serviceProviderId, website."""
    r = requests.get(EVROAM_API, headers=DEFAULT_HEADERS, timeout=30)
    r.raise_for_status()
    payload = r.json()
    items = payload.get("items", [])
    logger.info(f"EV Roam returned {len(items)} records")
    return items

def filter_evroam_uk_operators(items: List[dict]) -> pd.DataFrame:
    """Basic normalisation; EV Roam already scoped to UK/ROI; keep both."""
    df = pd.DataFrame(items)
    # Normalise columns for consistency
    for col in ["title", "operatorId", "serviceProviderId", "website"]:
        if col not in df.columns:
            df[col] = None
    # Keep rows with an operatorId (CPO role)
    df = df[df["operatorId"].notna()].copy()
    df.rename(columns={"title": "operator_name"}, inplace=True)
    return df.reset_index(drop=True)

# -------- Region filtering --------
def load_regions(path: Path) -> Dict[str, Polygon]:
    """Load named polygons from a GeoJSON FeatureCollection."""
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        gj = json.load(f)
    regions = {}
    for feat in gj.get("features", []):
        name = feat.get("properties", {}).get("name") or feat.get("id")
        if not name:
            continue
        geom = shape(feat["geometry"])
        regions[name] = geom
    logger.info(f"Loaded {len(regions)} regions from {path.name}")
    return regions

def point_in_region(lat: float, lon: float, poly: Polygon) -> bool:
    try:
        return poly.contains(Point(lon, lat))
    except Exception:
        return False

# -------- Source table (EV Roam + overrides) --------
def build_cpo_source_table(df_ops: pd.DataFrame, overrides: dict) -> pd.DataFrame:
    """
    Combine EV Roam operator table with manual overrides to get OCPI base URLs.
    Enhanced to handle operator_id mapping for filesystem-safe keys.
    """
    df = df_ops.copy()
    df["ocpi_base"] = None
    df["source"] = "evroam"
    df["headers"] = None
    df["query_params"] = None
    df["raw_url"] = False
    df["enable_pagination"] = False
    df["pagination_size"] = 1000
    df["pagination_mode"] = "standard"  # NEW: pagination mode (standard|offset)
    # NEW: throttle/backoff defaults
    df["throttle_seconds"] = 0.0
    df["backoff_base"] = 0.0
    
    # apply overrides
    for override_key, config in (overrides.get("overrides", {}) or {}).items():
        ocpi_base = config.get("ocpi_base")
        if not ocpi_base:
            continue
            
        # Try to match by override key first (e.g., GB-EON)
        mask = df["operatorId"].eq(override_key)
        
        # If no match, try to match by the operator_id specified in the override (e.g., GB*EON)
        if not mask.any() and "operator_id" in config:
            actual_id = config["operator_id"]
            mask = df["operatorId"].eq(actual_id)
            if mask.any():
                logger.debug(f"Override '{override_key}' matched EV Roam ID '{actual_id}'")
        
        if mask.any():
            df.loc[mask, "ocpi_base"] = ocpi_base
            df.loc[mask, "source"] = "override"
            # Use .at to set dict/object values properly in Pandas
            for idx in df[mask].index:
                df.at[idx, "headers"] = config.get("headers")
                df.at[idx, "query_params"] = config.get("query_params")
            df.loc[mask, "raw_url"] = config.get("raw_url", False)
            df.loc[mask, "enable_pagination"] = config.get("enable_pagination", False)
            df.loc[mask, "pagination_size"] = config.get("pagination_size", 1000)
            df.loc[mask, "pagination_mode"] = config.get("pagination_mode", "standard")
            # NEW: propagate throttle/backoff if provided
            df.loc[mask, "throttle_seconds"] = config.get("throttle_seconds", 0.0)
            df.loc[mask, "backoff_base"] = config.get("backoff_base", 0.0)
            # IMPORTANT: Use the clean override key for output filenames
            df.loc[mask, "operatorId"] = override_key
        else:
            # Add a new row for operators not in EV Roam (rare)
            df = pd.concat([df, pd.DataFrame([{
                "operator_name": config.get("operator_name", override_key),
                "operatorId": override_key,  # Use clean key for filesystem safety
                "serviceProviderId": None,
                "website": config.get("website"),
                "ocpi_base": ocpi_base,
                "source": "override_only",
                "headers": config.get("headers"),
                "query_params": config.get("query_params"),
                "raw_url": config.get("raw_url", False),
                "enable_pagination": config.get("enable_pagination", False),
                "pagination_size": config.get("pagination_size", 1000),
                "pagination_mode": config.get("pagination_mode", "standard"),
                "throttle_seconds": config.get("throttle_seconds", 0.0),  # NEW
                "backoff_base": config.get("backoff_base", 0.0)           # NEW
            }])], ignore_index=True)
    return df

# -------- OCPI fetch --------
def fetch_ocpi_locations(
    ocpi_base: str,
    headers: Optional[dict] = None,
    timeout=60,
    retries=2,
    limit: Optional[int] = None,
    extra_params: Optional[dict] = None,
    extra_query: Optional[dict] = None,     # per-CPO fixed query params (e.g., apiKey)
    raw_url: bool = False,                  # skip URL manipulation, use ocpi_base as-is
    enable_pagination: bool = False,        # enable pagination for APIs that support it
    pagination_size: int = 1000,            # page size for paginated requests
    pagination_mode: str = "standard",     # NEW: 'standard' (existing) or 'offset'
    throttle_seconds: float = 0.0,          # NEW: fixed delay between successful page fetches
    backoff_base: float = 0.0               # NEW: base multiplier for exponential backoff on 429/errors
) -> Optional[List[dict]]:
    # Local file shortcut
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

    urls = None  # will hold resolved locations endpoint(s)

    # --- OCPI Versions negotiation (for endpoints like .../versions) ---
    if ocpi_base.rstrip('/').endswith('/versions'):
        try:
            logger.info(f"Performing OCPI versions discovery at: {ocpi_base}")
            v_resp = session.get(ocpi_base, headers=req_headers, timeout=timeout)
            v_resp.raise_for_status()
            v_payload = v_resp.json()
            logger.debug(f"Versions payload type={type(v_payload)} keys={list(v_payload.keys()) if isinstance(v_payload, dict) else 'n/a'}")
            versions_list = None
            if isinstance(v_payload, dict):
                # Common patterns: {'data':[...]} or {'versions':[...]} or direct list
                if isinstance(v_payload.get('data'), list):
                    versions_list = v_payload.get('data')
                elif isinstance(v_payload.get('versions'), list):
                    versions_list = v_payload.get('versions')
            if versions_list is None and isinstance(v_payload, list):
                versions_list = v_payload
            norm = []
            for v in versions_list or []:
                if isinstance(v, dict):
                    ver = v.get('version') or v.get('Version')
                    url = v.get('url') or v.get('Url')
                    if ver and url:
                        norm.append({'version': ver, 'url': url, 'endpoints': v.get('endpoints')})
                # ignore non-dict entries silently
            def _ver_key(s: str):
                try: return tuple(int(p) for p in s.split('.'))
                except Exception: return (0,)
            norm_sorted = sorted(norm, key=lambda x: _ver_key(x['version']), reverse=True)
            target = None
            for entry in norm_sorted:
                if entry['version'].startswith('2.'):
                    target = entry; break
            if not target and norm_sorted:
                target = norm_sorted[0]
            if not target:
                logger.error("Versions negotiation failed: no version entries returned")
                return None
            endpoints = target.get('endpoints')
            # If endpoints absent fetch version detail
            if not endpoints:
                v_detail_url = target['url']
                logger.debug(f"Fetching version detail for {target['version']} at {v_detail_url}")
                vd_resp = session.get(v_detail_url, headers=req_headers, timeout=timeout)
                vd_resp.raise_for_status()
                vd_payload = vd_resp.json()
                logger.debug(f"Version detail payload type={type(vd_payload)}")
                if isinstance(vd_payload.get('data'), dict) and isinstance(vd_payload['data'].get('endpoints'), list):
                    endpoints = vd_payload['data']['endpoints']
                elif isinstance(vd_payload.get('data'), list):
                    endpoints = vd_payload['data']
                elif isinstance(vd_payload.get('endpoints'), list):
                    endpoints = vd_payload['endpoints']
                if endpoints is None and isinstance(vd_payload, list):
                    endpoints = vd_payload
            loc_url = None
            # Iterate endpoints robustly (may be list of dicts or list of strings)
            for ep in endpoints or []:
                if isinstance(ep, dict):
                    ident = ep.get('identifier') or ep.get('Identifier') or ep.get('id')
                    url_val = ep.get('url') or ep.get('Url')
                    if ident == 'locations' and url_val:
                        loc_url = url_val
                        break
                elif isinstance(ep, str):
                    # Simple identifier list: build URL from version root
                    if ep.lower() == 'locations':
                        version_root = target['url'].rstrip('/')  # e.g. .../2.1.1
                        loc_url = version_root + '/locations'
                        break
            if not loc_url:
                logger.error(f"Versions negotiation failed: no 'locations' endpoint found in version {target['version']}")
                return None
            logger.info(f"Negotiated OCPI version {target['version']} locations endpoint: {loc_url}")
            # Ensure OCPI-Version header present (some CPOs require on resource requests)
            req_headers.setdefault('OCPI-Version', target['version'])
            urls = [loc_url]
            raw_url = True
        except Exception as e:
            logger.error(f"Versions negotiation error at {ocpi_base}: {e}")
            return None

    # --- Build URL list if not resolved via versions negotiation ---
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
            elif path.endswith("/2.3") or path.endswith("/2.2.1") or path.endswith("/2.2") or path.endswith("/2.1.1"):
                new_path = path + "/locations"
                urls = [urlunparse(parsed._replace(path=new_path))]
            else:
                new_path = path + OCPI_LOCATIONS_SUFFIX
                urls = [urlunparse(parsed._replace(path=new_path))]

    # Pagination path
    if enable_pagination:
        if pagination_mode == "offset":
            # --- Offset mode (e.g. Connected Kerb charging-pools) ---
            if pagination_mode == "offset":
                logger.info(f"Offset pagination mode active for {ocpi_base} (batch size {pagination_size})")
                all_items: List[dict] = []
                offset = 0
                while True:
                    req_params = {"offset": offset, "limit": pagination_size}
                    if (limit is not None) and (limit > 0):
                        # Cap batch size if approaching overall limit
                        remaining = limit - len(all_items)
                        if remaining <= 0:
                            logger.info(f"Reached overall limit {limit}")
                            break
                        if remaining < req_params["limit"]:
                            req_params["limit"] = remaining
                    if extra_params:
                        req_params.update(extra_params)
                    if extra_query:
                        req_params.update(extra_query)
                    try:
                        r = session.get(ocpi_base, headers=req_headers, params=req_params, timeout=timeout)
                        preq = r.request
                        logger.debug(f"Outgoing request: {preq.method} {preq.url}")
                        if r.status_code == 401:
                            logger.warning(f"401 Unauthorized body: {r.text[:300]}")
                            break
                        r.raise_for_status()
                    except Exception as e:
                        logger.warning(f"Offset fetch failed (offset={offset}): {e}")
                        break
                    # Rate-limit / tracing headers
                    rl_lim = r.headers.get("x-ratelimit-limit")
                    rl_rem = r.headers.get("x-ratelimit-remaining")
                    rl_reset = r.headers.get("x-ratelimit-reset")
                    corr_id = r.headers.get("x-correlation-id")
                    if rl_lim or rl_rem:
                        logger.debug(f"RateLimit limit={rl_lim} remaining={rl_rem} reset={rl_reset} corr={corr_id}")
                    payload = None
                    try:
                        payload = r.json()
                    except Exception as je:
                        logger.warning(f"JSON decode failed at offset {offset}: {je}")
                        break
                    data_block = []
                    if isinstance(payload, dict):
                        data_block = payload.get("data") or []
                        pagination_meta = payload.get("pagination", {}) or {}
                        total_count = pagination_meta.get("totalCount")
                    elif isinstance(payload, list):
                        data_block = payload
                        total_count = None
                    else:
                        logger.warning("Unexpected payload type; stopping offset pagination")
                        break
                    batch_size = len(data_block)
                    if batch_size == 0:
                        logger.info(f"Empty batch at offset {offset}; ending.")
                        break
                    all_items.extend(data_block)
                    logger.debug(f"Fetched batch offset={offset} size={batch_size} accumulated={len(all_items)}")
                    if limit is not None and len(all_items) >= limit:
                        logger.info(f"Overall limit {limit} reached; stopping.")
                        all_items = all_items[:limit]
                        break
                    if total_count is not None and (offset + batch_size) >= total_count:
                        logger.info("Reached totalCount boundary; stopping.")
                        break
                    # Advance offset by batch_size (handles APIs with fixed or variable batch size)
                    offset += batch_size
                return all_items if all_items else None
        # --- Standard mode with backoff/throttle ---
        return _fetch_paginated_locations(
            urls, session, req_headers, limit, extra_params, extra_query,
            pagination_size, timeout, retries,
            throttle_seconds=throttle_seconds,
            backoff_base=backoff_base
        )

    # --- Non-paginated fetch ---
    last_err = None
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
                # Temporary Logging of sent request for Debugging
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

def _fetch_paginated_locations(
    urls: List[str], 
    session: requests.Session, 
    req_headers: dict, 
    limit: Optional[int], 
    extra_params: Optional[dict], 
    extra_query: Optional[dict],
    pagination_size: int,
    timeout: int,
    retries: int,
    throttle_seconds: float = 0.0,
    backoff_base: float = 0.0
) -> Optional[List[dict]]:
    """Fetch locations using offset pagination with 429 handling & backoff.
    Raises PaginationIncomplete if a page ultimately fails after retries (partial data retained)."""
    all_locations: List[dict] = []
    for url in urls:
        offset = 0
        total_fetched = 0
        page_count = 0
        logger.info(f"Starting paginated fetch from {url} (requested page size: {pagination_size}, throttle={throttle_seconds}s, backoff_base={backoff_base})")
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
                    # 429 handling
                    if r.status_code == 429:
                        retry_after_hdr = r.headers.get("Retry-After")
                        # Derive sleep duration
                        if retry_after_hdr:
                            try:
                                sleep_secs = float(retry_after_hdr)
                            except ValueError:
                                sleep_secs = (backoff_base or 1.5) * (attempt + 1)
                        else:
                            # exponential backoff + jitter
                            base = backoff_base or 1.5
                            sleep_secs = base * (attempt + 1) + random.uniform(0, 0.3)
                        logger.warning(f"429 Too Many Requests (page {page_count} attempt {attempt+1}); sleeping {sleep_secs:.2f}s")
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
                    logger.debug(f"Page {page_count}: got {fetched_this_page} (total {total_fetched}) offset {offset}")
                    offset += fetched_this_page
                    if limit is not None and total_fetched >= limit:
                        logger.info(f"Reached overall limit {limit}")
                        return all_locations[:limit]
                    # Throttle between successful pages if configured
                    if throttle_seconds > 0:
                        time.sleep(throttle_seconds)
                    break  # success -> exit attempt loop
                except Exception as e:
                    if attempt == retries:
                        logger.error(f"Page {page_count} failed after {retries+1} attempts: {e}")
                        # Raise incomplete pagination to allow caller to mark CPO as error
                        raise PaginationIncomplete(all_locations, f"Pagination incomplete at page {page_count}: {e}")
                    else:
                        # Generic error backoff
                        base = backoff_base or 1.0
                        sleep_secs = base * (attempt + 1) + random.uniform(0, 0.2)
                        logger.warning(f"Attempt {attempt+1} failed for page {page_count}: {e}; sleeping {sleep_secs:.2f}s before retry")
                        time.sleep(sleep_secs)
                        attempt += 1
            # continue to next page
        return all_locations
    logger.error("Pagination: no URLs processed successfully")
    return None

# -------- Normalisation --------
def normalise_locations(cpo_id: str, cpo_name: str, locations: list) -> tuple:
    sites, evses, conns = [], [], []
    for loc in locations or []:
        # Fallback: use 'name' if 'id' is missing
        site_id = str(loc.get("id") or loc.get("name") or "")
        site_rec = {
            "cpo_id": cpo_id,
            "cpo_name": cpo_name,
            "id": site_id,
            "name": loc.get("name"),
            "address": loc.get("address"),
            "city": loc.get("city"),
            "postal_code": loc.get("postal_code"),
            "country": loc.get("country"),
            "coordinates_lat": (loc.get("coordinates") or {}).get("latitude"),
            "coordinates_lon": (loc.get("coordinates") or {}).get("longitude"),
            "last_updated": loc.get("last_updated"),
            "opening_times": json.dumps(loc.get("opening_times"), ensure_ascii=False) if loc.get("opening_times") else None,
            "parking_type": loc.get("parking_type"),
            "owner": (loc.get("operator") or {}).get("name") or cpo_name,
            "charging_when_closed": loc.get("charging_when_closed"),
        }
        sites.append(site_rec)

        for evse in loc.get("evses", []) or []:
            # Fallback: use 'evse_id' or 'physical_reference' if 'uid' is missing
            evse_uid = str(
                evse.get("uid")
                or evse.get("evse_id")
                or evse.get("physical_reference")
                or ""
            )
            evse_rec = {
                "cpo_id": cpo_id,
                "location_id": site_id,
                "evse_uid": evse_uid,
                "status": evse.get("status"),
                "floor_level": evse.get("floor_level"),
                "physical_reference": evse.get("physical_reference"),
                "last_updated": evse.get("last_updated"),
                "capabilities": ",".join(evse.get("capabilities", []) or []),
            }
            evses.append(evse_rec)

            for c in evse.get("connectors", []) or []:
                conns.append({
                    "cpo_id": cpo_id,
                    "location_id": site_id,
                    "evse_uid": evse_uid,
                    "connector_id": str(c.get("id") or ""),
                    "standard": c.get("standard"),
                    "format": c.get("format"),
                    "power_type": c.get("power_type"),
                    "max_voltage": c.get("max_voltage"),
                    "max_amperage": c.get("max_amperage"),
                    "max_electric_power": c.get("max_electric_power"),
                    # NEW: explicit kW provided by some feeds (e.g., CPS)
                    "max_charge_rate": c.get("max_charge_rate"),
                    "tariff_ids": ",".join(c.get("tariff_ids", []) or []),
                    "last_updated": c.get("last_updated"),
                })

    sites_df = pd.DataFrame(sites)
    evses_df = pd.DataFrame(evses)
    conns_df = pd.DataFrame(conns)
    return sites_df, evses_df, conns_df

# -------- Derive/Infer site last_updated --------
def derive_site_last_updated_from_children(sites_df, evses_df, conns_df):
    # Prefer connector timestamps if present (usually the freshest)
    ts = conns_df[["location_id", "last_updated"]].dropna()
    if not ts.empty:
        ts["last_updated"] = pd.to_datetime(ts["last_updated"], errors="coerce", utc=True)
        agg = ts.groupby("location_id")["last_updated"].max().dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        sites_df = sites_df.merge(agg.rename("derived_last_updated"), left_on="id", right_index=True, how="left")
        # Fill site last_updated if missing
        sites_df["last_updated"] = sites_df["last_updated"].fillna(sites_df["derived_last_updated"])
        sites_df.drop(columns=["derived_last_updated"], inplace=True)
    return sites_df

# -------- Regional filter --------
def apply_region_filter(sites_df: pd.DataFrame, region_poly: Optional[Polygon]) -> pd.DataFrame:
    if region_poly is None or sites_df.empty:
        return sites_df
    mask = sites_df.apply(
        lambda r: point_in_region(
            lat=float(r["coordinates_lat"]) if pd.notna(r["coordinates_lat"]) else 999,
            lon=float(r["coordinates_lon"]) if pd.notna(r["coordinates_lon"]) else 999,
            poly=region_poly
        ), axis=1
    )
    return sites_df[mask].copy()

# -------- Power & Status Aggregation Helpers (enriched GeoJSON) --------
def _to_kw(row):
    """Per-connector kW from max_electric_power (W or kW) -> max_charge_rate (kW) -> V*A/1000."""
    p = row.get("max_electric_power")
    if pd.notna(p) and p:
        try:
            p = float(p)
            return round((p / 1000.0) if p >= 1000 else p, 1)
        except Exception:
            pass
    mcr = row.get("max_charge_rate")
    if pd.notna(mcr) and mcr:
        try:
            return round(float(mcr), 1)
        except Exception:
            pass
    v, a = row.get("max_voltage"), row.get("max_amperage")
    if pd.notna(v) and pd.notna(a) and v and a:
        try:
            return round((float(v) * float(a)) / 1000.0, 1)
        except Exception:
            return None
    return None

def _level_bucket(row):
    """7 buckets: DC_350+, DC_150-349, DC_45-149, DC_<45, AC_22kW, AC_<=7kW, Unknown."""
    kw = row.get("kw") or 0.0
    ptype = (row.get("power_type") or "").upper()
    if ptype == "DC":
        if kw >= 350:
            return "DC_350+"
        if kw >= 150:
            return "DC_150-349"
        if kw >= 45:
            return "DC_45-149"
        if kw > 0:
            return "DC_<45"
        return "Unknown"
    else:
        # AC: snap around 22 kW (feeds vary 20–24)
        if 20 <= kw <= 24:
            kw = 22.0
        if kw >= 8:
            return "AC_22kW"   # simple scheme: includes 11/22 kW
        if 0 < kw < 8:
            return "AC_<=7kW"
        return "Unknown"

def _status_bucket(evse_status: str) -> str:
    """Collapse EVSE statuses into site-centric buckets."""
    s = (evse_status or "").upper()
    if s == "PLANNED":
        return "Planned"
    if s == "REMOVED":
        return "Removed"
    if s in ("INOPERATIVE", "OUTOFORDER"):
        return "InOperative"
    if s == "UNKNOWN":
        return "Unknown"
    return "On Site"  # AVAILABLE/CHARGING/RESERVED/BLOCKED/OCCUPIED/etc.

def _dominant_level(by_level_row: Optional[pd.Series]) -> str:
    if by_level_row is None or by_level_row.sum() == 0:
        return "Unknown"
    top = by_level_row.sort_values(ascending=False)
    leaders = top[top == top.iloc[0]].index.tolist()
    return leaders[0] if leaders else "Unknown"

def _summary_hr(site_id, conns_df: pd.DataFrame) -> Optional[str]:
    """Human popup summary: '2×CCS (up to 50 kW), 4×Type 2 (up to 22 kW)'."""
    grp = conns_df[conns_df["location_id"].astype(str) == str(site_id)]
    if grp.empty:
        return None
    parts = []
    std_counts = grp.groupby("standard")["connector_id"].count().sort_values(ascending=False).head(3)
    for std, cnt in std_counts.items():
        key = str(std) if std is not None else ""
        label = HUMAN_STANDARD.get(key, key)
        kw_max = grp[grp["standard"] == std]["kw"].dropna()
        suffix = f" (up to {int(kw_max.max())} kW)" if not kw_max.empty else ""
        parts.append(f"{cnt}×{label}{suffix}")
    return ", ".join(parts) if parts else None

def _site_status_bucket(row: pd.Series) -> str:
    """Decide site status from bucket counts; treat EVSE-empty as Unknown."""
    if int(row.get("evse_rows", 0)) == 0:
        return "Unknown"
    if int(row.get("On Site", 0)) > 0:
        return "On Site"
    for k in ("InOperative", "Planned", "Removed", "Unknown"):
        if int(row.get(k, 0)) > 0:
            return k
    return "Unknown"
# -------- Safe type conversions for GeoJSON Export --------
def safe_int(val):
    try:
        return int(0 if pd.isna(val) else val)
    except Exception:
        return 0

def safe_float(val):
    try:
        return float(0 if pd.isna(val) else val)
    except Exception:
        return 0.0

# -------- Export --------
def dataframe_to_geojson(sites_df) -> dict:
    """Convert sites dataframe to GeoJSON format."""
    features = []
    
    # Determine coordinate columns (flexible naming)
    lat_col = None
    lon_col = None
    
    for col in sites_df.columns:
        if col.lower() in ['latitude', 'coordinates_lat', 'lat']:
            lat_col = col
        elif col.lower() in ['longitude', 'coordinates_lon', 'lon', 'lng']:
            lon_col = col
    
    if not lat_col or not lon_col:
        logger.warning("No valid coordinate columns found for GeoJSON export")
        return {"type": "FeatureCollection", "features": []}
    
    for _, row in sites_df.dropna(subset=[lat_col, lon_col]).iterrows():
        try:
            features.append({
                "type": "Feature",
                "properties": {
                    k: (row[k] if pd.notna(row[k]) else None) for k in sites_df.columns
                    if k not in [lat_col, lon_col]
                },
                "geometry": {
                    "type": "Point",
                    "coordinates": [float(row[lon_col]), float(row[lat_col])]
                }
            })
        except (ValueError, TypeError) as e:
            logger.warning(f"Skipping invalid coordinates for site {row.get('id', 'unknown')}: {e}")
    
    return {"type": "FeatureCollection", "features": features}

def export_outputs(sites_df, evses_df, conns_df, run_label: str):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    base = OUT_DIR / f"ocpi_{run_label}"

    # CSV outputs
    sites_df.to_csv(f"{base}_sites.csv", index=False, encoding="utf-8")
    evses_df.to_csv(f"{base}_evses.csv", index=False, encoding="utf-8")
    conns_df.to_csv(f"{base}_connectors.csv", index=False, encoding="utf-8")

    # Legacy GeoJSON
    try:
        features = []
        for _, row in sites_df.dropna(subset=["coordinates_lat", "coordinates_lon"]).iterrows():
            features.append({
                "type": "Feature",
                "properties": {
                    k: row[k] for k in sites_df.columns
                    if k not in ["coordinates_lat", "coordinates_lon"]
                },
                "geometry": {
                    "type": "Point",
                    "coordinates": [float(row["coordinates_lon"]), float(row["coordinates_lat"])]
                }
            })
        gj = {"type": "FeatureCollection", "features": features}
        with open(f"{base}_sites.geojson", "w", encoding="utf-8") as f:
            json.dump(gj, f, ensure_ascii=False)
    except Exception as e:
        logger.warning(f"GeoJSON export (legacy) failed: {e}")

    # Enriched GeoJSON
    try:
        conns_df = conns_df.copy()
        conns_df["kw"] = conns_df.apply(_to_kw, axis=1)
        conns_df["level_bucket"] = conns_df.apply(_level_bucket, axis=1)

        site_conn_stats = (conns_df.groupby("location_id")
            .agg(connectors_total=("connector_id", "count"),
                 max_kw=("kw", "max"),
                 avg_kw=("kw", "mean"))
            .reset_index())

        by_standard = conns_df.pivot_table(index="location_id", columns="standard",
                                           values="connector_id", aggfunc="count", fill_value=0)
        by_level = conns_df.pivot_table(index="location_id", columns="level_bucket",
                                        values="connector_id", aggfunc="count", fill_value=0)

        evses_df = evses_df.copy()
        evses_df["status_bucket"] = evses_df["status"].map(_status_bucket)
        status_buckets = evses_df.pivot_table(index="location_id", columns="status_bucket",
                                              values="evse_uid", aggfunc="count", fill_value=0)
        evse_counts_by_site = evses_df.groupby("location_id").size().rename("evse_rows")

        def _has_token(series, token): return series.fillna("").str.contains(token).any()
        caps = (evses_df.groupby("location_id")["capabilities"]
            .agg(lambda s: {
                "CREDIT_CARD_PAYABLE": _has_token(s, "CREDIT_CARD_PAYABLE"),
                "RFID_READER": _has_token(s, "RFID_READER"),
                "REMOTE_START_STOP_CAPABLE": _has_token(s, "REMOTE_START_STOP_CAPABLE"),
            }).reset_index())

        has_tariffs = (conns_df.assign(tar=conns_df["tariff_ids"].fillna(""))
            .groupby("location_id")["tar"].apply(lambda s: any(bool(x) for x in s))
            .rename("has_tariffs").reset_index())

        enriched = (sites_df
            .merge(site_conn_stats, left_on="id", right_on="location_id", how="left")
            .merge(by_standard, left_on="id", right_index=True, how="left")
            .merge(by_level, left_on="id", right_index=True, how="left")
            .merge(status_buckets, left_on="id", right_index=True, how="left")
            .merge(caps, left_on="id", right_on="location_id", how="left")
            .merge(has_tariffs, left_on="id", right_on="location_id", how="left")
            .merge(evse_counts_by_site, left_on="id", right_index=True, how="left"))

        # Fill NaNs for numeric fields to avoid int() errors
        for col in ("connectors_total", "max_kw", "avg_kw", "evse_rows"):
            if col in enriched.columns:
                enriched[col] = enriched[col].fillna(0)

        # Ensure missing status columns exist
        for k in ("On Site", "InOperative", "Planned", "Removed", "Unknown"):
            if k not in enriched.columns:
                enriched[k] = 0

        def _dom(id_):
            row = by_level.loc[id_] if id_ in by_level.index else None
            return _dominant_level(row)

        enriched["status_site_bucket"] = enriched.apply(_site_status_bucket, axis=1)
        enriched["dominant_level"] = enriched["id"].apply(_dom)
        enriched["style_fill"] = enriched["dominant_level"].map(COLOR_BY_LEVEL)
        enriched["style_stroke"] = enriched["status_site_bucket"].map(STROKE_BY_STATUS).fillna("Black")
        enriched["summary_hr"] = enriched["id"].apply(lambda sid: _summary_hr(sid, conns_df))

        # --- FLATTEN power buckets for QGIS legend/filter friendliness ---
        FOR_BUCKETS = ["DC_350+", "DC_150-349", "DC_45-149", "DC_<45", "AC_22kW", "AC_<=7kW", "Unknown"]
        for b in FOR_BUCKETS:
            if b not in enriched.columns:
                enriched[b] = 0  # ensure column exists even if pivot had no rows

        # (Optional) Short alias for power bucket
        if "power_bucket" not in enriched.columns:
            enriched["power_bucket"] = enriched["dominant_level"]

        # Build enriched GeoJSON
        features = []
        for _, r in enriched.dropna(subset=["coordinates_lat", "coordinates_lon"]).iterrows():
            
            props = {
                "cpo_id": r.get("cpo_id"),
                "cpo_name": r.get("cpo_name"),
                "location_id": r.get("id"),
                "name": r.get("name"),
                "address": r.get("address"),
                "city": r.get("city"),
                "postal_code": r.get("postal_code"),
                "country": r.get("country"),
                "last_updated": r.get("last_updated"),
                "evses_total": safe_int(r.get("evse_rows")),
                "connectors_total": safe_int(r.get("connectors_total")),
                "status_site_bucket": r.get("status_site_bucket"),
                "has_tariffs": bool(r.get("has_tariffs", False)),
                "max_kw": safe_int(r.get("max_kw")),
                "avg_kw": safe_float(r.get("avg_kw")),
                "dominant_level": r.get("dominant_level"),
                "style_fill": r.get("style_fill"),
                "style_stroke": r.get("style_stroke"),
                "summary_hr": r.get("summary_hr"),
                "status_bucket_counts": {k: safe_int(r.get(k)) for k in ("On Site", "InOperative", "Planned", "Removed", "Unknown")},
                "by_level": {k: safe_int(r.get(k)) for k in COLOR_BY_LEVEL.keys() if k in enriched.columns},
                "by_standard": {k: safe_int(r.get(k)) for k in HUMAN_STANDARD.keys() if k in enriched.columns}
            }
            # Add flat power-bucket counts as top-level attributes
            for b in ["DC_350+", "DC_150-349", "DC_45-149", "DC_<45", "AC_22kW", "AC_<=7kW", "Unknown"]:
                props[b] = safe_int(r.get(b))
            # Optional alias
            props["power_bucket"] = r.get("power_bucket")
            features.append({
                "type": "Feature",
                "properties": props,
                "geometry": {"type": "Point", "coordinates": [float(r["coordinates_lon"]), float(r["coordinates_lat"])]}
            })

        gj2 = {"type": "FeatureCollection", "features": features}
        with open(f"{base}_sites_enriched.geojson", "w", encoding="utf-8") as f:
            json.dump(gj2, f, ensure_ascii=False)
    except Exception as e:
        logger.warning(f"GeoJSON export (enriched) failed: {e}")

# -------- Data Quality Logging --------
def log_data_quality(sites_df, evses_df, conns_df, logger, echo_to_console: bool = False):
    # Counts of missing/fallback IDs
    s_missing = (sites_df["id"].isna() | (sites_df["id"] == "")).sum()
    e_missing = (evses_df["evse_uid"].isna() | (evses_df["evse_uid"] == "")).sum()
    c_missing = (conns_df["connector_id"].isna() | (conns_df["connector_id"] == "")).sum()

    # Referential integrity checks
    site_ids = set(sites_df["id"].astype(str))
    evse_fk_missing = (~evses_df["location_id"].astype(str).isin(site_ids)).sum()
    conn_fk_missing_site = (~conns_df["location_id"].astype(str).isin(site_ids)).sum()

    # Uniqueness checks
    evse_dupes = evses_df.duplicated(subset=["location_id", "evse_uid"]).sum()
    conn_dupes = conns_df.duplicated(subset=["location_id", "evse_uid", "connector_id"]).sum()

    lines = [
        "----- Data Quality Report -----",
        f"Sites: {len(sites_df):,}  Missing/fallback 'id': {s_missing:,}",
        f"EVSEs: {len(evses_df):,}  Missing/fallback 'evse_uid': {e_missing:,}",
        f"Connectors: {len(conns_df):,}  Missing/fallback 'connector_id': {c_missing:,}",
        f"FK: EVSE.location_id not in Sites: {evse_fk_missing:,}",
        f"FK: Connector.location_id not in Sites: {conn_fk_missing_site:,}",
        f"Uniqueness: Duplicate (location_id, evse_uid) in EVSEs: {evse_dupes:,}",
        f"Uniqueness: Duplicate (location_id, evse_uid, connector_id) in Connectors: {conn_dupes:,}",
        "-----------------------------------------------",
    ]
    msg = "\n".join(lines)
    logger.info(msg)
    if echo_to_console:
        print(msg)

# -------- Utilities --------
def _coerce_to_date_only(s: Optional[str]) -> Optional[str]:
    """Accepts YYYY-MM-DD or full ISO and returns YYYY-MM-DD."""
    if not s:
        return None
    try:
        # Try date-only
        return dt.datetime.strptime(s, "%Y-%m-%d").date().strftime("%Y-%m-%d")
    except Exception:
        pass
    try:
        # Parse ISO-like with time and coerce to date
        ts = pd.to_datetime(s, utc=True, errors="coerce")
        if pd.isna(ts):
            return None
        return ts.date().strftime("%Y-%m-%d")
    except Exception:
        return None

# -------- Main --------
# -------- Main per-CPO iteration --------
def process_single_cpo(cpo_row: dict, args, region_poly=None, secrets: Optional[dict] = None) -> dict:
    """
    Process a single CPO with full error isolation.
    Returns a result dict with success/failure info and data counts.
    """
    cpo_id = cpo_row["operatorId"]
    cpo_name = cpo_row["operator_name"]
    ocpi_base = cpo_row.get("ocpi_base")
    
    result = {
        "cpo_id": cpo_id,
        "cpo_name": cpo_name,
        "success": False,
        "sites": 0,
        "evses": 0,
        "connectors": 0,
        "error": None
    }
    
    try:        
        if not ocpi_base:
            result["error"] = "OCPI base URL unknown"
            logger.warning(f"[{cpo_id}] Skipping - OCPI base unknown.")
            return result
        
        # Always log CPO processing start
        print(f"→ Processing CPO: {cpo_id} ({cpo_name})")
        logger.info(f"[{cpo_id}] Processing operator: {cpo_name}")
        
        # Build request parameters with authentication
        headers = None
        extra_query = None
        raw_url = cpo_row.get("raw_url", False)
        enable_pagination = cpo_row.get("enable_pagination", False)
        pagination_size = cpo_row.get("pagination_size", 1000)
        pagination_mode = cpo_row.get("pagination_mode", "standard")
        # NEW: read throttle & backoff
        throttle_seconds = cpo_row.get("throttle_seconds", 0.0)
        backoff_base = cpo_row.get("backoff_base", 0.0)
        
        if secrets:
            # Build headers with secret resolution
            header_config = cpo_row.get("headers")
            logger.debug(f"[{cpo_id}] Raw header_config type: {type(header_config)}, value: {header_config}")
            if header_config and not pd.isna(header_config):
                # Pandas may store dicts as objects, ensure it's a dict
                if not isinstance(header_config, dict):
                    logger.warning(f"[{cpo_id}] header_config is not a dict, got {type(header_config)}")
                else:
                    headers = {}
                    for key, value in header_config.items():
                        if isinstance(value, str):
                            resolved_value = resolve_placeholders(value, secrets)
                            headers[key] = resolved_value
                            logger.debug(f"[{cpo_id}] Resolved header {key}: {value} -> {resolved_value[:20]}...")
                        else:
                            headers[key] = value
            
            # Build query parameters with secret resolution
            query_config = cpo_row.get("query_params", {})
            if query_config:
                extra_query = {}
                for key, value in query_config.items():
                    if isinstance(value, str):
                        extra_query[key] = resolve_placeholders(value, secrets)
                    else:
                        extra_query[key] = value

        # Determine limit for testing
        limit = None
        if args.limit:
            limit = args.limit
        elif not args.no_limit:
            limit = DEFAULT_LIMIT        # Cache path
        cache_path = CACHE_DIR / f"{cpo_id}_locations.json"

        # Determine if we should use cache or fetch
        use_cache = False
        cache_age_info = ""
        
        if args.use_cache and cache_path.exists():
            if args.upd_cache is not None:
                # Check cache age if --upd-cache is specified
                if is_cache_fresh(cache_path, args.upd_cache):
                    use_cache = True
                    cache_age_seconds = dt.datetime.now().timestamp() - cache_path.stat().st_mtime
                    cache_age_days = cache_age_seconds / (24 * 3600)
                    cache_age_info = f" (age: {cache_age_days:.1f} days, limit: {args.upd_cache} days)"
                else:
                    cache_age_seconds = dt.datetime.now().timestamp() - cache_path.stat().st_mtime
                    cache_age_days = cache_age_seconds / (24 * 3600)
                    cache_age_info = f" (age: {cache_age_days:.1f} days > limit: {args.upd_cache} days, refreshing)"
            else:
                # No age check, use cache if it exists
                use_cache = True

        # Fetch or load from cache
        if use_cache:
            print(f"  Using cache{cache_age_info}")
            logger.info(f"[{cpo_id}] Using cached data from {cache_path}{cache_age_info}")
            with open(cache_path, "r", encoding="utf-8") as f:
                locs = json.load(f)
        else:
            print(f"  Fetching from API...")
            logger.info(f"[{cpo_id}] Fetching from {ocpi_base}")
            
            # Build extra params for delta mode
            extra_params = {}            
            if args.since:
                extra_params["date_from"] = args.since
            elif not args.no_since:
                # Default delta lookback
                since_dt = dt.datetime.now(dt.UTC) - dt.timedelta(hours=DEFAULT_SINCE_HOURS)
                extra_params["date_from"] = since_dt.isoformat().replace('+00:00', 'Z')
            
            if args.until:
                extra_params["date_to"] = args.until
            
            locs = fetch_ocpi_locations(
                ocpi_base, 
                headers=headers, 
                limit=limit,
                extra_params=extra_params,
                extra_query=extra_query,
                raw_url=raw_url,
                enable_pagination=enable_pagination,
                pagination_size=pagination_size,
                pagination_mode=pagination_mode,
                throttle_seconds=throttle_seconds,
                backoff_base=backoff_base,
            )
            save_json(cache_path, locs or {"error": "no_data"})

        if not locs or (isinstance(locs, dict) and "error" in locs):
            result["error"] = "No locations returned from API"
            logger.warning(f"[{cpo_id}] No locations returned.")
            return result

        # Normalise
        # Ensure list of locations (versions negotiation or unusual wrapper dicts)
        loc_list = []
        if isinstance(locs, list):
            loc_list = locs
        elif isinstance(locs, dict):
            for _k in ("data", "locations", "items"):
                _v = locs.get(_k)
                if isinstance(_v, list):
                    loc_list = _v
                    break
        sites_df, evses_df, conns_df = normalise_locations(cpo_id, cpo_name, loc_list)
        sites_df = derive_site_last_updated_from_children(sites_df, evses_df, conns_df)

        # Region filter
        if region_poly:
            sites_df = apply_region_filter(sites_df, region_poly)
            keep_ids = set(sites_df["id"].astype(str))
            evses_df = evses_df[evses_df["location_id"].astype(str).isin(keep_ids)]
            conns_df = conns_df[conns_df["location_id"].astype(str).isin(keep_ids)]

        # Export per-CPO outputs
        run_label = f"{RUN_TS}_{cpo_id}"
        export_cpo_outputs(sites_df, evses_df, conns_df, cpo_id, run_label)
        log_data_quality(sites_df, evses_df, conns_df, logger)

        # Update result
        result.update({
            "success": True,
            "sites": len(sites_df),
            "evses": len(evses_df),
            "connectors": len(conns_df)
        })
        
        # Always log completion
        print(f"✓ Completed {cpo_id}: {len(sites_df)} sites, {len(evses_df)} EVSEs, {len(conns_df)} connectors")
        logger.info(f"[{cpo_id}] Done. Sites: {len(sites_df)} EVSEs: {len(evses_df)} Connectors: {len(conns_df)}")
        
        # Store data for potential aggregation
        result["data"] = (sites_df, evses_df, conns_df)
        
    except PaginationIncomplete as pe:
        result["error"] = pe.message
        logger.error(f"[{cpo_id}] Pagination incomplete: {pe.message}")
        # Persist partial data for inspection
        save_json(CACHE_DIR / f"{cpo_id}_locations_partial.json", pe.partial_data)
        if not args.continue_on_error:
            # propagate if strict mode
            raise
    except Exception as e:
        result["error"] = str(e)
        logger.error(f"[{cpo_id}] Error processing: {e}", exc_info=True)
        
        if not args.continue_on_error:
            raise
    
    return result


def export_cpo_outputs(sites_df, evses_df, conns_df, cpo_id: str, run_label: str) -> None:
    """Export per-CPO output files with CPO-specific naming."""
    cpo_dir = OUT_DIR / cpo_id
    cpo_dir.mkdir(parents=True, exist_ok=True)
    
    # Extract timestamp from run_label (format: TIMESTAMP_CPO_ID)
    timestamp = run_label.split('_')[0]
    
    # Per-CPO CSV exports
    sites_df.to_csv(cpo_dir / f"{cpo_id}_sites_{timestamp}.csv", index=False, encoding="utf-8")
    evses_df.to_csv(cpo_dir / f"{cpo_id}_evses_{timestamp}.csv", index=False, encoding="utf-8")
    conns_df.to_csv(cpo_dir / f"{cpo_id}_connectors_{timestamp}.csv", index=False, encoding="utf-8")
    
    # Per-CPO GeoJSON exports (basic and enriched)
    if not sites_df.empty and "coordinates_lat" in sites_df.columns and "coordinates_lon" in sites_df.columns:
        # Basic GeoJSON
        sites_geojson = dataframe_to_geojson(sites_df)
        save_json(cpo_dir / f"{cpo_id}_sites_{timestamp}.geojson", sites_geojson)
        
        # Enriched GeoJSON (same as aggregated but for single CPO)
        try:
            # Create enriched version for per-CPO outputs
            conns_enriched = conns_df.copy()
            conns_enriched["kw"] = conns_enriched.apply(_to_kw, axis=1)
            conns_enriched["level_bucket"] = conns_enriched.apply(_level_bucket, axis=1)

            site_conn_stats = (conns_enriched.groupby("location_id")
                .agg(connectors_total=("connector_id", "count"),
                     max_kw=("kw", "max"),
                     avg_kw=("kw", "mean"))
                .reset_index())

            by_standard = conns_enriched.pivot_table(index="location_id", columns="standard",
                                               values="connector_id", aggfunc="count", fill_value=0)
            by_level = conns_enriched.pivot_table(index="location_id", columns="level_bucket",
                                            values="connector_id", aggfunc="count", fill_value=0)

            evses_enriched = evses_df.copy()
            evses_enriched["status_bucket"] = evses_enriched["status"].map(_status_bucket)
            status_buckets = evses_enriched.pivot_table(index="location_id", columns="status_bucket",
                                                  values="evse_uid", aggfunc="count", fill_value=0)
            evse_counts_by_site = evses_enriched.groupby("location_id").size().rename("evse_rows")

            def _has_token(series, token): return series.fillna("").str.contains(token).any()
            caps = (evses_enriched.groupby("location_id")["capabilities"]
                .agg(lambda s: {
                    "CREDIT_CARD_PAYABLE": _has_token(s, "CREDIT_CARD_PAYABLE"),
                    "RFID_READER": _has_token(s, "RFID_READER"),
                    "REMOTE_START_STOP_CAPABLE": _has_token(s, "REMOTE_START_STOP_CAPABLE"),
                }).reset_index())

            has_tariffs = (conns_enriched.assign(tar=conns_enriched["tariff_ids"].fillna(""))
                .groupby("location_id")["tar"].apply(lambda s: any(bool(x) for x in s))
                .rename("has_tariffs").reset_index())

            enriched = (sites_df
                .merge(site_conn_stats, left_on="id", right_on="location_id", how="left")
                .merge(by_standard, left_on="id", right_index=True, how="left")
                .merge(by_level, left_on="id", right_index=True, how="left")
                .merge(status_buckets, left_on="id", right_index=True, how="left")
                .merge(caps, left_on="id", right_on="location_id", how="left")
                .merge(has_tariffs, left_on="id", right_on="location_id", how="left")
                .merge(evse_counts_by_site, left_on="id", right_index=True, how="left"))

            # Fill NaNs for numeric fields
            for col in ("connectors_total", "max_kw", "avg_kw", "evse_rows"):
                if col in enriched.columns:
                    enriched[col] = enriched[col].fillna(0)

            # Ensure missing status columns exist
            for k in ("On Site", "InOperative", "Planned", "Removed", "Unknown"):
                if k not in enriched.columns:
                    enriched[k] = 0

            def _dom(id_):
                row = by_level.loc[id_] if id_ in by_level.index else None
                return _dominant_level(row)

            enriched["status_site_bucket"] = enriched.apply(_site_status_bucket, axis=1)
            enriched["dominant_level"] = enriched["id"].apply(_dom)
            enriched["style_fill"] = enriched["dominant_level"].map(COLOR_BY_LEVEL)
            enriched["style_stroke"] = enriched["status_site_bucket"].map(STROKE_BY_STATUS).fillna("Black")
            enriched["summary_hr"] = enriched["id"].apply(lambda sid: _summary_hr(sid, conns_enriched))

            # --- FLATTEN power buckets for QGIS legend/filter friendliness ---
            FOR_BUCKETS = ["DC_350+", "DC_150-349", "DC_45-149", "DC_<45", "AC_22kW", "AC_<=7kW", "Unknown"]
            for b in FOR_BUCKETS:
                if b not in enriched.columns:
                    enriched[b] = 0

            # (Optional) Short alias for power bucket
            if "power_bucket" not in enriched.columns:
                enriched["power_bucket"] = enriched["dominant_level"]

            # Build enriched GeoJSON with CPO identification
            features = []
            for _, r in enriched.dropna(subset=["coordinates_lat", "coordinates_lon"]).iterrows():
                props = {
                    "cpo_id": r.get("cpo_id"),
                    "cpo_name": r.get("cpo_name"),
                    "location_id": r.get("id"),
                    "name": r.get("name"),
                    "address": r.get("address"),
                    "city": r.get("city"),
                    "postal_code": r.get("postal_code"),
                    "country": r.get("country"),
                    "last_updated": r.get("last_updated"),
                    "evses_total": safe_int(r.get("evse_rows")),
                    "connectors_total": safe_int(r.get("connectors_total")),
                    "status_site_bucket": r.get("status_site_bucket"),
                    "has_tariffs": bool(r.get("has_tariffs", False)),
                    "max_kw": safe_int(r.get("max_kw")),
                    "avg_kw": safe_float(r.get("avg_kw")),
                    "dominant_level": r.get("dominant_level"),
                    "style_fill": r.get("style_fill"),
                    "style_stroke": r.get("style_stroke"),
                    "summary_hr": r.get("summary_hr"),
                    "status_bucket_counts": {k: safe_int(r.get(k)) for k in ("On Site", "InOperative", "Planned", "Removed", "Unknown")},
                    "by_level": {k: safe_int(r.get(k)) for k in COLOR_BY_LEVEL.keys() if k in enriched.columns},
                    "by_standard": {k: safe_int(r.get(k)) for k in HUMAN_STANDARD.keys() if k in enriched.columns}
                }
                # Add flat power-bucket counts as top-level attributes
                for b in ["DC_350+", "DC_150-349", "DC_45-149", "DC_<45", "AC_22kW", "AC_<=7kW", "Unknown"]:
                    props[b] = safe_int(r.get(b))
                # Optional alias
                props["power_bucket"] = r.get("power_bucket")
                features.append({
                    "type": "Feature",
                    "properties": props,
                    "geometry": {"type": "Point", "coordinates": [float(r["coordinates_lon"]), float(r["coordinates_lat"])]}
                })

            enriched_geojson = {"type": "FeatureCollection", "features": features}
            save_json(cpo_dir / f"{cpo_id}_sites_{timestamp}_enriched.geojson", enriched_geojson)
            
        except Exception as e:
            logger.warning(f"[{cpo_id}] Enriched GeoJSON export failed: {e}")


def main():
    parser = argparse.ArgumentParser(description="Fetch and normalise UK OCPI chargepoint data.")
    parser.add_argument("--network", help="Filter by operator name or CPO ID (exact/substring match).")
    parser.add_argument("--region", help="Region name to filter by (must exist in config/regions.geojson).")
    parser.add_argument("--use-cache", action="store_true", help="Use cached JSON if available instead of fetching.")
    parser.add_argument("--upd-cache", type=int, metavar="DAYS", help="Update cache if older than specified days (e.g., --upd-cache 14).")
    # REMOVED: --per-cpo-only (aggregation now handled by Collate_qgis_data.py)
    parser.add_argument("--continue-on-error", action="store_true", help="Continue processing other CPOs if one fails.")
    parser.add_argument("--dry-run", action="store_true", help="Discover operators only; skip fetch.")
    parser.add_argument("--verbosity", "-v", action="count", default=0, help="Increase log verbosity (-v, -vv).")
    
    # Testing and delta mode options
    parser.add_argument("--limit", type=int, help="Limit number of locations per CPO for testing.")
    parser.add_argument("--no-limit", action="store_true", help="Remove default testing limit.")
    parser.add_argument("--since", help="ISO date/time string for delta mode (e.g., '2024-01-01T00:00:00Z').")
    parser.add_argument("--until", help="ISO date/time string for delta mode end (e.g., '2024-02-01T00:00:00Z').")
    parser.add_argument("--no-since", action="store_true", help="Disable default delta mode lookback.")
    args = parser.parse_args()

    log_path = setup_logging(args.verbosity)
    logger.info(f"Run started: {RUN_TS} log: {log_path}")

    # Load secrets for authentication
    secrets = load_secrets(CONFIG_DIR / "secrets.yml")
    logger.info(f"Loaded {len(secrets)} secret entries")

    # Load EV Roam + overrides
    print("Loading CPO directory from EV Roam...")
    items = fetch_evroam_register()
    ops_df = filter_evroam_uk_operators(items)
    overrides = load_yaml(CONFIG_DIR / "cpo_overrides.yml")
    source_df = build_cpo_source_table(ops_df, overrides)
    print(f"Discovered {len(source_df)} CPOs")

    # Optional filter by network
    if args.network:
        n = args.network.lower()
        source_df = source_df[
            source_df["operator_name"].str.lower().str.contains(n, na=False) |
            source_df["operatorId"].str.lower().str.contains(n, na=False)
        ].copy()
        logger.info(f"Operator filter '{args.network}' -> {len(source_df)} candidate(s)")
        print(f"Filtered to {len(source_df)} CPO(s) matching '{args.network}'")

    # Dry-run mode
    if args.dry_run:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        out = OUT_DIR / f"discovery_{RUN_TS}.csv"
        source_df.to_csv(out, index=False, encoding="utf-8")
        print(f"Dry-run complete. Discovery table saved to: {out}")
        logger.info(f"Discovery only. Wrote {out}")
        return

    # Prepare cache directory
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Optional region filter
    regions = {}
    region_poly = None
    if args.region:
        regions = load_regions(CONFIG_DIR / "regions.geojson")
        if args.region in regions:
            region_poly = regions[args.region]
            print(f"Applying region filter: {args.region}")
        else:
            logger.warning(f"Region '{args.region}' not found; skipping region filter.")

    # Process each CPO individually with error isolation
    print(f"\nProcessing {len(source_df)} CPO(s)...")
    print("=" * 60)
    results = []
    all_sites = []
    all_evses = []
    all_conns = []
    
    for _, row in source_df.iterrows():
        result = process_single_cpo(row.to_dict(), args, region_poly, secrets)
        results.append(result)
        
        # Collect data for aggregation if successful (aggregation moved to collate step, retain lists if future use needed)
        if result["success"] and "data" in result:
            sites_df, evses_df, conns_df = result["data"]
            all_sites.append(sites_df)
            all_evses.append(evses_df)
            all_conns.append(conns_df)

    # Summary reporting
    successful = [r for r in results if r["success"]]
    failed = [r for r in results if not r["success"]]
    
    total_sites = sum(r["sites"] for r in successful)
    total_evses = sum(r["evses"] for r in successful)  
    total_connectors = sum(r["connectors"] for r in successful)
    
    print(f"\n=== Processing Summary ===")
    print(f"CPOs processed: {len(results)}")
    print(f"Successful: {len(successful)}")
    print(f"Failed: {len(failed)}")
    print(f"Total sites: {total_sites}")
    print(f"Total EVSEs: {total_evses}")
    print(f"Total connectors: {total_connectors}")
    
    logger.info(f"Processing complete: {len(successful)}/{len(results)} CPOs successful")
    logger.info(f"Total data: {total_sites} sites, {total_evses} EVSEs, {total_connectors} connectors")
    
    if failed:
        logger.warning(f"Failed CPOs ({len(failed)}):")
        for r in failed:
            logger.warning(f"  {r['cpo_id']}: {r['error']}")

    # Aggregated output generation removed. Use Collate_qgis_data.py after runs to build aggregated CSV/basic/enriched GeoJSON.
    # if not args.per_cpo_only and all_sites:  (deprecated)
    #     pass

    summary_path = OUT_DIR / f"processing_summary_{RUN_TS}.json"
    clean_results = []
    for r in results:
        clean_r = r.copy()
        if "data" in clean_r:
            del clean_r["data"]  # Remove DataFrames which aren't JSON serializable
        clean_results.append(clean_r)
    
    summary = {
        "run_timestamp": RUN_TS,
        "total_cpos": len(results),
        "successful_cpos": len(successful),
        "failed_cpos": len(failed),
        "total_sites": total_sites,
        "total_evses": total_evses,
        "total_connectors": total_connectors,
        "results": clean_results
    }
    save_json(summary_path, summary)
    
    print(f"\n=== Run Complete ===")
    print(f"Summary: {summary_path}")
    print(f"Outputs: {OUT_DIR.resolve()}")
    print(f"Log: {log_path}")
    logger.info(f"Processing summary saved to: {summary_path}")
    logger.info(f"All outputs in: {OUT_DIR.resolve()}")

if __name__ == "__main__":
    main()