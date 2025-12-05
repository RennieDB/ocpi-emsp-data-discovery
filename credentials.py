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
    r = requests.get(versions_url, headers=headers, timeout=timeout)
    r.raise_for_status()
    payload = r.json()
    versions = []
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            versions = payload["data"]
        elif isinstance(payload.get("versions"), list):
            versions = payload["versions"]
    elif isinstance(payload, list):
        versions = payload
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
        raise OCPIRegistrationError("No OCPI versions returned")
    endpoints = target.get("endpoints")
    if not endpoints:
        vd = requests.get(target["url"], headers=headers, timeout=timeout)
        vd.raise_for_status()
        vd_payload = vd.json()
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
        raise OCPIRegistrationError("No 'locations' endpoint discovered during negotiation")
    if not cred_url:
        lg.warning("[GB-INS] Credentials endpoint not exposed; cannot perform registration")
    lg.info(f"[GB-INS] Negotiated version {target['version']} locations={loc_url} credentials={cred_url}")
    return {"version": target["version"], "locations": loc_url, "credentials": cred_url}

# ---- Registration flow ----

def _perform_registration(cred_url: str, token_a: str, headers: Dict, logger: Optional[logging.Logger]) -> str:
    lg = logger or logging.getLogger("credentials")
    token_b = uuid.uuid4().hex
    lg.info("[GB-INS] Performing OCPI credentials exchange (Token A -> B)")
    reg_headers = headers.copy()
    reg_headers["Authorization"] = f"Token {token_a}"  # ensure Token A
    body = {
        "token": token_b,
        "url": "https://example-emsp/ocpi/versions",  # placeholder; EMSP inbound not implemented
        "business_details": {
            "name": "E.ON EMSP Data Aggregator",
            "website": "https://www.eonenergy.com/",
        },
        "country_code": reg_headers.get("X-OCPI-Country-Code", "GB"),
        "party_id": reg_headers.get("X-OCPI-Party-ID", "DRN"),
    }
    r = requests.post(cred_url, headers=reg_headers, json=body, timeout=60)
    if r.status_code == 409:
        lg.warning("[GB-INS] Registration conflict (already registered). Attempting GET /credentials to retrieve existing Token C")
        get_resp = requests.get(cred_url, headers=reg_headers, timeout=60)
        if get_resp.status_code >= 300:
            raise OCPIRegistrationError(f"Conflict then GET failed: {get_resp.status_code} {get_resp.text[:200]}")
        cred_payload = get_resp.json()
    else:
        if r.status_code == 401:
            raise OCPIRegistrationError(f"Token A unauthorized: {r.text[:200]}")
        if r.status_code >= 300:
            raise OCPIRegistrationError(f"Registration failed: {r.status_code} {r.text[:200]}")
        cred_payload = r.json()
    # extract token C
    token_c = None
    if isinstance(cred_payload, dict):
        data = cred_payload.get("data") if isinstance(cred_payload.get("data"), dict) else cred_payload
        token_c = data.get("token") if isinstance(data, dict) else None
    if not token_c:
        raise OCPIRegistrationError("Credentials response missing token C")
    lg.info("[GB-INS] Acquired Token C (redacted)")
    return token_c

# ---- Public ensure function ----

def ensure_token_c_for_instavolt(versions_url: str, headers: Dict, reset: bool = False, logger: Optional[logging.Logger] = None) -> Dict:
    """Ensure we have Token C for InstaVolt. Returns updated headers with Token C.
    headers currently contain Authorization: Token <Token A>.
    """
    lg = logger or logging.getLogger("credentials")
    store = _load_store()
    entry = store.get("GB-INS", {})
    if reset and "token_c" in entry:
        lg.info("[GB-INS] Reset requested - removing stored Token C")
        entry.pop("token_c", None)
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
    if "token_c" not in entry:
        token_c = _perform_registration(cred_url, token_a, headers, lg)
        entry["token_c"] = token_c
        entry["acquired"] = dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")
        entry["version"] = endpoints.get("version")
        store["GB-INS"] = entry
        _save_store(store)
    else:
        token_c = entry["token_c"]
        lg.info("[GB-INS] Using stored Token C (redacted)")
    # Replace Authorization header with Token C
    headers["Authorization"] = f"Token {token_c}"
    headers["OCPI-Version"] = endpoints.get("version", "2.1.1")
    return headers
