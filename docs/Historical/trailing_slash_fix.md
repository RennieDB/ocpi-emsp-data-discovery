# EcoMovement URL Trailing Slash Fix

## Problem Identified

Testing with `ecomovement_test.py` revealed that EcoMovement's API has the following behavior:

```
URL WITHOUT trailing slash: /locations?limit=2
  → Returns 301 Redirect to /locations/?limit=2
  → During redirect, requests library DROPS authentication headers (HTTP security standard)
  → Result: 401 Unauthorized error

URL WITH trailing slash: /locations/?limit=2
  → Returns 200 OK directly
  → No redirect, headers preserved
  → Result: Success
```

## Root Cause

The URL resolution logic in `fetch_ocpi_locations()` was stripping trailing slashes:

```python
path = parsed.path.rstrip("/")  # Line 302 - removes trailing slash
```

Even when URLs ended with `/locations/`, they were being stripped to `/locations`, causing the redirect issue.

## Solution Applied

### 1. Updated `cpo_overrides.yml` for all EcoMovement CPOs:

```yaml
GB-EON:
  ocpi_base: "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations/"  # Added trailing slash
  raw_url: true  # Added to prevent URL manipulation
  
GB-IOY:
  ocpi_base: "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations/"  # Added trailing slash
  raw_url: true  # Added to prevent URL manipulation

GB-CPI:
  ocpi_base: "https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations/"  # Added trailing slash
  raw_url: true  # Added to prevent URL manipulation
```

### 2. Enhanced URL resolution logic in `ev_ocpi_pipeline.py`:

- Added logic to preserve trailing slashes when present
- Improved handling for `raw_url: true` configuration
- Added comments explaining the redirect/auth header issue

## Impact on URL Resolution

### When `raw_url: true` (EcoMovement CPOs):
- ✅ URL used exactly as specified in config
- ✅ No manipulation or path parsing
- ✅ Trailing slash preserved
- ✅ No redirects, auth headers retained

### When `raw_url: false` (Other CPOs):
- ✅ URL resolution logic now preserves trailing slashes
- ✅ If input has `/locations/`, output keeps `/locations/`
- ✅ Backward compatible with existing configs

## Is URL Resolution Still Needed?

**YES**, for these reasons:

1. **EV Roam discovery**: Many CPOs discovered via EV Roam don't provide the full `/locations` endpoint URL
   - They may only provide: `https://api.example.com/ocpi/2.2`
   - Resolution logic adds: `/locations` automatically

2. **Version path variations**: Different CPOs use different path structures:
   - Some: `/ocpi/2.2/locations`
   - Others: `/ocpi/2.2.1/locations`
   - Resolution handles version detection and fallback

3. **Override flexibility**: 
   - CPOs like GRIDSERVE, JOLT: Use `raw_url: false` (need resolution)
   - CPOs like EcoMovement: Use `raw_url: true` (skip resolution)

4. **Backward compatibility**: Existing configs without trailing slashes still work

## Testing

Run the validation test:
```powershell
python test_trailing_slash_fix.py
```

### Test Results (Confirmed 2025-11-12):

```
================================================================================
TRAILING SLASH VALIDATION TEST
================================================================================

With trailing slash (raw_url=True in config)
URL: https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations/
Expected: Should work directly without redirect
--------------------------------------------------------------------------------
Status: 200
✅ SUCCESS - No redirect needed
   Retrieved 5 locations

Without trailing slash (old config)
URL: https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations
Expected: Will get 301 redirect
--------------------------------------------------------------------------------
Status: 301
⚠️  REDIRECT DETECTED to: /ocpi/cpo/2.2.1/locations/?limit=5&offset=0
   ⚠️  Auth headers will be lost on redirect!
================================================================================
```

### Validation Confirmed:
- ✅ URLs with trailing slash work without redirect (200 OK)
- ✅ Auth headers preserved throughout request
- ✅ Pagination parameters correctly appended (`?limit=5&offset=0`)
- ✅ Without trailing slash causes 301 redirect (old behavior)
- ✅ Redirect includes query params but would lose auth headers

## Affected CPOs

### Using EcoMovement API (updated):
- GB-EON (E.ON Drive Solutions)
- GB-IOY (IONITY)
- GB-CPI (ChargePoint)

### Not affected (using different APIs):
- GB-GRD (GRIDSERVE) - has own API structure
- GB-JLT (JOLT) - uses query param auth, not headers
- GB-CPS (ChargePlace Scotland) - open data, no auth
- All EV Roam discovered CPOs - resolution logic still needed

## Recommendations

1. **For new EcoMovement CPOs**: Always use:
   ```yaml
   ocpi_base: "https://open-chargepoints.com/.../locations/"  # trailing slash
   raw_url: true
   ```

2. **For standard OCPI endpoints**: Use resolution logic (default):
   ```yaml
   ocpi_base: "https://api.example.com/ocpi/2.2"  # no /locations
   raw_url: false  # or omit (default)
   ```

3. **For custom APIs**: Decide based on their redirect behavior:
   - Test with/without trailing slash
   - Use `raw_url: true` if exact URL matters

## References

- Test script: `ecomovement_test.py`
- EcoMovement API docs: https://developers.eco-movement.com/v2.2.1/reference/locations-pcpr-api
- HTTP 301 redirect behavior: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/301
