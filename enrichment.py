"""Enrichment helpers consolidated (Phase 1-2 refactor).
Retains original field names and logic.
"""
from __future__ import annotations
from typing import Optional
import json
import pandas as pd
from constants import COLOR_BY_LEVEL, STROKE_BY_STATUS, STROKE_BY_SITE_STATUS, HUMAN_STANDARD, POWER_BUCKETS

# --- Core per-connector derivations ---

def to_kw(row):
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


def level_bucket(row):
    kw = row.get("kw") or 0.0
    ptype = (row.get("power_type") or "").upper()
    if ptype == "DC":
        if kw >= 350: return "DC_350+"
        if kw >= 150: return "DC_150-349"
        if kw >= 45: return "DC_45-149"
        if kw > 0:   return "DC_<45"
        return "Unknown"
    # AC
    if 20 <= kw <= 24:  # snap around 22 kW for consistency
        kw = 22.0
    if kw >= 8: return "AC_22kW"
    if 0 < kw < 8: return "AC_<=7kW"
    return "Unknown"


def status_bucket(evse_status: str) -> str:
    s = (evse_status or "").upper()
    if s == "PLANNED": return "Planned"
    if s == "REMOVED": return "Removed"
    if s in ("INOPERATIVE", "OUTOFORDER"): return "InOperative"
    if s == "UNKNOWN": return "Unknown"
    return "On Site"


def dominant_level(by_level_row: Optional[pd.Series]) -> str:
    if by_level_row is None or by_level_row.sum() == 0:
        return "Unknown"
    top = by_level_row.sort_values(ascending=False)
    leaders = top[top == top.iloc[0]].index.tolist()
    return leaders[0] if leaders else "Unknown"


def summary_hr(site_id, conns_df: pd.DataFrame) -> Optional[str]:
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


def site_status_bucket(row: pd.Series) -> str:
    # Prefer direct site-level status (e.g., Tesla sites) over EVSE aggregation
    if "status" in row.index and pd.notna(row.get("status")):
        site_status = str(row.get("status")).upper()
        # Map OCPI status to bucket values for consistency
        if site_status == "OPERATIONAL":
            return "On Site"
        elif site_status == "PLANNED":
            return "Planned"
        elif site_status == "INOPERATIVE":
            return "InOperative"
        elif site_status == "REMOVED":
            return "Removed"
        elif site_status == "CLOSED":
            return "Removed"
        # Fall through to aggregation logic if status doesn't match known values
    
    # Fallback to EVSE aggregation for sites without direct status
    if int(row.get("evse_rows", 0)) == 0:
        return "Unknown"
    if int(row.get("On Site", 0)) > 0:
        return "On Site"
    for k in ("InOperative", "Planned", "Removed", "Unknown"):
        if int(row.get(k, 0)) > 0:
            return k
    return "Unknown"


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

# --- Capability helper ---

def _has_token(series: pd.Series, token: str) -> bool:
    return bool(series.fillna("").str.contains(token).any())

# --- Enrichment builder ---

def build_enriched_geojson(sites_df: pd.DataFrame, evses_df: pd.DataFrame, conns_df: pd.DataFrame) -> dict:
    if sites_df.empty:
        return {"type": "FeatureCollection", "features": []}

    # Derive connector metrics
    conns_df = conns_df.copy()
    conns_df["kw"] = conns_df.apply(to_kw, axis=1)
    conns_df["level_bucket"] = conns_df.apply(level_bucket, axis=1)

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
    evses_df["status_bucket"] = evses_df["status"].map(status_bucket)
    status_buckets = evses_df.pivot_table(index="location_id", columns="status_bucket",
                                          values="evse_uid", aggfunc="count", fill_value=0)
    evse_counts_by_site = evses_df.groupby("location_id").size().rename("evse_rows")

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

    # Fill NaNs for numeric fields
    for col in ("connectors_total", "max_kw", "avg_kw", "evse_rows"):
        if col in enriched.columns:
            enriched[col] = enriched[col].fillna(0)    # Ensure missing status columns exist
    for k in ("On Site", "InOperative", "Planned", "Removed", "Unknown"):
        if k not in enriched.columns:
            enriched[k] = 0

    def _dom(id_):
        row = by_level.loc[id_] if id_ in by_level.index else None
        return dominant_level(row)

    enriched["status_site_bucket"] = enriched.apply(site_status_bucket, axis=1)
    enriched["dominant_level"] = enriched["id"].apply(_dom)
    enriched["style_fill"] = enriched["dominant_level"].map(COLOR_BY_LEVEL)
    
    # Prefer site.status (OCPI values) over status_site_bucket (aggregated) for stroke color
    # This allows sites with direct status field (like Tesla) to use proper status colors
    if "status" in enriched.columns:
        enriched["style_stroke"] = enriched["status"].fillna("UNKNOWN").map(STROKE_BY_SITE_STATUS).fillna(
            enriched["status_site_bucket"].map(STROKE_BY_STATUS)
        ).fillna("#808080")
    else:
        enriched["style_stroke"] = enriched["status_site_bucket"].map(STROKE_BY_STATUS).fillna("Black")
    
    enriched["summary_hr"] = enriched["id"].apply(lambda sid: summary_hr(sid, conns_df))

    for b in POWER_BUCKETS:
        if b not in enriched.columns:
            enriched[b] = 0
    if "power_bucket" not in enriched.columns:
        enriched["power_bucket"] = enriched["dominant_level"]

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
            "status": r.get("status") if "status" in enriched.columns else None,  # Add site-level status for Tesla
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
            "by_standard": {k: safe_int(r.get(k)) for k in HUMAN_STANDARD.keys() if k in enriched.columns},
        }
        for b in POWER_BUCKETS:
            props[b] = safe_int(r.get(b))
        props["power_bucket"] = r.get("power_bucket")
        features.append({
            "type": "Feature",
            "properties": props,
            "geometry": {"type": "Point", "coordinates": [float(r["coordinates_lon"]), float(r["coordinates_lat"])]},
        })

    return {"type": "FeatureCollection", "features": features}
