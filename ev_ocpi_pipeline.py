# ev_ocpi_pipeline.py
# Python 3.10+
import argparse
import datetime as dt
import json
import logging
import os
import sys
from pathlib import Path
from typing import List, Optional

import pandas as pd  # retained: DataFrame-based processing requirement

# Refactored module imports
# Unused constant imports removed (used internally by enrichment/constants modules)
# from constants import POWER_BUCKETS  # not needed here
from constants import COLOR_BY_LEVEL, STROKE_BY_STATUS, HUMAN_STANDARD, EVROAM_API, OCPI_LOCATIONS_SUFFIX, DEFAULT_HEADERS
from enrichment import build_enriched_geojson
from logging_config import setup_logging
from pipeline_secrets import load_pipeline_secrets as load_secrets, resolve_pipeline_placeholders as resolve_placeholders
from discovery import fetch_evroam_register, filter_evroam_uk_operators, build_cpo_source_table, load_yaml
from regions import load_regions, apply_region_filter
from fetch import fetch_ocpi_locations, FetchPaginationIncomplete as PaginationIncomplete, VersionsNegotiationError
from pagination import PaginationIncomplete as CorePaginationIncomplete, DataEmptyError
# Note: VersionsNegotiationError defined in fetch.py if needed for specialised handling
from normalise import normalise_locations, normalise_ampeco_locations, derive_site_last_updated_from_children
from quality import log_data_quality
from results import CPOResult, RunResult
# Tesla temporary data source (until official OCPI feed available)
from fetch_tesla import fetch_tesla_superchargers, filter_uk_sites
from normalise_tesla import normalise_tesla_locations, CPO_ID_PUBLIC as TESLA_CPO_ID_PUBLIC, CPO_ID_PRIVATE as TESLA_CPO_ID_PRIVATE

# Testing defaults
# DEFAULT_LIMIT = 1000 # Removed: handled via command-line args only
DEFAULT_SINCE_HOURS = 72

# Runtime constants
RUN_TS = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CACHE_DIR = DATA_DIR / "cache"
OUT_DIR = DATA_DIR / "output"
LOG_DIR = BASE_DIR / "logs"
CONFIG_DIR = BASE_DIR / "config"

logger = logging.getLogger("pipeline")

# ---- Removed unused local helpers (Phase 3 cleanup) ----
# Removed: ocpi_to_ocm_level, normalise_connectors_to_ocm (unused; mapping now deferred)
# Removed: _load_local_locations (handled in fetch.py)
# Removed: _coerce_to_date_only (unused)
# Removed: SECRET_PATTERN & placeholder logic (handled by pipeline_secrets.py)
# Removed: imports for requests, yaml, shapely, urllib.parse, re, time, random (no longer used here)

# ---- Utility persistence ----

def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)

def is_cache_fresh(cache_path: Path, max_age_days: int) -> bool:
    if not cache_path.exists():
        return False
    try:
        cache_mtime = cache_path.stat().st_mtime
        cache_age_seconds = dt.datetime.now().timestamp() - cache_mtime
        cache_age_days = cache_age_seconds / (24 * 3600)
        return cache_age_days <= max_age_days
    except Exception as e:
        logger.warning(f"Could not check cache age for {cache_path}: {e}")
        return False

# ---- GeoJSON export helpers ----

def dataframe_to_geojson(sites_df: pd.DataFrame) -> dict:
    features = []
    lat_col, lon_col = None, None
    for col in sites_df.columns:
        cl = col.lower()
        if cl in ("latitude", "coordinates_lat", "lat"):
            lat_col = col
        elif cl in ("longitude", "coordinates_lon", "lon", "lng"):
            lon_col = col
    if not lat_col or not lon_col:
        logger.warning("No valid coordinate columns found for GeoJSON export")
        return {"type": "FeatureCollection", "features": []}
    for _, row in sites_df.dropna(subset=[lat_col, lon_col]).iterrows():
        try:
            features.append({
                "type": "Feature",
                "properties": {k: (row[k] if pd.notna(row[k]) else None) for k in sites_df.columns if k not in [lat_col, lon_col]},
                "geometry": {"type": "Point", "coordinates": [float(row[lon_col]), float(row[lat_col])]},
            })
        except (ValueError, TypeError) as e:
            logger.warning(f"Skipping invalid coordinates for site {row.get('id', 'unknown')}: {e}")
    return {"type": "FeatureCollection", "features": []}

def export_cpo_outputs(sites_df: pd.DataFrame, evses_df: pd.DataFrame, conns_df: pd.DataFrame, cpo_id: str, run_label: str) -> None:
    cpo_dir = OUT_DIR / cpo_id
    cpo_dir.mkdir(parents=True, exist_ok=True)
    timestamp = run_label.split('_')[0]
    sites_df.to_csv(cpo_dir / f"{cpo_id}_sites_{timestamp}.csv", index=False, encoding="utf-8")
    evses_df.to_csv(cpo_dir / f"{cpo_id}_evses_{timestamp}.csv", index=False, encoding="utf-8")
    conns_df.to_csv(cpo_dir / f"{cpo_id}_connectors_{timestamp}.csv", index=False, encoding="utf-8")
    if not sites_df.empty and "coordinates_lat" in sites_df.columns and "coordinates_lon" in sites_df.columns:
        sites_geojson = dataframe_to_geojson(sites_df)
        save_json(cpo_dir / f"{cpo_id}_sites_{timestamp}.geojson", sites_geojson)
        try:
            enriched_geojson = build_enriched_geojson(sites_df, evses_df, conns_df)
            save_json(cpo_dir / f"{cpo_id}_sites_{timestamp}_enriched.geojson", enriched_geojson)
        except Exception as e:
            logger.warning(f"[{cpo_id}] Enriched GeoJSON export failed: {e}")

# ---- Core processing ----

def process_single_cpo(cpo_row: dict, args, region_poly=None, secrets: Optional[dict] = None) -> CPOResult:
    cpo_id = cpo_row["operatorId"]
    cpo_name = cpo_row["operator_name"]
    ocpi_base = cpo_row.get("ocpi_base")
    result = CPOResult(cpo_id=cpo_id, cpo_name=cpo_name, success=False)
    try:
        if not ocpi_base:
            result.error = "OCPI base URL unknown"
            logger.warning(f"[{cpo_id}] Skipping - OCPI base unknown.")
            return result
        print(f"-> Processing CPO: {cpo_id} ({cpo_name})")
        logger.info(f"[{cpo_id}] Processing operator: {cpo_name}")
        headers = None
        extra_query = None
        raw_url = cpo_row.get("raw_url", False)
        enable_pagination = cpo_row.get("enable_pagination", False)
        pagination_size = cpo_row.get("pagination_size", 1000)
        pagination_mode = cpo_row.get("pagination_mode", "standard")
        throttle_seconds = cpo_row.get("throttle_seconds", 0.0)
        backoff_base = cpo_row.get("backoff_base", 0.0)
        if secrets:
            header_config = cpo_row.get("headers")
            logger.debug(f"[{cpo_id}] Raw header_config type: {type(header_config)}, value: {header_config}")
            if header_config and not pd.isna(header_config):
                if not isinstance(header_config, dict):
                    logger.warning(f"[{cpo_id}] header_config is not a dict, got {type(header_config)}")
                else:
                    headers = {}
                    for key, value in header_config.items():
                        if isinstance(value, str):
                            try:
                                resolved = resolve_placeholders(value, secrets)
                                headers[key] = resolved
                                # ✅ ADD: Log resolution (redact sensitive values)
                                if key.lower() == "authorization":
                                    logger.debug(f"[{cpo_id}] Resolved {key}: Token {resolved.split()[-1][:8]}... (length: {len(resolved)})")
                                else:
                                    logger.debug(f"[{cpo_id}] Resolved {key}: {resolved}")
                            except KeyError as ke:
                                logger.warning(f"[{cpo_id}] Placeholder resolution failed for {key}: {ke}")
                                headers[key] = value
                        else:
                            headers[key] = value
                    
                    # ✅ ADD: Log final headers (redacted)
                    safe_headers = {k: (f"Token {v.split()[-1][:8]}..." if k.lower() == "authorization" else v) 
                                   for k, v in headers.items()}
                    logger.info(f"[{cpo_id}] Request headers prepared: {safe_headers}")
        
        query_config = cpo_row.get("query_params", {})
        if query_config:
            extra_query = {}
            for key, value in query_config.items():
                if isinstance(value, str):
                    try:
                        extra_query[key] = resolve_placeholders(value, secrets if secrets is not None else {})
                    except KeyError as ke:
                        logger.warning(f"[{cpo_id}] Query placeholder resolution failed for {key}: {ke}")
                        extra_query[key] = value
                else:
                    extra_query[key] = value
        limit = None
        if args.limit:
            limit = args.limit
        # REMOVED: Default Limit for testing    
        #elif not args.no_limit:
        #    limit = DEFAULT_LIMIT
        cache_path = CACHE_DIR / f"{cpo_id}_locations.json"
        use_cache = False
        cache_age_info = ""
        if args.use_cache and cache_path.exists():
            if args.upd_cache is not None:
                if is_cache_fresh(cache_path, args.upd_cache):
                    use_cache = True
                    cache_age_seconds = dt.datetime.now().timestamp() - cache_path.stat().st_mtime
                    cache_age_days = cache_age_seconds / (24 * 3600)
                    cache_age_info = f" (age: {cache_age_days:.1f} days, limit: {args.upd_cache} days)"
                else:
                    cache_age_seconds = dt.datetime.now().timestamp() - cache_path.stat().st_mtime
                    cache_age_days = (cache_age_seconds / (24 * 3600))
                    cache_age_info = f" (age: {cache_age_days:.1f} days > limit: {args.upd_cache} days, refreshing)"
            else:
                use_cache = True
        if use_cache:
            print(f"  Using cache{cache_age_info}")
            logger.info(f"[{cpo_id}] Using cached data from {cache_path}{cache_age_info}")
            with open(cache_path, "r", encoding="utf-8") as f:
                locs = json.load(f)
        else:
            print("  Fetching from API...")
            logger.info(f"[{cpo_id}] Fetching from {ocpi_base}")
            extra_params = {}
            if args.since:
                extra_params["date_from"] = args.since
            elif not args.no_since:
                since_dt = dt.datetime.now(dt.UTC) - dt.timedelta(hours=DEFAULT_SINCE_HOURS)
                extra_params["date_from"] = since_dt.isoformat().replace('+00:00', 'Z')
            if args.until:
                extra_params["date_to"] = args.until
            logger.info(f"[{cpo_id}] Calling fetch_ocpi_locations with instavolt_registration={cpo_id == 'GB-INS' and ocpi_base.rstrip('/').endswith('/versions')}")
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
                propagate_version_error=False,
                instavolt_registration=(cpo_id == "GB-INS" and ocpi_base.rstrip('/').endswith('/versions')),
                reset_credentials=args.reset_instavolt_credentials if cpo_id == "GB-INS" else False,            )
            # ✅ ADD: Log result summary
            if locs:
                logger.info(f"[{cpo_id}] fetch_ocpi_locations returned {len(locs) if isinstance(locs, list) else 'dict/unknown'} location(s)")
            else:
                logger.warning(f"[{cpo_id}] fetch_ocpi_locations returned None or empty")
            save_json(cache_path, locs or {"error": "no_data"})
        if not locs or (isinstance(locs, dict) and "error" in locs):
            result.error = "No locations returned from API"
            logger.warning(f"[{cpo_id}] No locations returned.")
            return result
        loc_list = []
        if isinstance(locs, list):
            loc_list = locs
        elif isinstance(locs, dict):
            for _k in ("data", "locations", "items"):
                _v = locs.get(_k)
                if isinstance(_v, list):
                    loc_list = _v
                    break
        
        # Route to AMPECO-specific normalizer if pagination_mode is "ampeco"
        if pagination_mode == "ampeco":
            logger.info(f"[{cpo_id}] Using AMPECO normalizer")
            sites_df, evses_df, conns_df = normalise_ampeco_locations(cpo_id, cpo_name, loc_list)
        else:
            sites_df, evses_df, conns_df = normalise_locations(cpo_id, cpo_name, loc_list)
        
        sites_df = derive_site_last_updated_from_children(sites_df, evses_df, conns_df)
        if region_poly:
            sites_df = apply_region_filter(sites_df, region_poly)
            keep_ids = set(sites_df["id"].astype(str))
            evses_df = evses_df[evses_df["location_id"].astype(str).isin(keep_ids)]
            conns_df = conns_df[conns_df["location_id"].astype(str).isin(keep_ids)]
        run_label = f"{RUN_TS}_{cpo_id}"
        export_cpo_outputs(sites_df, evses_df, conns_df, cpo_id, run_label)
        log_data_quality(sites_df, evses_df, conns_df, logger)
        result.success = True        
        result.sites = len(sites_df)
        result.evses = len(evses_df)
        result.connectors = len(conns_df)
        result.data = (sites_df, evses_df, conns_df)
        print(f"[OK] Completed {cpo_id}: {result.sites} sites, {result.evses} EVSEs, {result.connectors} connectors")
        logger.info(f"[{cpo_id}] Done. Sites: {result.sites} EVSEs: {result.evses} Connectors: {result.connectors}")
    except VersionsNegotiationError as ve:
        result.error = f"Version negotiation failed: {ve}" if str(ve) else "Version negotiation failed"
        logger.error(f"[{cpo_id}] {result.error}")
        if not args.continue_on_error:
            raise
    except (PaginationIncomplete, CorePaginationIncomplete) as pe:
        result.error = pe.message
        logger.error(f"[{cpo_id}] Pagination incomplete: {pe.message}")
        save_json(CACHE_DIR / f"{cpo_id}_locations_partial.json", pe.partial_data)
        if not args.continue_on_error:
            raise
    except Exception as e:
        result.error = str(e)
        logger.error(f"[{cpo_id}] Error processing: {e}", exc_info=True)
        if not args.continue_on_error:
            raise
    return result

# ---- Tesla processing (temporary) ----

def process_tesla_superchargers(args, region_poly=None) -> CPOResult:
    """
    Process Tesla Supercharger data from supercharge.info API.
    Temporary method until official OCPI feed is available.
    
    Args:
        args: Command-line arguments
        region_poly: Optional region polygon for filtering
        
    Returns:
        CPOResult with Tesla processing results
    """
    cpo_id = TESLA_CPO_ID_PUBLIC  # Primary CPO ID for display
    cpo_name = "Tesla Supercharger"
    result = CPOResult(cpo_id=cpo_id, cpo_name=cpo_name, success=False)
    
    try:
        print(f"-> Processing Tesla Superchargers (supercharge.info)")
        logger.info(f"[{cpo_id}] Fetching Tesla Supercharger data from supercharge.info")
        
        # Check cache first
        cache_path = CACHE_DIR / f"{cpo_id}_locations.json"
        use_cache = False
        cache_age_info = ""
        
        if args.use_cache and cache_path.exists():
            if args.upd_cache is not None:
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
                use_cache = True
        
        if use_cache:
            print(f"  Using cache{cache_age_info}")
            logger.info(f"[{cpo_id}] Using cached data from {cache_path}{cache_age_info}")
            with open(cache_path, "r", encoding="utf-8") as f:
                sites = json.load(f)
        else:
            print("  Fetching from supercharge.info API...")
            all_sites = fetch_tesla_superchargers()
            sites = filter_uk_sites(all_sites)
            save_json(cache_path, sites)
            logger.info(f"[{cpo_id}] Cached {len(sites)} UK sites to {cache_path}")
        
        if not sites:
            result.error = "No UK Tesla sites returned from API"
            logger.warning(f"[{cpo_id}] No UK locations found.")
            return result
        
        # Normalise to standard format (splits into public/private)
        sites_df, evses_df, conns_df = normalise_tesla_locations(sites)
        
        # Apply region filter if specified
        if region_poly:
            sites_df = apply_region_filter(sites_df, region_poly)
            keep_ids = set(sites_df["id"].astype(str))
            evses_df = evses_df[evses_df["location_id"].astype(str).isin(keep_ids)]
            conns_df = conns_df[conns_df["location_id"].astype(str).isin(keep_ids)]
        
        # Export outputs for each CPO (public and private separately)
        for tesla_cpo_id in [TESLA_CPO_ID_PUBLIC, TESLA_CPO_ID_PRIVATE]:
            cpo_sites = sites_df[sites_df["cpo_id"] == tesla_cpo_id]
            if len(cpo_sites) > 0:
                cpo_site_ids = set(cpo_sites["id"].astype(str))
                cpo_evses = evses_df[evses_df["location_id"].astype(str).isin(cpo_site_ids)]
                cpo_conns = conns_df[conns_df["location_id"].astype(str).isin(cpo_site_ids)]
                
                run_label = f"{RUN_TS}_{tesla_cpo_id}"
                export_cpo_outputs(cpo_sites, cpo_evses, cpo_conns, tesla_cpo_id, run_label)
                log_data_quality(cpo_sites, cpo_evses, cpo_conns, logger)
                
                network_type = "public" if tesla_cpo_id == TESLA_CPO_ID_PUBLIC else "private"
                print(f"[OK] Completed {tesla_cpo_id} ({network_type}): {len(cpo_sites)} sites, {len(cpo_evses)} EVSEs, {len(cpo_conns)} connectors")
                logger.info(f"[{tesla_cpo_id}] Done. Sites: {len(cpo_sites)} EVSEs: {len(cpo_evses)} Connectors: {len(cpo_conns)}")
        
        result.success = True
        result.sites = len(sites_df)
        result.evses = len(evses_df)
        result.connectors = len(conns_df)
        result.data = (sites_df, evses_df, conns_df)
        
    except Exception as e:
        result.error = str(e)
        logger.error(f"[{cpo_id}] Error processing Tesla data: {e}", exc_info=True)
        if not args.continue_on_error:
            raise
    
    return result

# ---- Main entrypoint ----

def main():
    parser = argparse.ArgumentParser(description="Fetch and normalise UK OCPI chargepoint data.")
    parser.add_argument("--network", help="Filter by operator name or CPO ID (exact/substring match).")
    parser.add_argument("--region", help="Region name to filter by (must exist in config/regions.geojson).")
    parser.add_argument("--use-cache", action="store_true", help="Use cached JSON if available instead of fetching.")
    parser.add_argument("--upd-cache", type=int, metavar="DAYS", help="Update cache if older than specified days (e.g., --upd-cache 14).")
    parser.add_argument("--continue-on-error", action="store_true", help="Continue processing other CPOs if one fails.")
    parser.add_argument("--dry-run", action="store_true", help="Discover operators only; skip fetch.")
    parser.add_argument("--verbosity", "-v", action="count", default=0, help="Increase log verbosity (-v, -vv).")
    parser.add_argument("--limit", type=int, help="Limit number of locations per CPO for testing.")
    parser.add_argument("--no-limit", action="store_true", help="Explicitly fetch all locations (default behavior, kept for backwards compatibility).")
    parser.add_argument("--since", help="ISO date/time string for delta mode (e.g., '2024-01-01T00:00:00Z').")
    parser.add_argument("--until", help="ISO date/time string for delta mode end (e.g., '2024-02-01T00:00:00Z').")
    parser.add_argument("--no-since", action="store_true", help="Disable default delta mode lookback.")
    parser.add_argument("--reset-instavolt-credentials", action="store_true", help="Force re-registration for InstaVolt (discard stored Token C)")
    args = parser.parse_args()
    log_path = setup_logging(args.verbosity)
    logger.info(f"Run started: {RUN_TS} log: {log_path}")
    secrets = load_secrets(CONFIG_DIR / "secrets.yml")
    logger.info(f"Loaded {len(secrets)} secret entries")
    print("Loading CPO directory from EV Roam...")
    items = fetch_evroam_register()
    ops_df = filter_evroam_uk_operators(items)
    overrides = load_yaml(CONFIG_DIR / "cpo_overrides.yml")
    source_df = build_cpo_source_table(ops_df, overrides)
    print(f"Discovered {len(source_df)} CPOs")
    if args.network:
        n = args.network.lower()
        source_df = source_df[
            source_df["operator_name"].str.lower().str.contains(n, na=False) |
            source_df["operatorId"].str.lower().str.contains(n, na=False)
        ].copy()
        logger.info(f"Operator filter '{args.network}' -> {len(source_df)} candidate(s)")
        print(f"Filtered to {len(source_df)} CPO(s) matching '{args.network}'")

    # Create run manifest (snapshot) before processing
    manifest = {
        "run_timestamp": RUN_TS,
        "python_version": sys.version.split()[0],
        "pandas_version": pd.__version__,
        "args": {
            "network": args.network,
            "region": args.region,
            "limit": args.limit,
            "no_limit": args.no_limit,
            "since": args.since,
            "until": args.until,
            "no_since": args.no_since,
            "use_cache": args.use_cache,
            "upd_cache": args.upd_cache,
            "dry_run": args.dry_run,
            "continue_on_error": args.continue_on_error,
            "verbosity": args.verbosity,
        },
        "selected_region": args.region if args.region else None,
        "selected_cpo_ids": source_df["operatorId"].tolist(),
        "selected_cpo_count": int(len(source_df)),
        "discovery_total": int(len(items)),
        "discovery_filtered_uk": int(len(ops_df)),
        "config_overrides_loaded": bool(overrides),
    }
    manifest_path = OUT_DIR / f"run_manifest_{RUN_TS}.json"
    save_json(manifest_path, manifest)
    logger.info(f"Wrote run manifest: {manifest_path}")

    if args.dry_run:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        out = OUT_DIR / f"discovery_{RUN_TS}.csv"
        source_df.to_csv(out, index=False, encoding="utf-8")
        print(f"Dry-run complete. Discovery table saved to: {out}")
        logger.info(f"Discovery only. Wrote {out}")
        return    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    regions = {}
    region_poly = None
    if args.region:
        regions = load_regions(CONFIG_DIR / "regions.geojson")
        if args.region in regions:
            region_poly = regions[args.region]
            print(f"Applying region filter: {args.region}")
        else:
            logger.warning(f"Region '{args.region}' not found; skipping region filter.")
    print(f"\nProcessing {len(source_df)} CPO(s)...")
    print("=" * 60)
    results: List[CPOResult] = []
    all_sites: List[pd.DataFrame] = []
    all_evses: List[pd.DataFrame] = []
    all_conns: List[pd.DataFrame] = []
    
    # Process Tesla first (temporary addition until official OCPI feed available)
    if not args.network or any(x in args.network.lower() for x in ["tesla", "tsl", "supercharger"]):
        tesla_result = process_tesla_superchargers(args, region_poly)
        results.append(tesla_result)
        if tesla_result.success and tesla_result.data:
            sdf, edf, cdf = tesla_result.data
            all_sites.append(sdf)
            all_evses.append(edf)
            all_conns.append(cdf)
    
    # Process other CPOs
    for _, row in source_df.iterrows():
        result = process_single_cpo(row.to_dict(), args, region_poly, secrets)
        results.append(result)
        if result.success and result.data:
            sdf, edf, cdf = result.data
            all_sites.append(sdf)
            all_evses.append(edf)
            all_conns.append(cdf)
    successful = [r for r in results if r.success]
    failed = [r for r in results if not r.success]
    total_sites = sum(r.sites for r in successful)
    total_evses = sum(r.evses for r in successful)
    total_connectors = sum(r.connectors for r in successful)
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
            logger.warning(f"  {r.cpo_id}: {r.error}")
    summary_path = OUT_DIR / f"processing_summary_{RUN_TS}.json"
    run_result = RunResult(
        run_timestamp=RUN_TS,
        total_cpos=len(results),
        successful_cpos=len(successful),
        failed_cpos=len(failed),
        total_sites=total_sites,
        total_evses=total_evses,
        total_connectors=total_connectors,
        results=results,
    )
    save_json(summary_path, run_result.to_json_dict())
    print(f"\n=== Run Complete ===")
    print(f"Summary: {summary_path}")
    print(f"Outputs: {OUT_DIR.resolve()}")
    print(f"Log: {log_path}")
    logger.info(f"Processing summary saved to: {summary_path}")
    logger.info(f"All outputs in: {OUT_DIR.resolve()}")

if __name__ == "__main__":
    main()