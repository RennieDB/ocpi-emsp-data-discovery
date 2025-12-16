import re
import logging
from pathlib import Path
from typing import Optional, Tuple, List, Dict
import shutil
import argparse
import json
from datetime import datetime, timezone

import pandas as pd  # for CSV aggregation

# Script purpose (updated):
# 1. For each CPO subdirectory inside data/output, find latest site-level GeoJSON
#    (prefer enriched version if available for that latest timestamp) and copy it
#    to qgis_data/<CPO_ID>.geojson (stable per-CPO reference).
# 2. Build aggregated outputs (CSV, basic GeoJSON, enriched GeoJSON) using the
#    collate run timestamp. Each can be disabled via CLI flags.
# 3. Always produce a freshness report (log + JSON) showing age (hours) of each
#    CPO's latest site data relative to collate run.
# 4. Detect site_id collisions across CPOs and log them (write JSON summary).
# 5. Copy aggregated enriched GeoJSON to qgis_data/ocpi_aggregated.geojson for QGIS.

TIMESTAMP_RE = re.compile(r"(\d{8}T\d{6}Z)")
logger = logging.getLogger("qgis_collator")

# ---------------- Logging ----------------
def configure_logging(log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    run_ts = current_run_timestamp()
    logfile = log_dir / f"qgis_collate_{run_ts}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)sZ | %(levelname)s | %(message)s",
        handlers=[
            logging.FileHandler(logfile, encoding="utf-8"),
            logging.StreamHandler()
        ]
    )
    logger.info("Logging initialized: %s", logfile)

# ---------------- Time helpers ----------------
def current_run_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

# ---------------- Filename helpers ----------------
def extract_timestamp(file_name: str) -> Optional[str]:
    m = TIMESTAMP_RE.search(file_name)
    return m.group(1) if m else None

def find_latest_geojson(cpo_dir: Path) -> Optional[Tuple[Path, str, bool]]:
    """Return (path, timestamp, enriched_flag) of latest site GeoJSON; prefer enriched if same ts."""
    candidates = []
    for p in cpo_dir.glob("*.geojson"):
        ts = extract_timestamp(p.name)
        if not ts:
            continue
        if "sites" not in p.stem:
            continue
        enriched = "enriched" in p.stem
        candidates.append((ts, enriched, p))
    if not candidates:
        return None
    latest_ts = max(c[0] for c in candidates)
    same_ts = [c for c in candidates if c[0] == latest_ts]
    enriched_first = [c for c in same_ts if c[1]]
    chosen = enriched_first[0] if enriched_first else same_ts[0]
    return chosen[2], chosen[0], chosen[1]

def find_latest_csv(cpo_dir: Path, kind: str) -> Optional[Tuple[Path, str]]:
    """Find latest CSV of given kind (sites|evses|connectors) inside CPO directory."""
    candidates = []
    for p in cpo_dir.glob("*.csv"):
        if kind not in p.name:
            continue
        ts = extract_timestamp(p.name)
        if not ts:
            continue
        candidates.append((ts, p))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0])
    ts, path = candidates[-1]
    return path, ts

# ---------------- Freshness ----------------
def build_freshness_report(cpo_dirs: List[Path], run_dt: datetime) -> List[Dict]:
    rows = []
    for d in cpo_dirs:
        latest = find_latest_geojson(d)
        if not latest:
            rows.append({"cpo_id": d.name, "timestamp": None, "age_hours": None, "status": "missing"})
            continue
        _, ts, enriched = latest
        try:
            ts_dt = datetime.strptime(ts, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            age_hours = (run_dt - ts_dt).total_seconds() / 3600.0
            rows.append({"cpo_id": d.name, "timestamp": ts, "age_hours": round(age_hours, 2), "enriched": enriched, "status": "ok"})
        except Exception:
            rows.append({"cpo_id": d.name, "timestamp": ts, "age_hours": None, "enriched": enriched, "status": "parse_error"})
    return rows

# ---------------- Aggregation builders ----------------
def build_aggregated_csv(output_dir: Path, cpo_dirs: List[Path], run_ts: str) -> Dict[str, Path]:
    collected = {"sites": [], "evses": [], "connectors": []}
    for d in cpo_dirs:
        for kind in collected.keys():
            latest = find_latest_csv(d, kind)
            if not latest:
                continue
            path, _ = latest
            try:
                df = pd.read_csv(path, encoding="utf-8")
                # Add cpo_id source if missing
                if "cpo_id" not in df.columns:
                    df["cpo_id"] = d.name
                collected[kind].append(df)
            except Exception as e:
                logger.warning("Failed reading %s CSV %s: %s", kind, path, e)
    written = {}
    for kind, frames in collected.items():
        if not frames:
            logger.warning("No %s CSVs to aggregate.", kind)
            continue
        agg = pd.concat(frames, ignore_index=True)
        # Collision helper: ensure global_site_id if sites
        if kind == "sites":
            if "id" in agg.columns and "cpo_id" in agg.columns and "global_site_id" not in agg.columns:
                agg["global_site_id"] = agg["cpo_id"].astype(str) + ":" + agg["id"].astype(str)
        out_path = output_dir / f"ocpi_{run_ts}_aggregated_{kind}.csv"
        agg.to_csv(out_path, index=False, encoding="utf-8")
        logger.info("Aggregated %s CSV written: %s (rows=%d)", kind, out_path.name, len(agg))
        written[kind] = out_path
    return written

def _read_geojson(path: Path) -> Optional[dict]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.warning("GeoJSON read failed %s: %s", path, e)
        return None

def build_aggregated_features(cpo_dirs: List[Path], require_enriched: bool) -> Tuple[List[dict], List[str]]:
    """Return list of merged features. If require_enriched True, try enriched else fallback with warning."""
    features = []
    fallbacks = []
    for d in cpo_dirs:
        latest = find_latest_geojson(d)
        if not latest:
            continue
        path, ts, enriched = latest
        if require_enriched and not enriched:
            # Try to locate enriched of same ts (will have been checked in find); fallback to basic
            fallbacks.append(d.name)
        gj = _read_geojson(path)
        if not gj:
            continue
        for f in gj.get("features", []):
            props = f.get("properties", {}) or {}
            # Ensure cpo_id present
            if "cpo_id" not in props:
                props["cpo_id"] = d.name
            # Provide global_site_id if site id present
            if "location_id" in props and "global_site_id" not in props:
                props["global_site_id"] = f"{props['cpo_id']}:{props['location_id']}"
            elif "id" in props and "global_site_id" not in props:
                props["global_site_id"] = f"{props['cpo_id']}:{props['id']}"
            f["properties"] = props
            features.append(f)
    return features, fallbacks

def write_geojson(output_dir: Path, run_ts: str, name: str, features: List[dict]) -> Optional[Path]:
    if not features:
        logger.warning("No features for %s", name)
        return None
    out_path = output_dir / f"ocpi_{run_ts}_{name}.geojson"
    try:
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump({"type": "FeatureCollection", "features": features}, f, ensure_ascii=False)
        logger.info("Aggregated GeoJSON written: %s (features=%d)", out_path.name, len(features))
        return out_path
    except Exception as e:
        logger.error("Failed writing %s: %s", out_path, e)
        return None

# ---------------- Collision analysis ----------------
def analyse_collisions(features: List[dict]) -> Dict[str, List[str]]:
    mapping: Dict[str, List[str]] = {}
    for f in features:
        props = f.get("properties", {}) or {}
        site_id = props.get("location_id") or props.get("id")
        cpo_id = props.get("cpo_id")
        if site_id is None or cpo_id is None:
            continue
        mapping.setdefault(str(site_id), []).append(str(cpo_id))
    collisions = {sid: cpos for sid, cpos in mapping.items() if len(set(cpos)) > 1}
    return collisions

# ---------------- Collate process ----------------
def collate(root: Path, args) -> None:
    output_dir = root / "data" / "output"
    qgis_dir = root / "qgis_data"
    qgis_dir.mkdir(parents=True, exist_ok=True)
    log_dir = root / "logs"
    configure_logging(log_dir)

    if not output_dir.exists():
        logger.error("Output directory not found: %s", output_dir)
        return

    cpo_dirs = [d for d in output_dir.iterdir() if d.is_dir()]
    run_ts = current_run_timestamp()
    run_dt = datetime.strptime(run_ts, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)

    # Aggregation holders
    basic_features = []
    enriched_features = []
    fallbacks = []
    collision_map = {}
    counts_rows = []
    global_location_ids = set()
    global_evse_ids = set()
    total_connectors = 0
    freshness_rows = []

    updated = 0

    for d in sorted(cpo_dirs):
        latest = find_latest_geojson(d)
        if not latest:
            logger.warning("No site geojson files found for %s", d.name)
            freshness_rows.append({"cpo_id": d.name, "timestamp": None, "age_hours": None, "enriched": None, "status": "missing"})
            continue

        site_path, ts, enriched = latest
        # Freshness
        try:
            ts_dt = datetime.strptime(ts, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            age_hours = (run_dt - ts_dt).total_seconds() / 3600.0
            freshness_rows.append({"cpo_id": d.name, "timestamp": ts, "age_hours": round(age_hours, 2), "enriched": enriched, "status": "ok"})
        except Exception:
            freshness_rows.append({"cpo_id": d.name, "timestamp": ts, "age_hours": None, "enriched": enriched, "status": "parse_error"})

        # Copy per‑CPO GeoJSON (no parse needed for copy efficiency)
        dest_path = qgis_dir / f"{d.name}.geojson"
        try:
            shutil.copy2(site_path, dest_path)
            updated += 1
            logger.info("Updated %s (timestamp=%s enriched=%s)", dest_path.name, ts, enriched)
        except Exception as e:
            logger.error("Failed to copy %s: %s", site_path, e)

        # Load once for aggregation/collision
        gj = _read_geojson(site_path)
        if not gj:
            continue

        # Build feature sets & counts in one pass
        loc_ids = set()
        # New per-CPO high-power counters (derived from enriched GeoJSON if present)
        connectors_50kw_plus_cpo = 0
        evses_50kw_plus_cpo = 0  # approximated from connectors by power bucket
        for f in gj.get("features", []):
            props = f.get("properties", {}) or {}
            if "cpo_id" not in props:
                props["cpo_id"] = d.name
            # Site ID
            site_id = props.get("location_id") or props.get("id")
            if site_id is not None:
                loc_ids.add(str(site_id))
                global_location_ids.add(str(site_id))
                collision_map.setdefault(str(site_id), set()).add(d.name)
                if "global_site_id" not in props:
                    props["global_site_id"] = f"{d.name}:{site_id}"

            # Derive 50kW+ counts from enriched per-site buckets if present
            by_level = props.get("by_level") or {}
            if isinstance(by_level, dict) and by_level:
                hp_connectors = int(by_level.get("DC_45-149", 0)) + int(by_level.get("DC_150-349", 0)) + int(by_level.get("DC_350+", 0))
                connectors_50kw_plus_cpo += hp_connectors
                # Approximate EVSEs >=50kW using connectors count (1:1 typical)
                evses_50kw_plus_cpo += hp_connectors

            f["properties"] = props
            if not args.no_agg_basic:
                basic_features.append(f)
            if not args.no_agg_enriched:
                enriched_features.append(f)

        if not enriched and not args.no_agg_enriched:
            fallbacks.append(d.name)

        # EVSEs (IDs only to keep site counting unchanged)
        evse_ids = set()
        latest_evses = find_latest_csv(d, "evses")
        if latest_evses:
            path_evses, _ = latest_evses
            try:
                df_evses = pd.read_csv(path_evses, encoding="utf-8")
                for col in ["evse_uid", "evse_id", "id"]:
                    if col in df_evses.columns:
                        evse_ids = set(df_evses[col].dropna().astype(str))
                        break
                global_evse_ids.update(evse_ids)
            except Exception as e:
                logger.warning("EVSEs CSV read failed for %s: %s", d.name, e)

        # Connectors
        connector_count = 0
        latest_connectors = find_latest_csv(d, "connectors")
        if latest_connectors:
            path_connectors, _ = latest_connectors
            try:
                df_conn = pd.read_csv(path_connectors, encoding="utf-8")
                connector_count = len(df_conn)
                total_connectors += connector_count
            except Exception as e:
                logger.warning("Connectors CSV read failed for %s: %s", d.name, e)

        counts_rows.append({
            "cpo_id": d.name,
            "locations": len(loc_ids),
            "evses": len(evse_ids),
            "connectors": connector_count,
            "evses_50kw_plus": evses_50kw_plus_cpo,
            "connectors_50kw_plus": connectors_50kw_plus_cpo
        })

    # Write aggregated CSVs (optional) – unchanged logic
    if not args.no_agg_csv:
        try:
            build_aggregated_csv(output_dir, cpo_dirs, run_ts)
        except Exception as e:
            logger.error("Aggregated CSV failed: %s", e)

    # Write aggregated GeoJSONs
    basic_path = None
    if not args.no_agg_basic:
        basic_path = write_geojson(output_dir, run_ts, "aggregated_sites", basic_features)

    agg_enriched_path = None
    if not args.no_agg_enriched:
        if fallbacks:
            logger.warning("Fallback to basic data for CPOs lacking enriched: %s", ", ".join(fallbacks))
        agg_enriched_path = write_geojson(output_dir, run_ts, "aggregated_sites_enriched", enriched_features)

    # Collision JSON
    collisions = {sid: sorted(cpos) for sid, cpos in collision_map.items() if len(cpos) > 1}
    if collisions:
        logger.warning("Site ID collisions detected across CPOs: %d", len(collisions))
        for sid, cpos in list(collisions.items())[:25]:
            logger.warning("Collision site_id=%s CPOs=%s", sid, ",".join(cpos))
    collision_path = log_dir / f"collisions_{run_ts}.json"
    try:
        with open(collision_path, "w", encoding="utf-8") as f:
            json.dump({"run_ts": run_ts, "collision_count": len(collisions), "collisions": collisions}, f, ensure_ascii=False, indent=2)
        logger.info("Collision JSON written: %s", collision_path.name)
    except Exception as e:
        logger.error("Collision JSON write failed: %s", e)

    # Freshness JSON
    freshness_path = log_dir / f"freshness_{run_ts}.json"
    try:
        with open(freshness_path, "w", encoding="utf-8") as f:
            json.dump({"run_ts": run_ts, "stale_threshold_hours": args.stale_hours, "cpos": freshness_rows}, f, ensure_ascii=False, indent=2)
        logger.info("Freshness JSON written: %s", freshness_path.name)
    except Exception as e:
        logger.error("Freshness JSON write failed: %s", e)

    # Counts JSON
    counts_path = log_dir / f"counts_{run_ts}.json"
    try:
        with open(counts_path, "w", encoding="utf-8") as f:
            json.dump({
                "run_ts": run_ts,
                "totals": {
                    "locations": len(global_location_ids),
                    "evses": len(global_evse_ids),
                    "connectors": total_connectors,
                    "evses_50kw_plus": int(sum(r.get("evses_50kw_plus", 0) for r in counts_rows)),
                    "connectors_50kw_plus": int(sum(r.get("connectors_50kw_plus", 0) for r in counts_rows))
                },
                "per_cpo": counts_rows
            }, f, ensure_ascii=False, indent=2)
        logger.info("Counts summary written: %s (locations=%d evses=%d connectors=%d evses_50kw_plus=%d connectors_50kw_plus=%d)",
                    counts_path.name,
                    len(global_location_ids), len(global_evse_ids), total_connectors,
                    int(sum(r.get("evses_50kw_plus", 0) for r in counts_rows)),
                    int(sum(r.get("connectors_50kw_plus", 0) for r in counts_rows)))
    except Exception as e:
        logger.error("Counts summary write failed: %s", e)

    # Stable enriched copy
    if agg_enriched_path and not args.no_agg_enriched:
        stable = qgis_dir / "ocpi_aggregated.geojson"
        try:
            shutil.copy2(agg_enriched_path, stable)
            logger.info("Stable aggregated enriched updated: %s", stable.name)
        except Exception as e:
            logger.error("Failed to copy stable aggregated enriched: %s", e)
    else:
        logger.warning("Stable aggregated enriched not updated (disabled or missing).")

    logger.info("Collation complete. %d per-CPO layers copied.", updated)

# ---------------- CLI ----------------
def parse_args():
    p = argparse.ArgumentParser(description="Collate per-CPO outputs into aggregated sets + freshness report.")
    p.add_argument("--no-agg-csv", action="store_true", help="Disable aggregated CSV creation.")
    p.add_argument("--no-agg-basic", action="store_true", help="Disable aggregated basic GeoJSON creation.")
    p.add_argument("--no-agg-enriched", action="store_true", help="Disable aggregated enriched GeoJSON creation.")
    p.add_argument("--stale-hours", type=int, default=72, help="Threshold hours to mark CPO data as stale in report (default 72).")
    return p.parse_args()

if __name__ == "__main__":
    args = parse_args()
    project_root = Path(__file__).resolve().parent
    collate(project_root, args)
