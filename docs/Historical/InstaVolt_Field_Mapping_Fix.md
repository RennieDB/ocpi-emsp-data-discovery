# InstaVolt Field Mapping Fix

## Issue
InstaVolt's enriched GeoJSON was categorizing all connectors as "Unknown" power level, resulting in incorrect dominant_level and style_fill values.

## Root Cause
InstaVolt's OCPI implementation uses non-prefixed field names in connector data:
- `voltage` instead of `max_voltage`
- `amperage` instead of `max_amperage`
- `power` instead of `max_electric_power`

The normalization code in `normalise.py` was only looking for the OCPI standard `max_*` prefixed fields, so these values were not captured.

## Example InstaVolt Data
```json
{
  "id": "GBCPIP2100305*1*181",
  "voltage": 500,
  "amperage": 100,
  "standard": "IEC_62196_T2_COMBO",
  "power_type": "DC"
}
```

## Solution
Updated `normalise.py` to support both field naming conventions using fallback pattern:

```python
"max_voltage": c.get("max_voltage") or c.get("voltage"),
"max_amperage": c.get("max_amperage") or c.get("amperage"),
"max_electric_power": c.get("max_electric_power") or c.get("power"),
```

This approach:
- ✅ Prioritizes OCPI standard fields (`max_*`) when present
- ✅ Falls back to variant fields (InstaVolt style) when standard fields are absent
- ✅ Maintains backward compatibility with all existing CPOs
- ✅ Makes pipeline more resilient to OCPI implementation variations

## Results
After applying the fix:
- **Before**: `dominant_level: "Unknown"`, `max_kw: null`, `style_fill: "#7F7F7F"` (gray)
- **After**: `dominant_level: "DC_45-149"`, `max_kw: 50`, `style_fill: "#8E23F1"` (purple)

### Verification
InstaVolt connectors now correctly calculated:
- 500V × 100A = 50kW → categorized as `DC_45-149` power bucket
- All 843 InstaVolt sites now have correct power classifications
- 4,583 connectors successfully enriched with power data

## Files Modified
- `normalise.py`: Updated connector field extraction logic (lines 49-51)

## Testing
Tested with InstaVolt data (GB-INS):
- 843 locations processed successfully
- 2,552 EVSEs enriched
- 4,583 connectors with correct power levels

## Date
December 16, 2025
