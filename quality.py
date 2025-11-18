"""Data quality logging (Phase 3)."""
from __future__ import annotations
import logging

logger = logging.getLogger("quality")

def log_data_quality(sites_df, evses_df, conns_df, logger, echo_to_console: bool = False):
    s_missing = (sites_df["id"].isna() | (sites_df["id"] == "")).sum()
    e_missing = (evses_df["evse_uid"].isna() | (evses_df["evse_uid"] == "")).sum()
    c_missing = (conns_df["connector_id"].isna() | (conns_df["connector_id"] == "")).sum()
    site_ids = set(sites_df["id"].astype(str))
    evse_fk_missing = (~evses_df["location_id"].astype(str).isin(site_ids)).sum()
    conn_fk_missing_site = (~conns_df["location_id"].astype(str).isin(site_ids)).sum()
    evse_dupes = evses_df.duplicated(subset=["location_id", "evse_uid"]).sum()
    conn_dupes = conns_df.duplicated(subset=["location_id", "evse_uid", "connector_id"]).sum()
    lines = [
        "----- Data Quality Report -----",
        f"Sites: {len(sites_df):,}  Missing/fallback 'id': {s_missing:,}",
        f"EVSEs: {len(evses_df):,}  Missing/fallback 'evse_uid': {e_missing:,}",
        f"Connectors: {len(conns_df):,}  Missing/fallback 'connector_id': {c_missing:,}",
        f"FK: EVSE.location_id not in Sites: {evse_fk_missing:,}",
        f"FK: Connector.location_id not in Sites: {conn_fk_missing_site:,}",
        f"Uniqueness: Duplicate (location_id, evse_uid) in EVSEs: {evse_dupes:,}",
        f"Uniqueness: Duplicate (location_id, evse_uid, connector_id) in Connectors: {conn_dupes:,}",
        "-----------------------------------------------",
    ]
    msg = "\n".join(lines)
    logger.info(msg)
    if echo_to_console:
        print(msg)
