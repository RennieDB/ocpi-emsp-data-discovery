# credentials.py
"""OCPI credential exchange support for InstaVolt (Token A -> B -> C).
Scoped so other CPOs remain unaffected.
"""
from __future__ import annotations
import json
import logging
import uuid
import datetime as dt
from pathlib import Path
from typing import Optional, Dict
import requests
import yaml
import time

class OCPIRegistrationError(Exception):
    pass

BASE_DIR = Path(__file__).resolve().parent
CONFIG_DIR = BASE_DIR / "config"
STORE_PATH = CONFIG_DIR / "ocpi_credentials.yml"

def _load_store() -> Dict:
    if not STORE_PATH.exists():
        return {}
    try:
        with open(STORE_PATH, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        if not isinstance(data, dict):
            return {}
        return data
    except Exception:
        return {}

def _save_store(data: Dict) -> None:
    try:
        STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(STORE_PATH, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, sort_keys=True)
    except Exception as e:
        raise OCPIRegistrationError(f"Failed to persist credentials store: {e}")

# ---- Endpoint discovery (versions + credentials) ----

def _discover_endpoints(versions_url: str, headers: Dict, timeout: int = 60, logger: Optional[logging.Logger] = None) -> Dict:
    lg = logger or logging.getLogger("credentials")
    lg.info(f"[GB-INS] Discovering OCPI endpoints (versions negotiation)")
    lg.debug(f"[GB-INS] GET {versions_url}")  # ✅ ADD
    lg.debug(f"[GB-INS] Request headers: {json.dumps(headers, indent=2)}")  # ✅ ADD
    
    try:
        r = requests.get(versions_url, headers=headers, timeout=timeout)
        r.raise_for_status()
    except requests.RequestException as e:  # ✅ ADD: Catch and log network errors
        lg.error(f"[GB-INS] Failed to GET /versions: {e}")
        if hasattr(e, 'response') and e.response is not None:
            lg.error(f"[GB-INS] Response body: {e.response.text[:500]}")
        raise OCPIRegistrationError(f"Versions endpoint failed: {e}")
    
    payload = r.json()
    lg.debug(f"[GB-INS] /versions response: {json.dumps(payload, indent=2)[:1000]}")  # ✅ ADD
    
    versions = []
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            versions = payload["data"]
        elif isinstance(payload.get("versions"), list):
            versions = payload["versions"]
    elif isinstance(payload, list):
        versions = payload
    
    if not versions:  # ✅ ADD: Early check
        lg.error(f"[GB-INS] No versions array found in response: {json.dumps(payload, indent=2)[:500]}")
        raise OCPIRegistrationError("No OCPI versions returned")
    
    norm = []
    for v in versions:
        if isinstance(v, dict):
            ver = v.get("version") or v.get("Version")
            url = v.get("url") or v.get("Url")
            eps = v.get("endpoints")
            if ver and url:
                norm.append({"version": ver, "url": url, "endpoints": eps})
    def _ver_key(s: str):
        try:
            return tuple(int(p) for p in s.split('.'))
        except Exception:
            return (0,)
    norm_sorted = sorted(norm, key=lambda x: _ver_key(x["version"]), reverse=True)
    target = next((e for e in norm_sorted if e["version"].startswith("2.")), norm_sorted[0] if norm_sorted else None)
    if not target:
        lg.error(f"[GB-INS] No compatible 2.x version found. Available: {[v['version'] for v in norm_sorted]}")
        raise OCPIRegistrationError("No OCPI 2.x versions available")
    
    lg.info(f"[GB-INS] Selected version: {target['version']}")  # ✅ Already exists, good!
    
    endpoints = target.get("endpoints")
    if not endpoints:
        lg.debug(f"[GB-INS] Fetching version details from {target['url']}")  # ✅ ADD
        
        try:
            vd = requests.get(target["url"], headers=headers, timeout=timeout)
            vd.raise_for_status()
        except requests.RequestException as e:  # ✅ ADD
            lg.error(f"[GB-INS] Failed to GET version details: {e}")
            raise OCPIRegistrationError(f"Version detail fetch failed: {e}")
        
        vd_payload = vd.json()
        lg.debug(f"[GB-INS] Version details response: {json.dumps(vd_payload, indent=2)[:1000]}")  # ✅ ADD
        
        if isinstance(vd_payload.get("data"), dict) and isinstance(vd_payload["data"].get("endpoints"), list):
            endpoints = vd_payload["data"]["endpoints"]
        elif isinstance(vd_payload.get("data"), list):
            endpoints = vd_payload["data"]
        elif isinstance(vd_payload.get("endpoints"), list):
            endpoints = vd_payload["endpoints"]
        elif isinstance(vd_payload, list):
            endpoints = vd_payload
    
    loc_url = None
    cred_url = None
    for ep in endpoints or []:
        if isinstance(ep, dict):
            ident = ep.get("identifier") or ep.get("Identifier") or ep.get("id")
            url_val = ep.get("url") or ep.get("Url")
            if ident == "locations" and url_val:
                loc_url = url_val
            if ident == "credentials" and url_val:
                cred_url = url_val
        # (ignore string-only shortcuts; InstaVolt returns dicts)
    if not loc_url:
        lg.error(f"[GB-INS] No 'locations' endpoint found in: {json.dumps(endpoints, indent=2)[:500]}")  # ✅ ADD
        raise OCPIRegistrationError("No 'locations' endpoint discovered")
    
    if not cred_url:
        lg.warning("[GB-INS] No 'credentials' endpoint found - cannot perform registration")  # ✅ Already exists
    
    lg.info(f"[GB-INS] ✅ Discovered endpoints - locations: {loc_url}, credentials: {cred_url}")  # ✅ ADD
    return {"version": target["version"], "locations": loc_url, "credentials": cred_url}

# ---- Registration flow ----

def _perform_registration(cred_url: str, token_a: str, headers: Dict, logger: Optional[logging.Logger], max_retries: int = 2) -> str:
    lg = logger or logging.getLogger("credentials")
    token_b = uuid.uuid4().hex
    lg.info("[GB-INS] Performing OCPI credentials exchange (Token A -> B)")
    
    reg_headers = headers.copy()
    reg_headers["Authorization"] = f"Token {token_a}"
    

    # Use cloudflare worker to provide valid OCPI responses to acheive token c
    body = {
        "token": token_b,
        
        "url": "https://ocpi-response-worker.mr-rennie.workers.dev/versions",
        "business_details": {
            "name": "E.ON Drive Solutions UK Ltd",
            "website": "https://www.eonenergy.com/",
        },
        "country_code": reg_headers.get("X-OCPI-Country-Code", "GB"),
        "party_id": reg_headers.get("X-OCPI-Party-ID", "DRN"),
    }
    
    lg.debug(f"[GB-INS] Registration body: {json.dumps(body, indent=2)}")  # ✅ ADD: Log payload
      # ✅ ADD: Retry loop
    for attempt in range(max_retries + 1):
        try:
            lg.info(f"[GB-INS] POST {cred_url} (attempt {attempt + 1}/{max_retries + 1})")
            r = requests.post(cred_url, headers=reg_headers, json=body, timeout=60)
            
            # ✅ ADD: Log the response body for debugging
            lg.debug(f"[GB-INS] POST response ({r.status_code}): {r.text[:500]}")
            
            if r.status_code == 409:
                # ...existing 409 handling...
                break  # Don't retry on conflict
            
            if r.status_code == 401:
                lg.error(f"[GB-INS] 401 Unauthorized - Token A invalid")
                raise OCPIRegistrationError(f"Token A unauthorized: {r.text[:200]}")
            
            if r.status_code >= 300:
                if attempt < max_retries:
                    lg.warning(f"[GB-INS] POST failed (status {r.status_code}), retrying...")
                    time.sleep(2 ** attempt)  # Exponential backoff
                    continue
                else:
                    raise OCPIRegistrationError(f"Registration failed: {r.status_code} {r.text[:200]}")
            
            cred_payload = r.json()
            break  # Success
            
        except requests.RequestException as e:
            last_error = e
            if attempt < max_retries:
                lg.warning(f"[GB-INS] Network error, retrying: {e}")
                time.sleep(2 ** attempt)
            else:
                raise OCPIRegistrationError(f"Registration failed after {max_retries} retries: {e}")
    
    # Extract token C
    token_c = None
    if isinstance(cred_payload, dict):
        data = cred_payload.get("data") if isinstance(cred_payload.get("data"), dict) else cred_payload
        token_c = data.get("token") if isinstance(data, dict) else None
    
    if not token_c:
        # ✅ ADD: Log the actual structure received
        lg.error(f"[GB-INS] Failed to extract Token C from response structure: {json.dumps(cred_payload, indent=2)[:1000]}")
        raise OCPIRegistrationError("Credentials response missing token C")
    
    lg.info(f"[GB-INS] ✅ Acquired Token C: {token_c[:8]}...")  # ✅ CHANGE: Show first 8 chars for debugging
    return token_c

# ---- Public ensure function ----

def ensure_token_c_for_instavolt(versions_url: str, headers: Dict, reset: bool = False, logger=None) -> tuple[Dict, str]:
    """
    Returns: (updated_headers, locations_url)
    """
    lg = logger or logging.getLogger("credentials")
    
    # ✅ ADD: Pre-flight validation
    required_headers = ["Authorization", "X-OCPI-Country-Code", "X-OCPI-Party-ID"]
    missing = [h for h in required_headers if h not in headers]
    if missing:
        raise OCPIRegistrationError(f"Missing required headers for InstaVolt: {missing}")
      # Validate versions_url format
    if not versions_url.rstrip('/').endswith('/versions'):
        lg.warning(f"[GB-INS] URL doesn't end with /versions: {versions_url} - this may fail")
    
    store = _load_store()
    entry = store.get("GB-INS", {})
    
    # ✅ Block reset attempts - Token A is no longer valid after registration
    if reset:
        raise OCPIRegistrationError(
            "Cannot reset InstaVolt credentials programmatically. "
            "Token A has been revoked after initial registration (OCPI 2.1.1 allows this). "
            "To re-register:\n"
            "1. Contact InstaVolt support to obtain a new Token A\n"
            "2. Update INSTAVOLT_TOKEN in config/secrets.yml\n"
            "3. Manually delete config/ocpi_credentials.yml\n"
            "4. Re-run the pipeline without --reset-instavolt-credentials"
        )
    
    # ✅ Check token age
    if "token_c" in entry and "acquired" in entry:
        acquired_str = entry["acquired"]
        try:
            acquired_dt = dt.datetime.fromisoformat(acquired_str.replace('Z', '+00:00'))
            age_days = (dt.datetime.now(dt.UTC) - acquired_dt).days
            
            if age_days > 365:  # Tokens typically valid for 1 year
                lg.warning(f"[GB-INS] Token C is {age_days} days old - may be expired")
                lg.warning("[GB-INS] If Token C is invalid, contact InstaVolt support for a new Token A")
            else:
                lg.debug(f"[GB-INS] Token C age: {age_days} days")
        except Exception as e:
            lg.warning(f"[GB-INS] Could not parse token acquisition date: {e}")
      # ✅ NEW: If Token C exists, skip version negotiation
    if "token_c" in entry and "locations_url" in entry:
        token_c = entry["token_c"]
        locations_url = entry["locations_url"]
        lg.info("[GB-INS] Using stored Token C - skipping version negotiation")
        
        # Replace Authorization header with Token C
        headers["Authorization"] = f"Token {token_c}"
        # InstaVolt requires Token C in both Authorization AND x-api-key headers
        headers["x-api-key"] = f"Token {token_c}"
        headers["OCPI-Version"] = entry.get("version", "2.1.1")
        
        return headers, locations_url
    
    # ✅ Only run version negotiation if Token C doesn't exist
    token_a = None
    # Extract Token A from Authorization header (format 'Token <value>')
    auth_val = headers.get("Authorization")
    if isinstance(auth_val, str) and auth_val.startswith("Token "):
        token_a = auth_val.replace("Token ", "", 1).strip()
    if not token_a:
        raise OCPIRegistrationError("Token A not present in headers for InstaVolt")
    # Discover endpoints (also sets version, credentials URL)
    endpoints = _discover_endpoints(versions_url, headers, logger=lg)
    cred_url = endpoints.get("credentials")
    if not cred_url:
        raise OCPIRegistrationError("Credentials endpoint missing for InstaVolt; cannot exchange tokens")
    
    # Perform registration
    token_c = _perform_registration(cred_url, token_a, headers, lg)
    entry["token_c"] = token_c
    entry["acquired"] = dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")
    entry["version"] = endpoints.get("version")
    entry["locations_url"] = endpoints.get("locations")
    store["GB-INS"] = entry
    _save_store(store)
      # Replace Authorization header with Token C
    headers["Authorization"] = f"Token {token_c}"
    # InstaVolt requires Token C in both Authorization AND x-api-key headers
    headers["x-api-key"] = f"Token {token_c}"
    headers["OCPI-Version"] = endpoints.get("version", "2.1.1")
    
    locations_url = endpoints.get("locations")
    if not locations_url:
        raise OCPIRegistrationError("No locations endpoint discovered")
    
    return headers, locations_url
