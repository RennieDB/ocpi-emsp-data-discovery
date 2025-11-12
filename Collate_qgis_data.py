import re
import logging
from pathlib import Path
from typing import Optional, Tuple
import shutil

# Script purpose:
# For each CPO subdirectory inside data/output, find the latest site-level GeoJSON
# (prefer enriched version if available for latest timestamp) and copy it to
# qgis_data/<CPO_ID>.geojson overwriting previous. This allows QGIS project to
# reference stable filenames that always reflect latest data after running script.
# Logs which CPOs were updated and the source timestamp.
# Additionally collates the latest aggregated OCPI sites geojson into
# qgis_data/ocpi_aggregated.geojson.

TIMESTAMP_RE = re.compile(r"(\d{8}T\d{6}Z)")

logger = logging.getLogger("qgis_collator")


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


def current_run_timestamp() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def extract_timestamp(file_name: str) -> Optional[str]:
    m = TIMESTAMP_RE.search(file_name)
    return m.group(1) if m else None


def find_latest_geojson(cpo_dir: Path) -> Optional[Tuple[Path, str]]:
    """Return (path, timestamp) of latest site geojson; prefer enriched if same ts.

    Accept both filename patterns:
      <CPO>_sites_<ts>.geojson
      <CPO>_sites_<ts>_enriched.geojson
      sites_<ts>_<CPO>.geojson
      sites_<ts>_<CPO>_enriched.geojson
    """
    candidates = []
    for p in cpo_dir.glob("*.geojson"):
        ts = extract_timestamp(p.name)
        if not ts:
            continue
        # Only consider files with 'sites' fragment
        if "sites" not in p.stem:
            continue
        enriched = "enriched" in p.stem
        candidates.append((ts, enriched, p))

    if not candidates:
        return None

    # Sort by timestamp then enriched preference
    candidates.sort(key=lambda x: (x[0], x[1]))  # enriched False < True so we invert later
    # We want highest timestamp, and enriched True preferred. We'll scan.
    latest_ts = max(c[0] for c in candidates)
    latest_same_ts = [c for c in candidates if c[0] == latest_ts]
    # Pick enriched if available
    enriched_choice = [c for c in latest_same_ts if c[1]]
    chosen = enriched_choice[0] if enriched_choice else latest_same_ts[0]
    return chosen[2], chosen[0]


def find_latest_aggregated(output_dir: Path) -> Optional[Tuple[Path, str]]:
    """Find latest aggregated sites geojson (prefer enriched) in output_dir root.

    Patterns:
      ocpi_<ts>_aggregated_sites.geojson
      ocpi_<ts>_aggregated_sites_enriched.geojson
    """
    candidates = []
    for p in output_dir.glob("ocpi_*_aggregated_sites*.geojson"):
        ts = extract_timestamp(p.name)
        if not ts:
            continue
        enriched = "enriched" in p.stem
        candidates.append((ts, enriched, p))
    if not candidates:
        return None
    latest_ts = max(c[0] for c in candidates)
    latest_same = [c for c in candidates if c[0] == latest_ts]
    enriched_choice = [c for c in latest_same if c[1]]
    chosen = enriched_choice[0] if enriched_choice else latest_same[0]
    return chosen[2], chosen[0]


def collate(root: Path) -> None:
    output_dir = root / "data" / "output"
    qgis_dir = root / "qgis_data"
    qgis_dir.mkdir(parents=True, exist_ok=True)
    log_dir = root / "logs"
    configure_logging(log_dir)

    if not output_dir.exists():
        logger.error("Output directory not found: %s", output_dir)
        return

    # Identify CPO subdirectories: heuristic: directories starting with country code pattern GB-*
    cpo_dirs = [d for d in output_dir.iterdir() if d.is_dir()]
    if not cpo_dirs:
        logger.warning("No CPO directories found under %s", output_dir)

    updated = 0
    for cpo_dir in sorted(cpo_dirs):
        cpo_id = cpo_dir.name
        latest = find_latest_geojson(cpo_dir)
        if not latest:
            logger.warning("No site geojson files found for %s", cpo_id)
            continue
        src_path, ts = latest
        dest_path = qgis_dir / f"{cpo_id}.geojson"
        try:
            shutil.copy2(src_path, dest_path)
            updated += 1
            logger.info("Updated %s -> %s (timestamp=%s, enriched=%s)", cpo_id, dest_path.name, ts, "enriched" in src_path.stem)
        except Exception as e:
            logger.error("Failed to copy %s: %s", src_path, e)

    # Handle aggregated data
    agg = find_latest_aggregated(output_dir)
    if agg:
        agg_src, agg_ts = agg
        agg_dest = qgis_dir / "ocpi_aggregated.geojson"
        try:
            shutil.copy2(agg_src, agg_dest)
            logger.info("Updated aggregated -> %s (timestamp=%s, enriched=%s)", agg_dest.name, agg_ts, "enriched" in agg_src.stem)
        except Exception as e:
            logger.error("Failed to copy aggregated %s: %s", agg_src, e)
    else:
        logger.warning("No aggregated sites geojson found in %s", output_dir)

    logger.info("Collation complete. %d CPO layers updated.", updated)


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parent
    collate(project_root)
