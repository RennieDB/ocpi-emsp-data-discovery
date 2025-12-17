# Tesla Integration GeoJSON Fix Summary

**Date**: December 5, 2025  
**Issue**: Missing fields (CPO name, address, postal code) in Tesla enriched GeoJSON output  
**Root Cause**: Schema mismatch between `normalise_tesla.py` and `enrichment.py` expectations

---

## Problem Analysis

The enrichment process (`enrichment.py`) expects specific OCPI field names that were not being used by the Tesla normalization module:

### Missing/Incorrect Fields

| Expected by Enrichment | Tesla Was Using | Status |
|------------------------|-----------------|--------|
| `cpo_name` | `operator_name` | ❌ Wrong field name |
| `address` | `address_street` | ❌ Split into multiple fields |
| `city` | `address_city` | ❌ Wrong field name |
| `postal_code` | `address_postcode` | ❌ Wrong field name |
| `country` | `address_country` | ❌ Wrong field name |
| `owner` | *(missing)* | ❌ Not present |
| `opening_times` | *(missing)* | ❌ Not present |
| `capabilities` (string) | *(list)* | ❌ Wrong data type |
| `tariff_ids` (string) | *(list)* | ❌ Wrong data type |

---

## Changes Made to `normalise_tesla.py`

### 1. Fixed CPO Name Field
```python
# Before:
"operator_name": cpo_name,

# After:
"cpo_name": cpo_name,  # Changed to match enrichment.py expectation
```

### 2. Built Proper Address Structure
```python
# Before:
"address_street": address.get("street"),
"address_city": address.get("city"),
"address_postcode": address.get("zip"),
"address_country": address.get("country"),

# After:
# Build full address string (matching OCPI normalise.py format)
address_parts = []
if address.get("street"):
    address_parts.append(address.get("street"))
if address.get("city") and address.get("city") != address.get("street"):
    address_parts.append(address.get("city"))
full_address = ", ".join(address_parts) if address_parts else None

"address": full_address,  # Single address field for enrichment
"city": address.get("city"),  # Standard OCPI field name
"postal_code": address.get("zip"),  # Standard OCPI field name
"country": address.get("country"),  # Standard OCPI field name
```

### 3. Added Missing Standard OCPI Fields
```python
"owner": cpo_name,  # Standard OCPI field for operator
"opening_times": None,  # Tesla Superchargers typically 24/7
```

### 4. Fixed Data Type Conversions
```python
# Capabilities: List → Comma-separated string
capabilities_list = ["CHARGING_PROFILE_CAPABLE", "RFID_READER"]
if is_accessible:
    capabilities_list.append("WHEELCHAIR_ACCESSIBLE")
"capabilities": ",".join(capabilities_list),  # Convert to comma-separated string

# Tariff IDs: List → Empty string
"tariff_ids": "",  # Empty string instead of empty list
```

### 5. Added `cpo_id` to Child Records
```python
# EVSE records
evse_record = {
    "cpo_id": cpo_id,  # Add cpo_id to match normalise.py
    # ...existing fields...
}

# Connector records
connector_record = {
    "cpo_id": cpo_id,  # Add cpo_id to match normalise.py
    # ...existing fields...
}
```

---

## Verification Results

### Run Command
```bash
python ev_ocpi_pipeline.py --network tesla --limit 10 -v
```

### Output Statistics
- **Public Network (GB-TSL-PUB)**: 166 sites, 1,709 EVSEs, 1,709 connectors
- **Private Network (GB-TSL-PRI)**: 121 sites, 1,358 EVSEs, 1,358 connectors
- **Total**: 287 sites, 3,067 EVSEs, 3,067 connectors

### Data Quality Checks (✅ All Passed)
- Missing/fallback 'id': 0
- Missing/fallback 'evse_uid': 0
- Missing/fallback 'connector_id': 0
- FK violations: 0
- Duplicate records: 0

### Enriched GeoJSON Sample (GB-TSL-PUB)
```json
{
  "cpo_id": "GB-TSL-PUB",
  "cpo_name": "Tesla Supercharger (Public)",
  "location_id": "GB-TSL-PUB-6696",
  "name": "Heartlands, UK",
  "address": "Heartlands Village Square, Rigghouse View, Whitburn",
  "city": "Whitburn",
  "postal_code": "EH47 0SE",
  "country": "United Kingdom",
  "last_updated": "2025-12-05T17:05:07Z",
  "evses_total": 4,
  "connectors_total": 4,
  "status_site_bucket": "On Site",
  "max_kw": 250,
  "avg_kw": 250.0,
  "dominant_level": "DC_150-349",
  "style_fill": "#FF7F00",
  "style_stroke": "#00AA00",
  "summary_hr": "4×CCS (Type 2) (up to 250 kW)"
}
```

### Coordinate Validation
- **Total features**: 166 (public) + 121 (private) = 287
- **Features with valid coordinates**: 287
- **Missing coordinates**: 0 ✅

### Power Level Classification
| Site | Power Bucket | Max kW | Summary |
|------|-------------|--------|---------|
| Hopwood Park | DC_150-349 | 250 | 36×CCS (Type 2) (up to 250 kW) |
| Charnock Richard | DC_150-349 | 150 | 12×CCS (Type 2) (up to 150 kW) |
| Maidstone | DC_45-149 | 130 | 6×CCS (Type 2) (up to 130 kW) |
| Barnsley | DC_45-149 | 130 | 2×CCS (Type 2) (up to 130 kW) |

---

## Key Takeaways

1. **Schema Alignment Critical**: Tesla normalization must match the exact field names expected by `enrichment.py`
2. **Data Type Consistency**: Lists must be converted to comma-separated strings for OCPI compatibility
3. **Address Handling**: Single `address` field + separate `city`/`postal_code`/`country` fields required
4. **Standard OCPI Fields**: All child records (EVSEs, connectors) need `cpo_id` field
5. **Coordinate Validation**: Float coercion working correctly; no array ambiguity errors

---

## Files Modified

- ✅ `normalise_tesla.py` - Fixed schema alignment with OCPI standards

## Files Working Correctly

- ✅ `fetch_tesla.py` - Fetching and filtering UK sites
- ✅ `enrichment.py` - Processing Tesla data with correct fields
- ✅ `ev_ocpi_pipeline.py` - Tesla processing integration
- ✅ `quality.py` - Data quality checks passing

---

## Status: ✅ RESOLVED

All fields are now properly encoded in the enriched GeoJSON output. The Tesla integration is fully compatible with the pipeline's enrichment and export processes.
