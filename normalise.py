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
