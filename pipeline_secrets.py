"""Renamed secrets module to avoid stdlib name clash (Phase 3)."""
from __future__ import annotations
import os
import re
from pathlib import Path
import yaml

SECRET_PATTERN = re.compile(r"\{\{\s*(SECRET|ENV)\s*:\s*([A-Za-z0-9_]+)\s*\}\}")

__all__ = ["load_pipeline_secrets", "resolve_pipeline_placeholders", "SECRET_PATTERN"]

def load_pipeline_secrets(path: Path) -> dict:
    if not path.exists() or path.stat().st_size == 0:
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}

def resolve_pipeline_placeholders(value: str, secrets: dict) -> str:
    def repl(m):
        kind, name = m.group(1), m.group(2)
        if kind == "SECRET":
            if name in secrets:
                return str(secrets[name])
            raise KeyError(f"Missing SECRET '{name}' in secrets.yml")
        env_val = os.getenv(name)
        if env_val is None:
            raise KeyError(f"Missing ENV '{name}' in environment")
        return env_val
    return SECRET_PATTERN.sub(repl, value)
