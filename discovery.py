"""Discovery module: EV Roam fetch + override merging (Phase 3).
Extracted from legacy ev_ocpi_pipeline.py keeping same public function names.
Standard library + pandas + requests only.
"""
from __future__ import annotations
import json
import logging
from pathlib import Path
from typing import Dict, List, Optional
import pandas as pd
import requests
import yaml
from shapely.geometry import shape
from constants import EVROAM_API, DEFAULT_HEADERS

logger = logging.getLogger("discovery")

# ---- YAML / JSON helpers (minimal duplication kept local to avoid circular imports) ----

def load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}

# ---- EV Roam core ----

def fetch_evroam_register() -> List[dict]:
    r = requests.get(EVROAM_API, headers=DEFAULT_HEADERS, timeout=30)
    r.raise_for_status()
    payload = r.json()
    items = payload.get("items", [])
    logger.info(f"EV Roam returned {len(items)} records")
    return items

def filter_evroam_uk_operators(items: List[dict]) -> pd.DataFrame:
    df = pd.DataFrame(items)
    for col in ["title", "operatorId", "serviceProviderId", "website"]:
        if col not in df.columns:
            df[col] = None
    df = df[df["operatorId"].notna()].copy()
    df.rename(columns={"title": "operator_name"}, inplace=True)
    return df.reset_index(drop=True)

# ---- Overrides merging (kept identical logic) ----

def build_cpo_source_table(df_ops: pd.DataFrame, overrides: dict) -> pd.DataFrame:
    df = df_ops.copy()
    df["ocpi_base"] = None
    df["source"] = "evroam"
    df["headers"] = None
    df["query_params"] = None
    df["raw_url"] = False
    df["enable_pagination"] = False
    df["pagination_size"] = 1000
    df["pagination_mode"] = "standard"
    df["throttle_seconds"] = 0.0
    df["backoff_base"] = 0.0
    for override_key, config in (overrides.get("overrides", {}) or {}).items():
        ocpi_base = config.get("ocpi_base")
        if not ocpi_base:
            continue
        mask = df["operatorId"].eq(override_key)
        if not mask.any() and "operator_id" in config:
            actual_id = config["operator_id"]
            mask = df["operatorId"].eq(actual_id)
            if mask.any():
                logger.debug(f"Override '{override_key}' matched EV Roam ID '{actual_id}'")
        if mask.any():
            df.loc[mask, "ocpi_base"] = ocpi_base
            df.loc[mask, "source"] = "override"
            for idx in df[mask].index:
                df.at[idx, "headers"] = config.get("headers")
                df.at[idx, "query_params"] = config.get("query_params")
            df.loc[mask, "raw_url"] = config.get("raw_url", False)
            df.loc[mask, "enable_pagination"] = config.get("enable_pagination", False)
            df.loc[mask, "pagination_size"] = config.get("pagination_size", 1000)
            df.loc[mask, "pagination_mode"] = config.get("pagination_mode", "standard")
            df.loc[mask, "throttle_seconds"] = config.get("throttle_seconds", 0.0)
            df.loc[mask, "backoff_base"] = config.get("backoff_base", 0.0)
            df.loc[mask, "operatorId"] = override_key
        else:
            df = pd.concat([df, pd.DataFrame([{
                "operator_name": config.get("operator_name", override_key),
                "operatorId": override_key,
                "serviceProviderId": None,
                "website": config.get("website"),
                "ocpi_base": ocpi_base,
                "source": "override_only",
                "headers": config.get("headers"),
                "query_params": config.get("query_params"),
                "raw_url": config.get("raw_url", False),
                "enable_pagination": config.get("enable_pagination", False),
                "pagination_size": config.get("pagination_size", 1000),
                "pagination_mode": config.get("pagination_mode", "standard"),
                "throttle_seconds": config.get("throttle_seconds", 0.0),
                "backoff_base": config.get("backoff_base", 0.0)
            }])], ignore_index=True)
    return df
