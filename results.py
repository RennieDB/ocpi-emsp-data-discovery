"""Dataclasses for structured pipeline results (Phase 5).
Provides CPOResult and RunResult for clearer typing while preserving JSON schema.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict, field
from typing import Optional, Tuple, List, Any
import pandas as pd

@dataclass
class CPOResult:
    cpo_id: str
    cpo_name: str
    success: bool
    sites: int = 0
    evses: int = 0
    connectors: int = 0
    error: Optional[str] = None
    # Internal transient dataframes (excluded from summary export)
    data: Optional[Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]] = field(default=None, repr=False)

    def to_export_dict(self) -> dict:
        d = asdict(self)
        if "data" in d:
            del d["data"]
        return d

@dataclass
class RunResult:
    run_timestamp: str
    total_cpos: int
    successful_cpos: int
    failed_cpos: int
    total_sites: int
    total_evses: int
    total_connectors: int
    results: List[CPOResult]

    def to_json_dict(self) -> dict:
        return {
            "run_timestamp": self.run_timestamp,
            "total_cpos": self.total_cpos,
            "successful_cpos": self.successful_cpos,
            "failed_cpos": self.failed_cpos,
            "total_sites": self.total_sites,
            "total_evses": self.total_evses,
            "total_connectors": self.total_connectors,
            "results": [r.to_export_dict() for r in self.results],
        }
