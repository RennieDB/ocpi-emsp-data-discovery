# Quick Fix Summary: EcoMovement Trailing Slash Issue

## Problem
EcoMovement API returns **301 redirect** when URLs lack trailing slash, causing **authentication headers to be lost**.

## Solution
Add trailing slash to URL + set `raw_url: true` in config.

## Before (❌ Broken):
```yaml
GB-EON:
  ocpi_base: "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations"
  # Missing raw_url setting
```
**Result**: 301 redirect → Auth headers lost → 401 Unauthorized

## After (✅ Fixed):
```yaml
GB-EON:
  ocpi_base: "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations/"  # Added /
  raw_url: true  # Skip URL manipulation
```
**Result**: 200 OK → Direct response → Data retrieved successfully

## Test Results
```
With trailing slash:    200 ✅ Retrieved 5 locations
Without trailing slash: 301 ⚠️  Redirect detected, auth lost
```

## Applied To
- ✅ GB-EON (E.ON Drive Solutions)
- ✅ GB-IOY (IONITY)  
- ✅ GB-CPI (ChargePoint)

All using EcoMovement API with pagination support.

## Reference
- Full documentation: `docs/trailing_slash_fix.md`
- Test script: `test_trailing_slash_fix.py`
- Original issue: `ecomovement_test.py`
