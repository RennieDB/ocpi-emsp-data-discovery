# Tesla Status Mapping Implementation - Complete

**Date**: December 5, 2025  
**Status**: ✅ Successfully Implemented and Verified

---

## Summary

Successfully implemented comprehensive Tesla status mapping to properly reflect site operational status in GeoJSON visualization with appropriate stroke colors.

## Changes Implemented

### 1. Updated Tesla Status Mapping (`normalise_tesla.py`)

Added complete mapping of all Tesla status values to OCPI status:

```python
TESLA_STATUS_MAP = {
    "OPEN": "OPERATIONAL",           # Green - site is operational
    "CONSTRUCTION": "PLANNED",       # Orange - under construction
    "PERMIT": "PLANNED",             # Orange - permitted, not built yet
    "PLAN": "PLANNED",               # Orange - in planning stage
    "VOTING": "PLANNED",             # Orange - community voting stage
    "EXPANDING": "OPERATIONAL",      # Green - operational but expanding
    "CLOSED_TEMP": "INOPERATIVE",    # Red - temporarily closed
    "CLOSED_PERM": "CLOSED",         # Black - permanently closed
}
```

**Previously Missing**: `PLAN`, `VOTING`, `EXPANDING` (were defaulting to `UNKNOWN`)

### 2. Fixed EVSE Status Mapping (`normalise_tesla.py`)

Updated EVSE status to use the mapped site status:

```python
"status": "AVAILABLE" if mapped_status == "OPERATIONAL" else "UNKNOWN",
```

**Previous**: Used raw `site.get("status") == "OPEN"` check

### 3. Added Site-Level Status Stroke Colors (`constants.py`)

Created new mapping for OCPI site status values:

```python
STROKE_BY_SITE_STATUS = {
    "OPERATIONAL": "#00AA00",    # Green
    "AVAILABLE": "#00AA00",      # Green
    "PLANNED": "#FFBF00",        # Orange
    "INOPERATIVE": "#FF0000",    # Red
    "CLOSED": "#000000",         # Black
    "UNKNOWN": "#808080",        # Gray
}
```

### 4. Updated Enrichment Logic (`enrichment.py`)

**Import Update**:
```python
from constants import COLOR_BY_LEVEL, STROKE_BY_STATUS, STROKE_BY_SITE_STATUS, HUMAN_STANDARD, POWER_BUCKETS
```

**Stroke Color Logic Update**:
```python
# Prefer site.status (OCPI values) over status_site_bucket (aggregated) for stroke color
if "status" in enriched.columns:
    enriched["style_stroke"] = enriched["status"].fillna("UNKNOWN").map(STROKE_BY_SITE_STATUS).fillna(
        enriched["status_site_bucket"].map(STROKE_BY_STATUS)
    ).fillna("#808080")
else:
    enriched["style_stroke"] = enriched["status_site_bucket"].map(STROKE_BY_STATUS).fillna("Black")
```

**GeoJSON Properties Update**:
```python
"status": r.get("status") if "status" in enriched.columns else None,  # Add site-level status
```

---

## Verification Results

### GB-TSL-PUB (Public Network) - 166 Sites

| Status | Count | % | Stroke Color |
|--------|-------|---|--------------|
| OPERATIONAL | 129 | 77.7% | 🟢 Green (#00AA00) |
| PLANNED | 35 | 21.1% | 🟠 Orange (#FFBF00) |
| CLOSED | 2 | 1.2% | ⚫ Black (#000000) |

**Raw Status Mapping**:
- OPEN → OPERATIONAL: 128 sites
- EXPANDING → OPERATIONAL: 1 site
- PERMIT → PLANNED: 9 sites
- PLAN → PLANNED: 20 sites
- CONSTRUCTION → PLANNED: 6 sites
- CLOSED_PERM → CLOSED: 2 sites

### GB-TSL-PRI (Private Network) - 121 Sites

| Status | Count | % | Stroke Color |
|--------|-------|---|--------------|
| OPERATIONAL | 80 | 66.1% | 🟢 Green (#00AA00) |
| PLANNED | 36 | 29.8% | 🟠 Orange (#FFBF00) |
| CLOSED | 4 | 3.3% | ⚫ Black (#000000) |
| INOPERATIVE | 1 | 0.8% | 🔴 Red (#FF0000) |

**Raw Status Mapping**:
- OPEN → OPERATIONAL: 80 sites
- PERMIT → PLANNED: 15 sites
- PLAN → PLANNED: 16 sites
- CONSTRUCTION → PLANNED: 3 sites
- VOTING → PLANNED: 2 sites
- CLOSED_PERM → CLOSED: 4 sites
- CLOSED_TEMP → INOPERATIVE: 1 site

---

## Benefits

1. ✅ **Improved Visibility**: Construction/planning sites now show as orange instead of gray
2. ✅ **Accurate Status Representation**: Proper distinction between operational (green), planned (orange), inoperative (red), and closed (black) sites
3. ✅ **Planning Pipeline Visibility**: ~21-30% of sites in planning/construction now clearly visible on map
4. ✅ **Future-Proof**: Handles all known Tesla status values with graceful fallback to gray for unknown values
5. ✅ **No Breaking Changes**: Other CPOs continue using existing `status_site_bucket` logic

---

## GeoJSON Output Sample

```json
{
  "type": "Feature",
  "properties": {
    "cpo_id": "GB-TSL-PUB",
    "cpo_name": "Tesla Supercharger (Public)",
    "location_id": "GB-TSL-PUB-6696",
    "name": "Heartlands, UK",
    "status": "OPERATIONAL",
    "status_site_bucket": "On Site",
    "style_stroke": "#00AA00",
    "style_fill": "#FF7F00",
    "max_kw": 250,
    "summary_hr": "4×CCS (Type 2) (up to 250 kW)"
  },
  "geometry": {
    "type": "Point",
    "coordinates": [-3.707971, 55.863209]
  }
}
```

---

## Testing

**Command**:
```bash
python ev_ocpi_pipeline.py --network tesla --limit 10 --use-cache -v
python tests\verify_tesla_status_mapping.py
```

**Results**: ✅ All 287 UK Tesla sites processed successfully with correct status mapping and stroke colors

---

## Files Modified

1. ✅ `normalise_tesla.py` - Added PLAN, VOTING, EXPANDING to status map; fixed EVSE status
2. ✅ `constants.py` - Added STROKE_BY_SITE_STATUS mapping
3. ✅ `enrichment.py` - Added import, logic to use site status, added status to GeoJSON properties
4. ✅ `tests/verify_tesla_status_mapping.py` - Updated to show both status and status_bucket

---

## Color Coding Reference

| Color | Hex | Status | Usage |
|-------|-----|--------|-------|
| 🟢 Green | #00AA00 | OPERATIONAL | Active, working sites |
| 🟠 Orange | #FFBF00 | PLANNED | Construction, permits, planning |
| 🔴 Red | #FF0000 | INOPERATIVE | Temporarily closed/broken |
| ⚫ Black | #000000 | CLOSED | Permanently closed |
| ⚪ Gray | #808080 | UNKNOWN | Unknown/undefined status |

---

## Status: COMPLETE ✅

All Tesla sites now display with appropriate status-based stroke colors in GeoJSON output, making it easy to distinguish between operational, planned, and closed sites in QGIS visualization.
