#!/usr/bin/env python3
"""preprocess_mfg_locations.py
Standalone preprocessor to convert the raw MFG static export (data/Static/mfg_locations.json)
into an OCPI-like locations array matching the shape used in cached *_locations.json files
(e.g. GB-EON_locations.json) so the rest of the pipeline can consume it uniformly.

The mfg data is obtained manually by emailing Customer Care <CustomerCare@motorfuelgroup.com> and requesting it.
The API is under development (as of 14th November 2025)

Usage (from repo root):
  python preprocess_mfg_locations.py
Optionally provide custom input/output paths:
  python preprocess_mfg_locations.py --in data/Static/mfg_locations.json --out data/cache/GB-MFG_locations.json
"""
from __future__ import annotations
import json
import argparse
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_IN = BASE_DIR / "data" / "downloaded" / "mfg_locations.json"
DEFAULT_OUT = BASE_DIR / "data" / "static" / "GB-MFG_locations.json"

# Fields we keep at site level (others dropped):
SITE_KEEP = {
    "id", "name", "address", "city", "postal_code", "country", "state",
    "coordinates", "last_updated", "opening_times", "time_zone",
    "charging_when_closed", "energy_mix"
}

EVSE_KEEP = {
    "uid", "physical_reference", "evse_id", "status", "capabilities", "last_updated",
    "floor_level", "directions", "parking_restrictions", "connectors"
}

CONNECTOR_MAP = {
    # raw -> ocpi key maps
    "id": "id",
    "standard": "standard",
    "format": "format",
    "power_type": "power_type",
    "last_updated": "last_updated",
    # voltage/amperage -> max_voltage / max_amperage
    "voltage": "max_voltage",
    "amperage": "max_amperage",
    # tariff_id (singular) -> tariff_ids (array)
    "tariff_id": "tariff_ids",
}


def _empty_to_null(v: Any) -> Any:
    if v == [] or v == {}:
        return None
    return v


def calc_max_electric_power(raw: Dict[str, Any]) -> Optional[int]:
    v = raw.get("voltage")
    a = raw.get("amperage")
    try:
        if v is not None and a is not None:
            return int(float(v) * float(a))  # watts
    except Exception:
        return None
    return None


def transform_connector(raw: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for rk, ok in CONNECTOR_MAP.items():
        if rk in raw:
            if rk == "tariff_id":
                # wrap single tariff in list
                val = raw.get(rk)
                out[ok] = [str(val)] if val not in (None, "") else None
            else:
                out[ok] = raw.get(rk)
    # Derive max_electric_power (watts) if possible; else 0 to match sample cache style
    mw = calc_max_electric_power(raw)
    out["max_electric_power"] = mw if mw is not None else 0
    # Ensure keys exist even if missing
    out.setdefault("max_voltage", None)
    out.setdefault("max_amperage", None)
    return out


def transform_evse(raw: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in EVSE_KEEP:
        if k in raw:
            out[k] = raw.get(k)
    # Normalise empties
    out["directions"] = None  # MFG provides empty lists
    out["parking_restrictions"] = None if out.get("parking_restrictions") in (None, [], {}) else out.get("parking_restrictions")
    # Capabilities: ensure list
    caps = raw.get("capabilities") or []
    out["capabilities"] = caps
    # Connectors transform
    conns_in = raw.get("connectors") or []
    out["connectors"] = [transform_connector(c) for c in conns_in]
    # Ensure required fields present (align with cache examples)
    out.setdefault("floor_level", raw.get("floor_level"))
    return out


def transform_site(raw: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in SITE_KEEP:
        if k in raw:
            out[k] = raw.get(k)
    # Mandatory OCPI cache attributes
    out["party_id"] = ""  # unknown
    out["country_code"] = "GB"  # derive from country ISO3
    out["publish"] = True
    out["time_zone"] = raw.get("time_zone")  # already Europe/London
    out["directions"] = None  # raw has list; simplify
    # owner/operator/suboperator objects (names only)
    name = ((raw.get("operator") or {}).get("name") or
            (raw.get("owner") or {}).get("name") or
            raw.get("name"))
    ent = {"name": name, "website": None}
    out["owner"] = ent.copy()
    out["operator"] = ent.copy()
    out["suboperator"] = ent.copy()
    # energy_mix: keep if looks like OCPI dict else null to match other caches
    if not isinstance(out.get("energy_mix"), dict):
        out["energy_mix"] = None
    # charging_when_closed: keep boolean else default False
    out["charging_when_closed"] = bool(raw.get("charging_when_closed", False))
    # opening_times: keep structure or null
    ot = raw.get("opening_times")
    out["opening_times"] = ot if isinstance(ot, dict) else None
    # EVSEs
    evses = raw.get("evses") or []
    out["evses"] = [transform_evse(e) for e in evses]
    return out


def preprocess(in_path: Path, out_path: Path) -> None:
    if not in_path.exists():
        raise FileNotFoundError(f"Input file not found: {in_path}")
    with open(in_path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, list):
        raise ValueError("Expected top-level array in MFG input JSON")
    converted = [transform_site(site) for site in raw]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(converted, f, ensure_ascii=False, indent=2)
    print(f"Wrote OCPI-formatted MFG locations: {out_path} (sites: {len(converted)})")


def main():
    ap = argparse.ArgumentParser(description="Convert raw MFG static JSON to OCPI-style locations cache")
    ap.add_argument("--in", dest="in_path", default=str(DEFAULT_IN), help="Input MFG raw JSON path")
    ap.add_argument("--out", dest="out_path", default=str(DEFAULT_OUT), help="Output OCPI JSON path")
    args = ap.parse_args()
    preprocess(Path(args.in_path), Path(args.out_path))


if __name__ == "__main__":
    main()
