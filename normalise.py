"""Normalisation of OCPI locations -> sites/evses/connectors dataframes."""
from __future__ import annotations
import json
import pandas as pd

def normalise_locations(cpo_id: str, cpo_name: str, locations: list) -> tuple:
    sites, evses, conns = [], [], []
    for loc in locations or []:
        site_id = str(loc.get("id") or loc.get("name") or "")
        site_rec = {
            "cpo_id": cpo_id,
            "cpo_name": cpo_name,
            "id": site_id,
            "name": loc.get("name"),
            "address": loc.get("address"),
            "city": loc.get("city"),
            "postal_code": loc.get("postal_code"),
            "country": loc.get("country"),
            "coordinates_lat": (loc.get("coordinates") or {}).get("latitude"),
            "coordinates_lon": (loc.get("coordinates") or {}).get("longitude"),
            "last_updated": loc.get("last_updated"),
            "opening_times": json.dumps(loc.get("opening_times"), ensure_ascii=False) if loc.get("opening_times") else None,
            "parking_type": loc.get("parking_type"),
            "owner": (loc.get("operator") or {}).get("name") or cpo_name,
            "charging_when_closed": loc.get("charging_when_closed"),
        }
        sites.append(site_rec)
        for evse in loc.get("evses", []) or []:
            evse_uid = str(evse.get("uid") or evse.get("evse_id") or evse.get("physical_reference") or "")
            evse_rec = {
                "cpo_id": cpo_id,
                "location_id": site_id,
                "evse_uid": evse_uid,
                "status": evse.get("status"),
                "floor_level": evse.get("floor_level"),
                "physical_reference": evse.get("physical_reference"),
                "last_updated": evse.get("last_updated"),
                "capabilities": ",".join(evse.get("capabilities", []) or []),
            }
            evses.append(evse_rec)
            for c in evse.get("connectors", []) or []:
                conns.append({
                    "cpo_id": cpo_id,
                    "location_id": site_id,
                    "evse_uid": evse_uid,
                    "connector_id": str(c.get("id") or ""),
                    "standard": c.get("standard"),
                    "format": c.get("format"),
                    "power_type": c.get("power_type"),
                    # Support both OCPI standard (max_*) and variant field names (InstaVolt uses voltage/amperage/power)
                    "max_voltage": c.get("max_voltage") or c.get("voltage"),
                    "max_amperage": c.get("max_amperage") or c.get("amperage"),
                    "max_electric_power": c.get("max_electric_power") or c.get("power"),
                    "max_charge_rate": c.get("max_charge_rate"),
                    "tariff_ids": ",".join(c.get("tariff_ids", []) or []),
                    "last_updated": c.get("last_updated"),
                })
    sites_df = pd.DataFrame(sites)
    evses_df = pd.DataFrame(evses)
    conns_df = pd.DataFrame(conns)
    return sites_df, evses_df, conns_df

def derive_site_last_updated_from_children(sites_df, evses_df, conns_df):
    ts = conns_df[["location_id", "last_updated"]].dropna()
    if not ts.empty:
        ts["last_updated"] = pd.to_datetime(ts["last_updated"], errors="coerce", utc=True)
        agg = ts.groupby("location_id")["last_updated"].max().dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        sites_df = sites_df.merge(agg.rename("derived_last_updated"), left_on="id", right_index=True, how="left")
        sites_df["last_updated"] = sites_df["last_updated"].fillna(sites_df["derived_last_updated"])
        sites_df.drop(columns=["derived_last_updated"], inplace=True)
    return sites_df

def normalise_ampeco_locations(cpo_id: str, cpo_name: str, locations: list) -> tuple:
    """
    Normalise AMPECO API response to OCPI-like dataframes.
    
    Args:
        cpo_id: CPO identifier (e.g., "GB-EVS")
        cpo_name: CPO display name (e.g., "ev-smart")
        locations: List of location dictionaries from AMPECO API
        
    Returns:
        Tuple of (sites_df, evses_df, conns_df)
    """
    def _parse_voltage(voltage_value):
        """Parse voltage value that may be an integer, string, or range like '220-240'."""
        if not voltage_value:
            return None
        
        # Already an integer
        if isinstance(voltage_value, int):
            return voltage_value
            
        # Convert to string and clean
        voltage_str = str(voltage_value).strip()
        if not voltage_str:
            return None
            
        try:
            # Try simple integer conversion first
            return int(voltage_str)
        except ValueError:
            # Handle range format like "220-240"
            if "-" in voltage_str:
                try:
                    parts = voltage_str.split("-")
                    if len(parts) == 2:
                        # Take the maximum value from the range
                        low = int(parts[0].strip())
                        high = int(parts[1].strip())
                        return high
                except (ValueError, IndexError):
                    # Unable to parse range, return None
                    return None
            else:
                # Unable to parse voltage value, return None
                return None
    
    sites, evses, conns = [], [], []
    
    for loc in locations or []:
        site_id = str(loc.get("id", ""))
        
        # Extract location name from multilingual dict or plain string
        loc_name = loc.get("name")
        if isinstance(loc_name, dict):
            loc_name = loc_name.get("en") or next(iter(loc_name.values()), "")
        
        # Extract address from multilingual dict or plain string
        address = loc.get("address")
        if isinstance(address, dict):
            address = address.get("en") or next(iter(address.values()), "")
        
        # Extract coordinates
        geopos = loc.get("geoposition", {})
        lat = geopos.get("latitude")
        lon = geopos.get("longitude")
        
        # Build site record
        site_rec = {
            "cpo_id": cpo_id,
            "cpo_name": cpo_name,
            "id": site_id,
            "name": loc_name,
            "address": address,
            "city": loc.get("city"),
            "postal_code": loc.get("post_code"),
            "country": loc.get("country"),
            "coordinates_lat": lat,
            "coordinates_lon": lon,
            "last_updated": loc.get("lastUpdatedAt"),
            "opening_times": json.dumps(loc.get("working_hours"), ensure_ascii=False) if loc.get("working_hours") else None,
            "parking_type": None,  # Not provided by AMPECO
            "owner": cpo_name,
            "charging_when_closed": None,  # Not directly provided
        }
        sites.append(site_rec)
        
        # Process EVSEs
        ampeco_evses = loc.get("_ampeco_evses", [])
        for evse in ampeco_evses:
            evse_id = str(evse.get("id", ""))
            
            # Build EVSE record
            evse_rec = {
                "cpo_id": cpo_id,
                "location_id": site_id,
                "evse_uid": evse_id,
                "status": _map_ampeco_status(evse.get("hardwareStatus")),
                "floor_level": None,
                "physical_reference": evse.get("physicalReference"),
                "last_updated": loc.get("lastUpdatedAt"),  # Use location's timestamp if EVSE doesn't have one
                "capabilities": "",  # AMPECO doesn't expose capabilities
            }
            evses.append(evse_rec)
            
            # Process connectors
            for connector in evse.get("connectors", []):
                conn_id = str(connector.get("id", ""))
                
                # Map AMPECO connector types to OCPI standards
                conn_type = connector.get("type", "").lower()
                conn_format = connector.get("format", "").lower()
                
                # Calculate power from EVSE data
                max_power_kw = evse.get("maxPowerKw")
                max_power_w = max_power_kw * 1000 if max_power_kw else None
                
                # Get voltage/amperage if available
                max_voltage = _parse_voltage(evse.get("maxVoltage"))
                max_amperage = evse.get("maxAmperage")
                
                # Determine power type from current type
                current_type = evse.get("type", "").lower()
                power_type = "AC_3_PHASE" if current_type == "ac" and evse.get("phases") == "three_phase" else \
                            "AC_1_PHASE" if current_type == "ac" else \
                            "DC" if current_type == "dc" else None
                
                conn_rec = {
                    "cpo_id": cpo_id,                    "location_id": site_id,
                    "evse_uid": evse_id,
                    "connector_id": conn_id,
                    "standard": _map_ampeco_connector_type(conn_type),
                    "format": _map_ampeco_connector_format(conn_format),
                    "power_type": power_type,
                    "max_voltage": _parse_voltage(max_voltage),
                    "max_amperage": int(max_amperage) if max_amperage else None,
                    "max_electric_power": int(max_power_w) if max_power_w else None,
                    "max_charge_rate": None,  # Not provided by AMPECO
                    "tariff_ids": "",
                    "last_updated": loc.get("lastUpdatedAt"),
                }
                conns.append(conn_rec)
    
    sites_df = pd.DataFrame(sites)
    evses_df = pd.DataFrame(evses)
    conns_df = pd.DataFrame(conns)
    
    return sites_df, evses_df, conns_df


def _map_ampeco_status(ampeco_status: str) -> str:
    """Map AMPECO hardware status to OCPI status."""
    status_map = {
        "available": "AVAILABLE",
        "charging": "CHARGING",
        "occupied": "BLOCKED",
        "out_of_order": "OUTOFORDER",
        "offline": "OUTOFORDER",
        "reserved": "RESERVED",
    }
    return status_map.get(ampeco_status.lower() if ampeco_status else "", "UNKNOWN")


def _map_ampeco_connector_type(ampeco_type: str) -> str:
    """Map AMPECO connector type to OCPI standard."""
    type_map = {
        "type1": "IEC_62196_T1",
        "type2": "IEC_62196_T2",
        "ccs": "IEC_62196_T2_COMBO",
        "ccs1": "IEC_62196_T1_COMBO",
        "ccs2": "IEC_62196_T2_COMBO",
        "chademo": "CHADEMO",
        "tesla": "TESLA_S",
        "domestic": "DOMESTIC_F",
    }
    return type_map.get(ampeco_type, ampeco_type.upper())


def _map_ampeco_connector_format(ampeco_format: str) -> str:
    """Map AMPECO connector format to OCPI format."""
    format_map = {
        "socket": "SOCKET",
        "cable": "CABLE",
    }
    return format_map.get(ampeco_format, "SOCKET")
