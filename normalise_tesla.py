"""
Normalise Tesla Supercharger data to OCPI-like format.
Maps supercharge.info schema to internal pipeline format.
Splits into Public (otherEVs=True) and Private (otherEVs=False) networks.

Data source: supercharge.info API (community-maintained)
Note: This is a temporary solution until Tesla provides official OCPI feeds.
"""
import logging
from typing import List, Dict, Tuple
from datetime import datetime, timedelta, timezone
import pandas as pd

logger = logging.getLogger("pipeline.tesla")

CPO_ID_PUBLIC = "GB-TSL-PUB"
CPO_ID_PRIVATE = "GB-TSL-PRI"
CPO_NAME_PUBLIC = "Tesla Supercharger (Public)"
CPO_NAME_PRIVATE = "Tesla Supercharger (Private)"

# Map Tesla status to OCPI status (for GeoJSON stroke color)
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

def calculate_last_updated(status_days: int) -> str:
    """
    Calculate last_updated timestamp from statusDays.
    statusDays = number of days the site has been in current status.
    
    Args:
        status_days: Days since last status change
        
    Returns:
        ISO 8601 timestamp string (YYYY-MM-DDTHH:MM:SSZ)
    """
    if status_days is None:
        status_days = 0
    
    # Use UTC for consistency with OCPI timestamps
    last_change = datetime.now(timezone.utc) - timedelta(days=status_days)
    return last_change.strftime("%Y-%m-%dT%H:%M:%SZ")

def normalise_tesla_locations(sites: List[Dict]) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Convert Tesla supercharge.info data to normalised DataFrames.
    Splits into Public and Private networks based on 'otherEVs' flag.
    
    Args:
        sites: List of Tesla site dictionaries from supercharge.info API
        
    Returns:
        Tuple of (sites_df, evses_df, connectors_df)
    """
    sites_data = []
    evses_data = []
    connectors_data = []
    
    for site in sites:
        # Determine if site is public (open to non-Tesla) or private (Tesla-only)
        other_evs = site.get("otherEVs", False)
        cpo_id = CPO_ID_PUBLIC if other_evs else CPO_ID_PRIVATE
        cpo_name = CPO_NAME_PUBLIC if other_evs else CPO_NAME_PRIVATE
        
        # Generate site ID with appropriate prefix
        raw_id = site.get('id', 'UNKNOWN')
        site_id = f"{cpo_id}-{raw_id}"
        
        address = site.get("address", {})
        gps = site.get("gps", {})
        stalls_info = site.get("stalls", {})
        
        # Calculate last_updated from statusDays
        status_days = site.get("statusDays", 0)
        last_updated = calculate_last_updated(status_days)
        
        # Build address string with optional notes
        address_notes = site.get("addressNotes", "")
        
        # Build full address string (matching OCPI normalise.py format)
        address_parts = []
        if address.get("street"):
            address_parts.append(address.get("street"))
        if address.get("city") and address.get("city") != address.get("street"):
            address_parts.append(address.get("city"))
        full_address = ", ".join(address_parts) if address_parts else None
        
        # Map Tesla status to OCPI status
        raw_status = site.get("status", "").upper()
        mapped_status = TESLA_STATUS_MAP.get(raw_status, "UNKNOWN")

        # Site/Location level - use standard OCPI column names
        site_record = {
            "id": site_id,
            "cpo_id": cpo_id,
            "cpo_name": cpo_name,  # Changed from operator_name to match enrichment.py expectation
            "name": site.get("name", "Tesla Supercharger"),
            "address": full_address,  # Single address field for enrichment
            "city": address.get("city"),  # Standard OCPI field name
            "postal_code": address.get("zip"),  # Standard OCPI field name (not address_postcode)
            "country": address.get("country"),  # Standard OCPI field name
            "coordinates_lat": float(gps.get("latitude")) if isinstance(gps.get("latitude"), (int, float)) else None,
            "coordinates_lon": float(gps.get("longitude")) if isinstance(gps.get("longitude"), (int, float)) else None,            "last_updated": last_updated,
            "charging_when_closed": True,
            "parking_type": "ON_STREET",
            "owner": cpo_name,  # Standard OCPI field for operator
            "opening_times": None,  # Tesla Superchargers typically 24/7, no opening_times data from API
            # Tesla-specific metadata (kept for reference)
            "address_notes": address_notes if address_notes else None,
            "address_state": address.get("state"),
            "elevation_meters": site.get("elevationMeters"),
            "date_opened": site.get("dateOpened"),
            "status_days": status_days,
            "time_zone": "Europe/London",
            "facility_name": site.get("facilityName"),
            "location_id_external": site.get("locationId"),
            "other_evs": other_evs,
            "solar_canopy": site.get("solarCanopy", False),
            "battery": site.get("battery", False),
            "osm_id": site.get("osmId"),
            "plugshare_id": site.get("plugshareId"),
            "stalls_accessible": stalls_info.get("accessible", 0),
            "stalls_trailer_friendly": stalls_info.get("trailerFriendly", 0),
            "stalls_v4": stalls_info.get("v4", 0),
            "status": mapped_status,
            "raw_tesla_status": raw_status,  # Keep original for reference
        }
        sites_data.append(site_record)
        
        # EVSE level - create EVSEs based on stall count
        stall_count = site.get("stallCount", 0)
        power_kw = site.get("powerKilowatt", 250)
        v4_count = stalls_info.get("v4", 0)
        accessible_count = stalls_info.get("accessible", 0)
        trailer_count = stalls_info.get("trailerFriendly", 0)
        
        if stall_count > 0:
            connector_standard = "IEC_62196_T2_COMBO"
            
            for stall_idx in range(stall_count):
                evse_id = f"{site_id}-E{stall_idx+1:03d}"
                
                is_v4 = stall_idx < v4_count
                is_accessible = stall_idx < accessible_count
                is_trailer_friendly = stall_idx < trailer_count
                
                actual_power = power_kw
                if is_v4 and power_kw < 250:
                    actual_power = 250
                
                # Build capabilities list and convert to comma-separated string (matching normalise.py format)
                capabilities_list = ["CHARGING_PROFILE_CAPABLE", "RFID_READER"]
                if is_accessible:
                    capabilities_list.append("WHEELCHAIR_ACCESSIBLE")
                
                evse_record = {
                    "cpo_id": cpo_id,  # Add cpo_id to match normalise.py
                    "id": evse_id,
                    "location_id": site_id,
                    "location_uid": site_id,  # required by enriched exports/quality
                    "evse_id": evse_id,
                    "evse_uid": evse_id,      # required by quality.py
                    "status": "AVAILABLE" if mapped_status == "OPERATIONAL" else "UNKNOWN",
                    "status_last_updated": last_updated,
                    "capabilities": ",".join(capabilities_list),  # Convert to comma-separated string
                    "connectors_count": 1,
                    "physical_reference": f"Stall {stall_idx+1}",
                    "floor_level": None,
                    "last_updated": last_updated,
                    "parking_restrictions": ["EV_ONLY"],
                    "is_v4": is_v4,
                    "is_trailer_friendly": is_trailer_friendly,
                }
                evses_data.append(evse_record)
                
                connector_id = f"{evse_id}-C1"
                
                connector_record = {
                    "cpo_id": cpo_id,  # Add cpo_id to match normalise.py
                    "id": connector_id,
                    "location_id": site_id,
                    "location_uid": site_id,  # required by enriched exports/quality
                    "evse_id": evse_id,
                    "evse_uid": evse_id,      # align with expectations
                    "connector_id": connector_id,  # explicitly present for quality.py
                    "standard": connector_standard,
                    "format": "CABLE",
                    "power_type": "DC",
                    "max_voltage": 500 if not is_v4 else 1000,
                    "max_amperage": int(actual_power * 1000 / (500 if not is_v4 else 1000)) if actual_power else None,
                    "max_electric_power": actual_power,
                    "tariff_ids": "",  # Empty string instead of empty list to match normalise.py format
                    "terms_and_conditions": None,
                    "last_updated": last_updated,
                }
                connectors_data.append(connector_record)
    
    sites_df = pd.DataFrame(sites_data)
    evses_df = pd.DataFrame(evses_data)
    connectors_df = pd.DataFrame(connectors_data)
    
    if len(sites_df) > 0:
        public_count = (sites_df["cpo_id"] == CPO_ID_PUBLIC).sum()
        private_count = (sites_df["cpo_id"] == CPO_ID_PRIVATE).sum()
        
        if "status_days" in sites_df.columns:
            avg_status_days = sites_df["status_days"].mean()
            recent_updates = (sites_df["status_days"] < 7).sum()
            stale_updates = (sites_df["status_days"] > 365).sum()
            logger.info(f"Normalised Tesla data: {len(sites_df)} sites ({public_count} public, {private_count} private), "
                       f"{len(evses_df)} EVSEs, {len(connectors_df)} connectors")
            logger.info(f"Data freshness: avg {avg_status_days:.1f} days since status change, "
                       f"{recent_updates} recent (<7d), {stale_updates} stale (>365d)")
        else:
            logger.info(f"Normalised Tesla data: {len(sites_df)} sites ({public_count} public, {private_count} private), "
                       f"{len(evses_df)} EVSEs, {len(connectors_df)} connectors")
    else:
        logger.info(f"Normalised Tesla data: {len(sites_df)} sites, {len(evses_df)} EVSEs, {len(connectors_df)} connectors")
    
    return sites_df, evses_df, connectors_df
