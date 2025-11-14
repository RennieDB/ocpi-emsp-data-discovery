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
    if not cpo_dirs:
        logger.warning("No CPO directories found under %s", output_dir)

    # Copy latest per-CPO site GeoJSON (enriched preferred)
    updated = 0
    for cpo_dir in sorted(cpo_dirs):
        latest = find_latest_geojson(cpo_dir)
        if not latest:
            logger.warning("No site geojson files found for %s", cpo_dir.name)
            continue
        src_path, ts, enriched = latest
        dest_path = qgis_dir / f"{cpo_dir.name}.geojson"
        try:
            shutil.copy2(src_path, dest_path)
            updated += 1
            logger.info("Updated %s (timestamp=%s enriched=%s)", dest_path.name, ts, enriched)
        except Exception as e:
            logger.error("Failed to copy %s: %s", src_path, e)

    # Freshness report (always)
    run_ts = current_run_timestamp()
    run_dt = datetime.strptime(run_ts, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    freshness = build_freshness_report(cpo_dirs, run_dt)
    stale = [r for r in freshness if r.get("age_hours") is not None and r["age_hours"] > args.stale_hours]
    logger.info("Freshness: total=%d stale=%d threshold=%d h", len(freshness), len(stale), args.stale_hours)
    for r in freshness:
        logger.info("Freshness %s ts=%s age_h=%s enriched=%s status=%s", r['cpo_id'], r.get('timestamp'), r.get('age_hours'), r.get('enriched'), r.get('status'))
    # Write JSON always
    freshness_path = log_dir / f"freshness_{run_ts}.json"
    try:
        with open(freshness_path, "w", encoding="utf-8") as f:
            json.dump({"run_ts": run_ts, "stale_threshold_hours": args.stale_hours, "cpos": freshness}, f, ensure_ascii=False, indent=2)
        logger.info("Freshness JSON written: %s", freshness_path.name)
    except Exception as e:
        logger.error("Failed writing freshness JSON: %s", e)

    # Aggregations (switchable)
    agg_enriched_path = None

    if not args.no_agg_csv:
        try:
            build_aggregated_csv(output_dir, cpo_dirs, run_ts)
        except Exception as e:
            logger.error("Aggregated CSV failed: %s", e)

    if not args.no_agg_basic:
        try:
            basic_features, _ = build_aggregated_features(cpo_dirs, require_enriched=False)
            basic_path = write_geojson(output_dir, run_ts, "aggregated_sites", basic_features)
        except Exception as e:
            logger.error("Aggregated basic GeoJSON failed: %s", e)

    if not args.no_agg_enriched:
        try:
            enriched_features, fallbacks = build_aggregated_features(cpo_dirs, require_enriched=True)
            if fallbacks:
                logger.warning("Fallback to basic GeoJSON for CPOs lacking enriched: %s", ", ".join(fallbacks))
            agg_enriched_path = write_geojson(output_dir, run_ts, "aggregated_sites_enriched", enriched_features)
        except Exception as e:
            logger.error("Aggregated enriched GeoJSON failed: %s", e)

    # Collision analysis (only if we built enriched OR basic features)
    try:
        combined_features = []
        if not args.no_agg_enriched and agg_enriched_path:
            with open(agg_enriched_path, "r", encoding="utf-8") as f:
                combined_features.extend(json.load(f).get("features", []))
        elif not args.no_agg_basic and basic_path:
            with open(basic_path, "r", encoding="utf-8") as f:
                combined_features.extend(json.load(f).get("features", []))
        collisions = analyse_collisions(combined_features)
        if collisions:
            logger.warning("Site ID collisions detected across CPOs: %d", len(collisions))
            for sid, cpos in list(collisions.items())[:25]:  # limit log spam
                logger.warning("Collision site_id=%s CPOs=%s", sid, ",".join(sorted(set(cpos))))
            collision_path = log_dir / f"collisions_{run_ts}.json"
            with open(collision_path, "w", encoding="utf-8") as f:
                json.dump({"run_ts": run_ts, "collision_count": len(collisions), "collisions": collisions}, f, ensure_ascii=False, indent=2)
            logger.info("Collision JSON written: %s", collision_path.name)
        else:
            logger.info("No site_id collisions across CPOs.")
    except Exception as e:
        logger.error("Collision analysis failed: %s", e)

    # Stable enriched copy for QGIS (only if enriched aggregation done)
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
