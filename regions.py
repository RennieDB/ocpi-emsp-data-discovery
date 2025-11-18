"""Region loading & filtering module (Phase 3)."""
from __future__ import annotations
import json
import logging
from pathlib import Path
from typing import Dict
from shapely.geometry import shape, Point, Polygon

logger = logging.getLogger("regions")

def load_regions(path: Path) -> Dict[str, Polygon]:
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

def apply_region_filter(sites_df, region_poly):
    if region_poly is None or sites_df.empty:
        return sites_df
    import pandas as pd
    mask = sites_df.apply(
        lambda r: point_in_region(
            lat=float(r["coordinates_lat"]) if pd.notna(r["coordinates_lat"]) else 999,
            lon=float(r["coordinates_lon"]) if pd.notna(r["coordinates_lon"]) else 999,
            poly=region_poly
        ), axis=1
    )
    return sites_df[mask].copy()
