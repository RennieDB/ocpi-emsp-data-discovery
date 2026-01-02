# AMPECO API Integration

**Status**: ✅ Complete  
**Date**: 2024-12-18  
**CPO**: ev-smart (GB-EVS)

## Overview

Full integration of AMPECO Public API v1.0/v2.0 for ev-smart charging network data. AMPECO requires fetching from multiple endpoints and merging the data, unlike standard OCPI which returns complete location objects.

## Architecture

### 1. Multi-Endpoint Fetch Strategy

AMPECO data requires three steps:
1. **Fetch `/resources/locations/v1.0`** - Location metadata with `public_charge_points_ids` array
2. **Fetch `/resources/evses/v2.0`** - EVSE details with `chargePointId` links and embedded `connectors` array
3. **Merge** - Match EVSEs to locations using `chargePointId` ∈ `public_charge_points_ids`

### 2. Pagination

AMPECO uses Laravel-style page-based pagination:
```json
{
  "data": [...],
  "links": {
    "first": "https://.../v1.0?page=1",
    "last": "https://.../v1.0?page=4",
    "next": "https://.../v1.0?page=2",
    "prev": null
  },
  "meta": {
    "current_page": 1,
    "per_page": 100,
    "total": 382
  }
}
```

Follow `links.next` until null.

## Implementation

### Files Modified

1. **`pagination.py`** - Added `fetch_ampeco_paginated()`
   - Handles Laravel-style `links.next` pagination
   - Includes 429 rate limit handling
   - Returns flat list of all data items

2. **`fetch.py`** - Added `fetch_ampeco_data()`
   - Routes when `pagination_mode == "ampeco"`
   - Fetches both endpoints with pagination
   - Builds EVSE lookup by `chargePointId`
   - Merges EVSEs into locations as `_ampeco_evses`

3. **`normalise.py`** - Added `normalise_ampeco_locations()`
   - Transforms AMPECO structure to OCPI-compliant dataframes
   - Maps multilingual fields (`{en: "..."}` → `"..."`)
   - Maps connector types (type2 → IEC_62196_T2)
   - Calculates power from `maxPowerKw`

4. **`ev_ocpi_pipeline.py`** - Added routing logic
   - Checks `pagination_mode` and routes to correct normalizer
   - Imports `normalise_ampeco_locations`

5. **`config/cpo_overrides.yml`** - Updated GB-EVS configuration
   - `ocpi_base`: points to `/locations/v1.0`
   - `pagination_mode: "ampeco"`
   - `pagination_size: 100`
   - `throttle_seconds: 0.5`

## AMPECO Data Structure

### Location Response
```json
{
  "id": 5,
  "name": {"en": "Ramside Hall Hotel"},
  "address": {"en": "Durham DH1 1TD, UK"},
  "geoposition": {"latitude": 54.7942638, "longitude": -1.5151375},
  "public_charge_points": 5,
  "public_charge_points_ids": [390, 391, 392, 393, 394],
  "post_code": "DH1 1TD",
  "city": "Durham",
  "country": "GB",
  "lastUpdatedAt": "2025-12-18T11:09:22+00:00"
}
```

### EVSE Response (v2.0)
```json
{
  "id": 32,
  "chargePointId": 16,
  "physicalReference": "3646",
  "type": "ac",
  "maxPowerKw": 22,
  "maxVoltage": "400",
  "maxAmperage": 32,
  "phases": "three_phase",
  "hardwareStatus": "available",
  "connectors": [
    {
      "id": 34,
      "type": "type2",
      "format": "socket",
      "status": "active"
    }
  ]
}
```

## Field Mappings

### Status Mapping
| AMPECO | OCPI |
|--------|------|
| available | AVAILABLE |
| charging | CHARGING |
| occupied | BLOCKED |
| out_of_order | OUTOFORDER |
| offline | OUTOFORDER |
| reserved | RESERVED |

### Connector Type Mapping
| AMPECO | OCPI |
|--------|------|
| type1 | IEC_62196_T1 |
| type2 | IEC_62196_T2 |
| ccs / ccs2 | IEC_62196_T2_COMBO |
| ccs1 | IEC_62196_T1_COMBO |
| chademo | CHADEMO |
| tesla | TESLA_S |

### Connector Format Mapping
| AMPECO | OCPI |
|--------|------|
| socket | SOCKET |
| cable | CABLE |

## Testing

### Test Script
Created `test_ampeco_evses.py` to inspect API responses:
```bash
python test_ampeco_evses.py
```

Results showed:
- ✅ v2.0 EVSEs endpoint includes connector arrays
- ✅ Page-based pagination with `links.next`
- ✅ Total of 382 EVSEs across 4 pages
- ✅ 100 records per page

### Running the Pipeline
```bash
python ev_ocpi_pipeline.py --cpo GB-EVS --no-since
```

Flags:
- `--cpo GB-EVS` - Process only ev-smart
- `--no-since` - Full fetch (no delta mode)
- `--limit 50` - Optional: limit locations for testing

## Configuration

### Required Secret
Add to `config/secrets.yml`:
```yaml
EVSMART_AMPECO_TOKEN: "your_bearer_token_here"
```

### Override Configuration
Already set in `config/cpo_overrides.yml`:
```yaml
GB-EVS:
  pagination_mode: "ampeco"
  ocpi_base: "https://cp.ev-smart.co.uk/public-api/resources/locations/v1.0"
  enable_pagination: true
  pagination_size: 100
  throttle_seconds: 0.5
```

## Rate Limiting

AMPECO API includes rate limit headers:
```
X-RateLimit-Limit: 1600
X-RateLimit-Remaining: 1599
```

The 429 rate limit handler will:
1. Parse `Retry-After` header
2. Log diagnostic information
3. Sleep for specified duration
4. Retry up to 3 times

## Output

Pipeline produces standard outputs:
- `data/output/sites_YYYYMMDDTHHMMSSZ_GB-EVS.csv`
- `data/output/evses_YYYYMMDDTHHMMSSZ_GB-EVS.csv`
- `data/output/connectors_YYYYMMDDTHHMMSSZ_GB-EVS.csv`

## What We Get

✅ **Location data**: Name, address, coordinates, postal code  
✅ **EVSE data**: Physical reference, status, power specs  
✅ **Connector data**: Type (Type 2, CCS, etc.), format (socket/cable), power ratings  
✅ **Availability status**: Real-time hardware status  

## Known Limitations

1. **No capabilities data** - AMPECO doesn't expose OCPI capabilities
2. **No tariff associations** - Connector tariff_ids left empty
3. **Single timestamp** - Uses location's `lastUpdatedAt` for all child objects
4. **AC/DC inference** - Power type derived from `type` field (ac/dc)

## Future Enhancements

1. If AMPECO adds capabilities to API, update normalizer
2. If tariff endpoint becomes available, fetch and link
3. Consider caching EVSE data separately to reduce API calls
4. Monitor for v3.0 API changes

## References

- AMPECO Documentation: https://developers.ampeco.com
- Test endpoints used:
  - `/resources/locations/v1.0` (page pagination)
  - `/resources/evses/v2.0` (page pagination with connectors)
