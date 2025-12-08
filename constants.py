"""Shared constants for OCPI pipeline (extracted Phase 1 refactor)."""
# Power level colour palette
COLOR_BY_LEVEL = {
    "DC_350+": "#FF4500",
    "DC_150-349": "#FF7F00",
    "DC_45-149": "#8E23F1",
    "DC_<45": "#9d7fd3",
    "AC_22kW": "#1F77B4",
    "AC_<=7kW": "#2CA02C",
    "Unknown": "#7F7F7F",
}

# Stroke colours by site status bucket
STROKE_BY_STATUS = {
    "On Site": "#00AA00",
    "InOperative": "#FF0000",
    "Planned": "#FFBF00",
    "Removed": "#808080",
    "Unknown": "#000000",
}

# Stroke colours by OCPI site status (for sites with direct status field)
STROKE_BY_SITE_STATUS = {
    "OPERATIONAL": "#00AA00",    # Green
    "AVAILABLE": "#00AA00",      # Green
    "PLANNED": "#FFBF00",        # Orange
    "INOPERATIVE": "#FF0000",    # Red
    "CLOSED": "#000000",         # Black
    "UNKNOWN": "#808080",        # Gray
}

# Human-readable connector standards
HUMAN_STANDARD = {
    "IEC_62196_T2": "Type 2 (socket)",
    "IEC_62196_T2_COMBO": "CCS (Type 2)",
    "CHADEMO": "CHAdeMO",
}

# Flattened bucket list used for legend & counts
POWER_BUCKETS = [
    "DC_350+",
    "DC_150-349",
    "DC_45-149",
    "DC_<45",
    "AC_22kW",
    "AC_<=7kW",
    "Unknown",
]

# Additional shared constants (Phase 3 refactor)
EVROAM_API = "https://www.evroam.org.uk/_functions/getRegister"
OCPI_LOCATIONS_SUFFIX = "/ocpi/2.2/locations"
DEFAULT_HEADERS = {
    "User-Agent": "ev-ocpi-pipeline/1.0 (+contact: david.rennie@eon.com)"
}
