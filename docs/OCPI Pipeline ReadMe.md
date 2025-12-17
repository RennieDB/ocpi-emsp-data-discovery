# EV OCPI Pipeline Documentation

## Overview

The EV OCPI Pipeline is a Python application that discovers, fetches, and normalizes electric vehicle charging point data from UK charging point operators (CPOs) using the OCPI (Open Charge Point Interface) standard. It now adopts a modular architecture (Phases 1–4 refactor) replacing the previous monolithic script while preserving CLI flags and output formats. A run manifest snapshot and structured dataclass summaries (Phase 5) were introduced.

## Key Features

- **Automated Discovery**: Fetches operator registry from EV Roam UK
- **OCPI Integration**: Retrieves charging location data via standardized OCPI 2.2+ APIs with version negotiation
- **Per-CPO Processing**: Individual operator processing with error isolation and resilience
- **Delta Mode**: Incremental updates using date-based filtering for efficient data collection
- **Intelligent Caching**: Age-based cache management with configurable refresh policies
- **Testing Controls**: Configurable limits for development and testing scenarios
- **Geographic Filtering**: Supports regional filtering using GeoJSON boundary files
- **Per-CPO Export**: Focus on per-CPO outputs (aggregated legacy export deprecated; use external `Collate_qgis_data.py` for aggregation)
- **Enhanced GeoJSON**: Enriched location data with power levels, status, and styling (unchanged property names)
- **Comprehensive Logging**: Plain-text logging with configurable verbosity levels
- **Flexible Configuration**: YAML-based operator overrides with secret/env placeholder resolution
- **Secure Authentication**: Secrets file renamed to `pipeline_secrets.py` to avoid stdlib shadowing
- **Error Resilience**: Continue processing on individual CPO failures with detailed reporting
- **Pagination Support**: Dedicated pagination module with backoff and partial recovery
- **Run Manifest**: Snapshot JSON `run_manifest_{timestamp}.json` written before processing
- **Structured Results**: Dataclasses `CPOResult` and `RunResult` for summaries
- **Temporary Tesla Integration**: Supercharge.info data integration until Tesla's official OCPI feed is available

## Architecture

### Data Flow

1. **Discovery Phase**: Fetch UK operator registry from EV Roam
2. **Configuration**: Load operator overrides, secrets, and regional boundaries
3. **Delta Processing**: Calculate time window for incremental updates (default: last 72 hours)
4. **Data Collection**: Query OCPI endpoints for each configured operator with appropriate filters
5. **Normalization**: Convert OCPI responses to standardized format
6. **Filtering**: Apply geographic and operator filters
7. **Export**: Generate timestamped CSV and GeoJSON outputs

### Data Structure

The pipeline normalizes OCPI data into three related tables:

- **Sites**: Charging locations with coordinates and metadata
- **EVSEs**: Electric Vehicle Supply Equipment units
- **Connectors**: Individual charging connectors with power specifications

## Module Structure

| Module | Purpose |
|--------|---------|
| `constants.py` | Shared constants (color palettes, buckets, API defaults) |
| `enrichment.py` | GeoJSON enrichment (power/status buckets, styling) |
| `discovery.py` | EV Roam registry fetch + overrides merge |
| `regions.py` | Region GeoJSON load & spatial filtering |
| `fetch.py` | OCPI locations fetch + versions negotiation logic |
| `fetch_tesla.py` | Tesla Supercharger data fetch from supercharge.info (temporary) |
| `pagination.py` | Offset pagination, 429 handling, backoff, partial exception types |
| `normalise.py` | OCPI → Sites/EVSEs/Connectors DataFrame normalization |
| `normalise_tesla.py` | Tesla data → OCPI-like Sites/EVSEs/Connectors normalization (temporary) |
| `quality.py` | Data quality summary logging |
| `pipeline_secrets.py` | Secrets/env placeholder resolution, using secrets.yml |
| `logging_config.py` | Central logging configuration setup |
| `results.py` | Dataclasses for structured run and CPO summaries |
| `ev_ocpi_pipeline.py` | Thin orchestration layer / CLI entrypoint |
| `Collate_qgis_data.py` | External optional post-run aggregation (unchanged) |

Legacy duplicate logic (pagination, versions negotiation, enrichment, discovery, region filtering, data quality, export aggregation) was removed from `ev_ocpi_pipeline.py`.

## Installation & Setup

### Dependencies

Install required packages from [`requirements.txt`](requirements.txt):

```bash
pip install -r requirements.txt
```

Required packages:

- `requests` - HTTP client for API calls
- `pandas` - Data manipulation and analysis
- `pyyaml` - YAML configuration parsing
- `shapely` - Geometric operations for regional filtering
- `geojson` - GeoJSON format support

### Configuration Files

#### Secrets Management ([`config/secrets.yml`](config/secrets.yml))

Store sensitive API credentials (excluded from version control):

```yaml
# config/secrets.yml - Keep this file OUT of version control
GRIDSERVE_SUBSCRIPTION_KEY: "your-actual-key-here"
ECO_MOVEMENT_TOKEN: "your-token-here"
ANOTHER_PROVIDER_KEY: "your-other-key"
INSTAVOLT_TOKEN: "your-instavolt-token"
```

**Important**: Add `config/secrets.yml` to your `.gitignore` to prevent credential exposure.

#### Operator Overrides ([`config/cpo_overrides.yml`](config/cpo_overrides.yml))

Configure OCPI endpoints and authentication for each operator:

```yaml
overrides:
  GB-GRD:
    operator_name: "GRIDSERVE"
    ocpi_base: "https://api.gridserve.com/ocpi/v1"
    headers:
      ec-subscription-key: "{{SECRET:GRIDSERVE_SUBSCRIPTION_KEY}}"
    notes: "Requires subscription key from secrets.yml"
  GB-ECO:
    operator_name: "Eco-Movement"
    ocpi_base: "https://api.eco-movement.com/ocpi/2.2"
    headers:
      Authorization: "Bearer {{SECRET:ECO_MOVEMENT_TOKEN}}"
    notes: "Bearer token authentication"
  GB-INS:
    operator_name: "InstaVolt"
    ocpi_base: "https://api.instavolt.com/ocpi/versions"
    raw_url: false
    notes: "Requires OCPI credential exchange"
```

**Placeholder Syntax**:

- `{{SECRET:KEY_NAME}}` - References `config/secrets.yml`
- `{{ENV:VARIABLE_NAME}}` - References environment variables

#### Regional Boundaries ([`config/regions.geojson`](config/regions.geojson))

Define geographic regions for filtering (GeoJSON FeatureCollection format):

```json
{
  "type": "FeatureCollection",
  "features": [
    {
      "type": "Feature",
      "properties": {"name": "London"},
      "geometry": {
        "type": "Polygon",
        "coordinates": [...]
      }
    }
  ]
}
```

## OCPI Credential Exchange (InstaVolt Specific)

The pipeline now supports the OCPI credential exchange flow for InstaVolt (GB-INS) which has implemented full OCPI registration. Other CPOs continue to use existing header-based or open access methods; no behavior changes for them.

### Token Lifecycle

- Token A: Provided offline by InstaVolt (stored in `secrets.yml` via `INSTAVOLT_TOKEN`). Used only to perform the initial /credentials exchange.
- Token B: Ephemeral token generated by the pipeline (UUID4) and sent in the POST body to `/credentials`.
- Token C: Returned by InstaVolt in the credentials response and persisted locally for reuse across runs.

Once Token C is received, Token A becomes invalid for subsequent authenticated data requests. Therefore Token C must persist between runs.

### Persistence

`config/ocpi_credentials.yml` (git-ignored) stores:

```yaml
GB-INS:
  token_c: <redacted>
  acquired: <ISO timestamp>
  version: "2.1.1"
  locations_url: "https://emsp-data-aggregator.prod.emsp.instavolt.co.uk/data-aggregator/emsp/2.1.1/locations"
```

If this file contains a valid `token_c` and `locations_url`, the pipeline skips re-registration and version negotiation, using Token C directly for `/locations` requests.

### InstaVolt Custom Header Requirements

InstaVolt's API gateway requires Token C in **two headers** for authentication:

1. **Standard OCPI**: `Authorization: Token <token_c>`
2. **API Gateway**: `x-api-key: Token <token_c>`

This is handled automatically by the credential exchange logic - no manual configuration required. The `x-api-key` header is a technical requirement of InstaVolt's infrastructure, not part of the OCPI 2.1.1 specification.

### Flow Summary

1. Detect override: `raw_url: false` and `ocpi_base` ends with `/versions` for GB-INS.
2. Check for stored Token C in `config/ocpi_credentials.yml`:
   - **If found**: Skip version negotiation, use Token C directly with both required headers
   - **If missing**: Proceed with credential exchange
3. Discover versions and endpoints (including `credentials`).
4. If no stored Token C (or reset requested):
   - Generate Token B.
   - POST body: `{token: TokenB, url: "https://example-emsp/ocpi/versions", business_details, country_code, party_id}` using `Authorization: Token <TokenA>`.
   - Extract Token C from response (`data.token`).
   - Persist Token C with acquired timestamp, version, and locations URL.
5. Replace Authorization header with `Token <TokenC>` **and** add `x-api-key: Token <TokenC>` for subsequent `/locations` fetch.
6. If a 409 Conflict occurs, perform GET `/credentials` with Token A to retrieve existing Token C.
7. Errors raise `OCPIRegistrationError`; GB-INS is marked failed without affecting other CPO processing.

### CLI Flag

`--reset-instavolt-credentials` forces deletion of stored Token C before negotiation, triggering a fresh exchange.

### Logging Examples

**First-time credential exchange**:

```text
[GB-INS] Discovering OCPI endpoints (versions negotiation)
[GB-INS] Negotiated version 2.1.1 locations=https://.../locations credentials=https://.../credentials
[GB-INS] Performing OCPI credentials exchange (Token A -> B)
[GB-INS] Acquired Token C (redacted)
```

**Subsequent runs with stored Token C**:

```text
[GB-INS] Using stored Token C - skipping version negotiation
[GB-INS] Starting paginated fetch from https://.../locations
```

(Full token values are never logged. Authorization header shows first 8 characters only in debug mode.)

### Testing Without Real Token A

Use one of:

- Dummy file entry (`config/ocpi_credentials.yml`) with `token_c: DUMMY_TOKEN_C_TESTING_ONLY` to simulate reuse path.
- Override `ocpi_base` temporarily to a local stub server returning mocked `/versions`, version detail, and `/credentials` responses.
- Pytest monkeypatch `requests.get` / `requests.post` to return canned JSON for negotiation & registration.

### Safety & Scope

- Registration code is hard-scoped to `GB-INS`; other CPOs unaffected.
- If future CPOs require registration, add a similar override with `/versions` endpoint and extend logic accordingly.
- Removal of `ocpi_credentials.yml` or use of the reset flag will trigger a new exchange next run.

### Failure Modes

| Scenario | Outcome | Action |
|----------|---------|--------|
| Token A invalid (401) | GB-INS marked failed | Verify `INSTAVOLT_TOKEN` in `secrets.yml` |
| Missing credentials endpoint | Failure | Contact CPO / verify OCPI implementation |
| Conflict (409) + GET success | Token C reused | No action |
| Conflict + GET failure | Failure | Manual investigation |
| Credentials response missing `token` | Failure | Raise issue with CPO |

## Temporary Tesla Supercharger Integration

Until Tesla publishes an official OCPI feed, the pipeline temporarily integrates Tesla Supercharger location data from the public **Supercharge.info** dataset.

### Data Source

- **API Endpoint**: <https://supercharge.info/service/supercharge/allSites>
- **Data Format**: JSON containing global Tesla Supercharger sites (~9,940 sites worldwide)
- **UK Filtering**: Sites where `address.country == "United Kingdom"` (~287 sites)
- **Update Frequency**: Cached data with configurable refresh (same as other CPOs)

### Network Split by Accessibility

Tesla sites are split into two pseudo-CPO networks based on the `otherEVs` field:

| CPO ID | Name | Description | Accessibility |
|--------|------|-------------|---------------|
| `GB-TSL-PUB` | Tesla Supercharger (Public) | Open to non-Tesla EVs | `otherEVs = true` |
| `GB-TSL-PRI` | Tesla Supercharger (Private) | Tesla vehicles only | `otherEVs = false` |

### Data Mapping

The Tesla data is normalized to match the pipeline's OCPI-like schema:

#### Tesla Sites Table

- **Location ID**: Generated from site ID (`TSL-{id}`)
- **Name**: Site name
- **Address**: Full address from `address` object
- **Coordinates**: `gps.latitude` / `gps.longitude` (coerced to float)
- **Last Updated**: Computed as `today (UTC) - statusDays` (NOT `dateOpened`)
- **Metadata**: Includes `elevationMeters`, `addressNotes`, facility flags (`solar_canopy`, `battery`)
- **External IDs**: `osm_id`, `plugshare_id` when available

#### Tesla EVSEs Table

- **EVSE UID**: Format `{site_id}-E{stall_number}` (e.g., `TSL-12345-E001`)
- **Location UID**: Required for quality checks and enriched GeoJSON
- **Status**: Mapped from site status (`OPEN` → `AVAILABLE`)
- **Capabilities**: `CHARGING_PROFILE_CAPABLE`, `RFID_READER`, plus `WHEELCHAIR_ACCESSIBLE` for accessible stalls
- **Connector Count**: 1 per EVSE (stall)
- **Flags**: `is_v4`, `is_trailer_friendly` based on stall type

#### Tesla Connectors Table

- **Connector ID**: Format `{evse_id}-C1` (required by `quality.py`)
- **Connector UID**: Same as connector ID
- **EVSE UID**: Parent EVSE identifier
- **Location UID**: Required for schema consistency
- **Standard**: `IEC_62196_T2_COMBO` (CCS)
- **Format**: `CABLE`
- **Power Type**: `DC`
- **Power Specs**:
  - V4 stalls: `max_voltage = 1000V`, power up to 250kW+
  - Standard stalls: `max_voltage = 500V`, power from `powerKilowatt` field
  - `max_amperage`: Calculated from power and voltage

### CLI Usage

```bash
# Process Tesla data only (with limits for testing)
python ev_ocpi_pipeline.py --network tesla --limit 50 -v

# Process Tesla with cache (7-day refresh)
python ev_ocpi_pipeline.py --network tesla --use-cache --upd-cache 7 -v

# Process Tesla alongside other CPOs
python ev_ocpi_pipeline.py --use-cache --upd-cache 7 --continue-on-error -v

# Aliases supported: "tesla", "tsl", "supercharger"
python ev_ocpi_pipeline.py --network supercharger -v
```

### Output Files

Separate per-CPO outputs are generated for each network:

```text
data/output/
├── GB-TSL-PUB/
│   ├── GB-TSL-PUB_sites_{timestamp}.csv
│   ├── GB-TSL-PUB_evses_{timestamp}.csv
│   ├── GB-TSL-PUB_connectors_{timestamp}.csv
│   ├── GB-TSL-PUB_sites_{timestamp}.geojson
│   └── GB-TSL-PUB_sites_{timestamp}_enriched.geojson
└── GB-TSL-PRI/
    ├── GB-TSL-PRI_sites_{timestamp}.csv
    ├── GB-TSL-PRI_evses_{timestamp}.csv
    ├── GB-TSL-PRI_connectors_{timestamp}.csv
    ├── GB-TSL-PRI_sites_{timestamp}.geojson
    └── GB-TSL-PRI_sites_{timestamp}_enriched.geojson
```

### Caching Behavior

- **Cache files**: `data/cache/GB-TSL-PUB_locations.json`, `GB-TSL-PRI_locations.json`
- **Cache logic**: Standard age-based refresh (same as OCPI CPOs)
- **Cache sharing**: Both networks share the same source data but cache separately after normalization

### Compatibility

The Tesla integration is fully compatible with existing pipeline components:

- ✅ **Quality Checks**: Includes required fields (`evse_uid`, `connector_id`, `location_uid`)
- ✅ **Enriched GeoJSON**: Power levels, status aggregation, connector summaries
- ✅ **Region Filtering**: Geographic filtering works as expected
- ✅ **Export Functions**: Standard CSV and GeoJSON outputs
- ✅ **Data Freshness**: `last_updated` computed from `statusDays` for delta tracking

### Known Limitations & Warnings

#### Coordinate Warnings

If you see warnings like `"Skipping invalid coordinates: truth value of an empty array is ambiguous"`:
- Caused by non-scalar coordinate values or arrays
- Normalization coerces coordinates to scalar floats; invalid values set to `None`
- Does not affect valid sites; only filters out malformed data

#### Power Specifications

- V4 stalls detected from `stalls.v4` count
- Default power is `powerKilowatt` from site level
- V4 stalls upgraded to minimum 250kW if site default is lower

#### Status Mapping

- Site-level status only (no individual stall status from API)
- All stalls inherit site status: `OPEN` → `AVAILABLE`, others → `UNKNOWN`

### Implementation Modules

- **`fetch_tesla.py`**: Fetches and filters UK sites from supercharge.info
- **`normalise_tesla.py`**: Normalizes Tesla data to OCPI-like Sites/EVSEs/Connectors DataFrames
- **Integration**: `ev_ocpi_pipeline.py` includes `process_tesla_superchargers()` function

### Removal Plan (When Tesla OCPI Feed Available)

Once Tesla provides an official OCPI feed, remove the temporary integration:

1. **Delete modules**: Remove `fetch_tesla.py` and `normalise_tesla.py`
2. **Update pipeline**: Remove Tesla-specific imports and `process_tesla_superchargers()` from `ev_ocpi_pipeline.py`
3. **Clear outputs**: Delete `data/output/GB-TSL-PUB/` and `data/output/GB-TSL-PRI/` directories
4. **Clear cache**: Delete `data/cache/GB-TSL-*_locations.json` files
5. **Add to overrides**: Configure Tesla's official OCPI endpoint in `config/cpo_overrides.yml`
6. **Update docs**: Remove this temporary section from README

### Data Quality Notes

- **Schema alignment**: Tesla connectors include all fields expected by `quality.py` duplicate checks
- **Coordinate validation**: Lat/lon values validated and coerced to float; nulls allowed
- **Hierarchical IDs**: Proper `location_id` → `evse_id` → `connector_id` relationship maintained
- **Timestamp consistency**: All records use computed `last_updated` from `statusDays`

## Usage

### Command Line Interface

```bash
python ev_ocpi_pipeline.py [options]
```

### Core Options

| Option | Description |
|--------|-------------|
| `--network <name>` | Filter by operator name or CPO ID |
| `--region <name>` | Filter by geographic region (from regions.geojson) |
| `--dry-run` | Discovery only - list operators without fetching data |
| `--verbosity -v` | Increase logging detail (-v for INFO, -vv for DEBUG) |

### Cache Management Options

| Option | Description |
|--------|-------------|
| `--use-cache` | Use cached JSON if available instead of fetching |
| `--upd-cache DAYS` | Update cache if older than specified days (e.g., --upd-cache 14) |

### Processing & Output Options

| Option | Description |
|--------|-------------|
| `--per-cpo-only` | Generate per-CPO outputs only (no aggregated files) |
| `--continue-on-error` | Continue processing other CPOs if one fails |

### Testing & Development Options

| Option | Description |
|--------|-------------|
| `--limit <number>` | Override default testing limit (1000 locations) |
| `--no-limit` | Disable all limits - request full datasets |

### Delta Mode Options

| Option | Description |
|--------|-------------|
| `--since <timestamp>` | Custom start time (ISO-8601 UTC, e.g., "2025-11-01T00:00:00Z") |
| `--until <timestamp>` | Custom end time (ISO-8601 UTC) |
| `--no-since` | Disable delta mode - request complete datasets |

### InstaVolt Credential Reset Option

| Option | Description |
|--------|-------------|
| `--reset-instavolt-credentials` | Forces deletion of stored Token C before negotiation |

### Example Commands

```bash
# Standard monthly collection (delta mode, last 72 hours)
python ev_ocpi_pipeline.py -vv

# Full dataset collection (no delta filtering)
python ev_ocpi_pipeline.py --no-since --no-limit -vv

# Use cache with 14-day refresh policy
python ev_ocpi_pipeline.py --use-cache --upd-cache 14 -v

# Force cache refresh (0 days = always refresh)
python ev_ocpi_pipeline.py --use-cache --upd-cache 0 -v

# Per-CPO processing only (no aggregated files)
python ev_ocpi_pipeline.py --per-cpo-only --continue-on-error -v

# Discover available operators only
python ev_ocpi_pipeline.py --dry-run

# Test specific operator with limits and cache
python ev_ocpi_pipeline.py --network "GB-CPS" --limit 100 --use-cache --upd-cache 7

# Custom date range for specific updates
python ev_ocpi_pipeline.py --since "2025-10-01T00:00:00Z" --until "2025-10-31T23:59:59Z"

# Geographic filtering with error resilience
python ev_ocpi_pipeline.py --region "London" --no-limit --continue-on-error

# Development testing with cache
python ev_ocpi_pipeline.py --network "test-operator" --limit 50 --use-cache -vv

# Production run with cache and error handling
python ev_ocpi_pipeline.py --use-cache --upd-cache 7 --continue-on-error -v

# Reset InstaVolt credentials and perform fresh exchange
python ev_ocpi_pipeline.py --reset-instavolt-credentials -v

# Process Tesla Superchargers only (testing with limits)
python ev_ocpi_pipeline.py --network tesla --limit 50 -v

# Process Tesla with cache (7-day refresh)
python ev_ocpi_pipeline.py --network tesla --use-cache --upd-cache 7 -v

# Process Tesla alongside other CPOs (production mode)
python ev_ocpi_pipeline.py --use-cache --upd-cache 7 --continue-on-error -v
```

## Key Functions

### Data Discovery

- [`fetch_evroam_register()`](ev_ocpi_pipeline.py): Retrieves UK operator registry
- [`filter_evroam_uk_operators()`](ev_ocpi_pipeline.py): Normalizes operator data
- [`build_cpo_source_table()`](ev_ocpi_pipeline.py): Combines registry with manual overrides

### OCPI Integration

- [`fetch_ocpi_locations()`](ev_ocpi_pipeline.py): Fetches location data with header resolution and date filtering
- [`normalise_locations()`](ev_ocpi_pipeline.py): Converts OCPI format to tabular structure

### Security & Configuration

- [`load_secrets()`](ev_ocpi_pipeline.py): Loads credentials from secrets.yml
- [`resolve_placeholders()`](ev_ocpi_pipeline.py): Resolves {{SECRET:}} and {{ENV:}} placeholders

### Geographic Processing

- [`load_regions()`](ev_ocpi_pipeline.py): Loads GeoJSON boundary definitions
- [`apply_region_filter()`](ev_ocpi_pipeline.py): Filters locations by geographic boundaries

### Per-CPO Processing

- [`process_single_cpo()`](ev_ocpi_pipeline.py): Process individual CPO with error isolation
- [`export_cpo_outputs()`](ev_ocpi_pipeline.py): Generate per-CPO files with enriched GeoJSON

### Cache Management Function

- [`is_cache_fresh()`](ev_ocpi_pipeline.py): Age-based cache validation
- [`save_json()`](ev_ocpi_pipeline.py): Stores raw API responses with timestamp

### Data Management

- [`setup_logging()`](ev_ocpi_pipeline.py): Configures logging system

## Output Structure

### Directory Layout

```text
data/
├── cache/          # Raw API responses (simple per-CPO caching)
│   ├── {cpo_id}_locations.json        # Current cache files
│   └── {YYYYMMDDTHHMMSSZ}/            # Legacy timestamped caches
│       └── {cpo_id}_locations.json
└── output/         # Processed datasets
    ├── {CPO_ID}/   # Per-CPO outputs (new architecture)
    │   ├── {CPO_ID}_sites_{TIMESTAMP}.csv
    │   ├── {CPO_ID}_evses_{TIMESTAMP}.csv
    │   ├── {CPO_ID}_connectors_{TIMESTAMP}.csv
    │   ├── {CPO_ID}_sites_{TIMESTAMP}.geojson
    │   └── {CPO_ID}_sites_{TIMESTAMP}_enriched.geojson
    ├── ocpi_{YYYYMMDDTHHMMSSZ}_sites.csv      # Deprecated aggregated outputs (removed in refactor; generate via Collate_qgis_data.py if needed)
    ├── ocpi_{YYYYMMDDTHHMMSSZ}_evses.csv      # Deprecated
    ├── ocpi_{YYYYMMDDTHHMMSSZ}_connectors.csv # Deprecated
    ├── ocpi_{YYYYMMDDTHHMMSSZ}_sites.geojson  # Deprecated
    ├── ocpi_{YYYYMMDDTHHMMSSZ}_sites_enriched.geojson # Deprecated
    └── processing_summary_{YYYYMMDDTHHMMSSZ}.json

logs/
└── run_{YYYYMMDDTHHMMSSZ}.log

config/
├── cpo_overrides.yml    # Operator configurations
├── secrets.yml          # API credentials (not in git)
├── ocpi_credentials.yml # InstaVolt Token C persistence
└── regions.geojson       # Geographic boundaries
```

### CSV Schema

#### Sites Table

- `cpo_id`, `cpo_name` - Operator identification
- `id`, `name`, `address`, `city`, `postal_code`, `country` - Location details
- `coordinates_lat`, `coordinates_lon` - Geographic coordinates
- `last_updated` - OCPI timestamp for delta processing
- `opening_times`, `parking_type`, `charging_when_closed` - Operational details
- `owner` - Site operator/owner information

#### EVSEs Table

- `cpo_id`, `location_id`, `evse_uid` - Hierarchical identifiers
- `status`, `capabilities` - Operational state and features
- `floor_level`, `physical_reference` - Physical location details
- `last_updated` - OCPI timestamp

#### Connectors Table

- `cpo_id`, `location_id`, `evse_uid`, `connector_id` - Hierarchical identifiers
- `standard`, `format`, `power_type` - Connector specifications
- `max_voltage`, `max_amperage`, `max_electric_power` - Power ratings
- `tariff_ids` - Associated pricing information
- `last_updated` - OCPI timestamp

### Enhanced GeoJSON Features

The pipeline generates two types of GeoJSON files:

#### Basic GeoJSON (`*_sites.geojson`)

- Standard site information with coordinates
- Compatible with all GIS applications
- Direct conversion from sites CSV data

#### Enriched GeoJSON (`*_sites_enriched.geojson`)

- **Power Analysis**: Dominant power level classification (DC_350+, DC_150-349, DC_50-149, AC_22kW, AC_<=7kW)
- **Status Aggregation**: Site-level status derived from EVSE states (On Site, InOperative, Planned, Removed)
- **Connector Statistics**: Total counts, max/avg power ratings
- **Styling Properties**: Color-coded by power level for map visualization
- **Human-readable Summaries**: Connector descriptions (e.g., "2×CCS (up to 50 kW), 4×Type 2 (up to 22 kW)")
- **Capability Flags**: Credit card payment, RFID, remote start/stop support
- **CPO Identification**: Every feature includes `cpo_id` and `cpo_name` properties

#### Power Level Color Scheme

- **DC 350+ kW**: `#FF4500` (Orange-red - Ultra-rapid)
- **DC 150-349 kW**: `#FF7F00` (Orange - Rapid)
- **DC 50-149 kW**: `#8A2BE2` (Purple - Rapid)  
- **AC 22 kW**: `#1F77B4` (Blue - Fast)
- **AC ≤7 kW**: `#2CA02C` (Green - Destination)
- **Unknown**: `#7F7F7F` (Grey)

### Processing Summary

Each run generates a `processing_summary_{TIMESTAMP}.json` file containing:

- Total CPO processing statistics
- Individual CPO results (success/failure, data counts)
- Error details for failed processors
- Overall data totals (sites, EVSEs, connectors)

## Configuration Examples

### Setting Up New Operators

#### **Add to secrets.yml** (if authentication required)

  ```yaml
  NEW_OPERATOR_KEY: "your-api-key-here"
  ```

#### **Add to cpo_overrides.yml**

  ```yaml
  overrides:
    GB-NEW:
      operator_name: "New Operator Ltd"
      website: "https://newoperator.com"
      ocpi_base: "https://api.newoperator.com/ocpi/2.2"
      headers:
        X-API-Key: "{{SECRET:NEW_OPERATOR_KEY}}"
      notes: "Added November 2025"
  ```

### Environment Variable Usage

Alternative to secrets.yml for containerized deployments:

```bash
export GRIDSERVE_SUBSCRIPTION_KEY="your_key_here"
export ECO_MOVEMENT_TOKEN="your_token_here"
```

Reference in overrides:

```yaml
headers:  Authorization: "Bearer {{ENV:ECO_MOVEMENT_TOKEN}}"
```

## Cache Management Variables

The pipeline implements an intelligent caching system for improved efficiency and development workflows.

### Cache Architecture

- **Simple Per-CPO**: Each CPO has a single cache file (`{CPO_ID}_locations.json`)
- **File-based Storage**: Caches stored in `data/cache/` directory
- **Age-based Refresh**: Configurable cache expiration policies
- **Automatic Updates**: Cache refreshed when data exceeds specified age

### Cache Behavior

| Command | Behavior | Cache Used? |
|---------|----------|-------------|
| *No cache flags* | Always fetch fresh data | **NO** |
| `--use-cache` only | Use cache if exists, otherwise fetch | **YES** (always) |
| `--use-cache --upd-cache X` | Use cache if ≤ X days old, otherwise refresh | **YES** (if fresh) |
| `--upd-cache X` only | Always fetch fresh data (no effect) | **NO** |

### Cache Usage Examples

```bash
# Always use cache if available (traditional behavior)
python ev_ocpi_pipeline.py --use-cache

# Use cache if less than 7 days old, otherwise refresh
python ev_ocpi_pipeline.py --use-cache --upd-cache 7

# Use cache if less than 2 weeks old, otherwise refresh  
python ev_ocpi_pipeline.py --use-cache --upd-cache 14

# Force refresh (0 days = always refresh)
python ev_ocpi_pipeline.py --use-cache --upd-cache 0
```

### Cache Age Reporting

The system provides detailed cache age information in logs:

- **Fresh cache**: `[GB-CPS] Using cached data from ... (age: 2.1 days, limit: 7 days)`
- **Stale cache**: `[GB-CPS] Fetching from API (age: 8.3 days > limit: 7 days, refreshing)`

## Operational Modes

### Production Mode (Default)

- **Delta Mode**: Enabled (last 72 hours)
- **Limit**: 1000 locations per operator (testing safety)
- **Logging**: WARNING level
- **Output**: Both per-CPO and aggregated files
- **Usage**: `python ev_ocpi_pipeline.py`

### Cached Production Mode (Recommended)

- **Delta Mode**: Enabled (last 72 hours)  
- **Cache**: 7-day refresh policy
- **Error Handling**: Continue on individual CPO failures
- **Usage**: `python ev_ocpi_pipeline.py --use-cache --upd-cache 7 --continue-on-error -v`

### Full Collection Mode

- **Delta Mode**: Disabled
- **Limit**: None
- **Logging**: INFO level
- **Usage**: `python ev_ocpi_pipeline.py --no-since --no-limit -v`

### Per-CPO Only Mode

- **Output**: Individual CPO files only (no aggregation)
- **Error Isolation**: Full resilience to individual failures
- **Usage**: `python ev_ocpi_pipeline.py --per-cpo-only --continue-on-error -v`

### Development Mode

- **Delta Mode**: Custom range
- **Limit**: Low (50-100)
- **Cache**: Enabled for faster iteration
- **Logging**: DEBUG level
- **Usage**: `python ev_ocpi_pipeline.py --limit 50 --use-cache --upd-cache 1 -vv`

### Discovery Mode

- **Actions**: List operators and endpoints only
- **Output**: `discovery_{timestamp}.csv`
- **Usage**: `python ev_ocpi_pipeline.py --dry-run -v`

## Logging and Monitoring

### Log Levels

- **WARNING** (default): Errors and important warnings
- **INFO** (-v): Progress updates, counts, and API status
- **DEBUG** (-vv): Detailed API interactions, headers (sanitized), and debugging

### Log Output Examples

```text
2025-11-07T10:30:00Z | INFO | pipeline | Run started: 20251107T103000Z
2025-11-07T10:30:01Z | INFO | pipeline | EV Roam returned 45 records
2025-11-07T10:30:01Z | INFO | pipeline | Delta mode: date_from=2025-11-04T10:30:00Z date_to=2025-11-07T10:30:00Z
2025-11-07T10:30:02Z | INFO | pipeline | [GB-GRD] Fetching locations from https://api.gridserve.com/ocpi/v1
2025-11-07T10:30:05Z | INFO | pipeline | Run complete. Sites: 1,234 | EVSEs: 2,456 | Connectors: 4,567
```

### Monitoring Key Metrics

- **Operator Coverage**: Check discovery output for missing OCPI URLs
- **Success Rate**: Monitor warnings for failed API calls
- **Data Completeness**: Track site/EVSE/connector counts over time
- **Delta Efficiency**: Compare delta vs full collection times

## Technical Notes

### OCPI Compatibility

- **Versions**: OCPI 2.2 and 2.2.1 with automatic fallback
- **Response Formats**: Handles `{"data": [...]}`, direct arrays, `{"locations": [...]}`  
- **URL Variations**: Supports both full paths and base URLs with suffix appending
- **Error Handling**: Implements retry logic with exponential backoff

### Delta Mode Implementation

- **Default Window**: 72 hours (configurable via `DEFAULT_SINCE_HOURS`)
- **Parameters**: Uses `date_from` and `date_to` query parameters
- **Fallback**: Graceful degradation if provider doesn't support date filtering
- **Timezone**: All operations in UTC with ISO-8601 formatting

### Security Features

- **Credential Isolation**: Secrets stored separately from configuration
- **Placeholder Resolution**: Runtime credential injection
- **Environment Support**: Container-friendly environment variable support
- **Git Safety**: Secrets automatically excluded from version control

### Per-CPO Architecture

- **Error Isolation**: Individual CPO failures don't affect other operators
- **Independent Processing**: Each CPO processed with separate error handling
- **Flexible Output**: Choose between per-CPO only or combined output modes
- **Progress Tracking**: Individual CPO success/failure reporting

### Performance Optimizations

- **Connection Reuse**: `requests.Session` for persistent connections
- **Configurable Timeouts**: Adjustable per-request timeouts
- **Efficient Filtering**: Geographic filtering at pandas level
- **Smart Caching**: Age-based cache management reduces unnecessary API calls
- **Memory Management**: Per-CPO processing prevents large dataset memory issues

## Troubleshooting

### Common Issues

1. **Authentication Failures**

   ```text
   Solution: Verify secrets.yml contains correct keys and cpo_overrides.yml references them properly
   Debug: Run with -vv to see sanitized header information
   ```

2. **Missing OCPI URLs**

   ```text
   Warning: "N operator(s) without OCPI base in overrides"
   Solution: Add entries to config/cpo_overrides.yml with ocpi_base URLs
   ```

3. **Empty Delta Results**

   ```text
   Cause: No changes in the specified time window
   Solution: Use --no-since for full collection or adjust --since date
   ```

4. **Geographic Filter Issues**

   ```text
   Cause: Region name not found in regions.geojson
   Solution: Check region names with --dry-run, add missing regions to GeoJSON
   ```

5. **Secret Resolution Errors**

   ```text
   Error: "Missing SECRET 'KEY_NAME' in secrets.yml"
   Solution: Add missing key to secrets.yml or use {{ENV:VAR}} for environment variables
   ```

6. **Cache Issues**

   ```text
   Issue: Using --upd-cache without --use-cache has no effect
   Solution: Always use both flags together: --use-cache --upd-cache 14
   
   Issue: Cache age calculation errors
   Solution: Check file permissions on data/cache/ directory
   ```

7. **Per-CPO Processing Failures**

   ```text
   Issue: Individual CPOs failing and stopping entire run
   Solution: Use --continue-on-error to process all CPOs despite individual failures
   
   Issue: Missing per-CPO output directories
   Solution: Check processing_summary_{timestamp}.json for specific CPO error details
   ```

8. **GeoJSON Export Issues**

   ```text
   Issue: Missing coordinates in GeoJSON output
   Solution: Check for invalid lat/lon values in source data
   
   Issue: Enriched GeoJSON missing power level styling
   Solution: Verify connector data contains power specifications
   ```

9. **Tesla Supercharger Integration Issues**

   ```text
   Warning: "Skipping invalid coordinates: truth value of an empty array is ambiguous"
   Cause: Non-scalar coordinate values or array types in Tesla data
   Solution: This is handled automatically; invalid coordinates set to None. No action needed.
   
   Issue: Missing connector_id or evse_uid fields in quality checks
   Cause: Schema mismatch between Tesla normalization and quality.py expectations
   Solution: Ensure normalise_tesla.py includes connector_id, evse_uid, and location_uid in all records
   
   Issue: Tesla sites not appearing in outputs
   Cause: Region filter may exclude sites, or all sites filtered by CPO filter
   Solution: Run with --network tesla to process Tesla regardless of CPO filter
   
   Issue: Power levels incorrect in enriched GeoJSON
   Cause: V4 stall detection or power calculation issues
   Solution: Check stalls.v4 count and powerKilowatt values in source data
   ```

### Debug Commands

```bash
# Full diagnostic run
python ev_ocpi_pipeline.py --dry-run -vv

# Test single operator with verbose output and cache
python ev_ocpi_pipeline.py --network "GB-CPS" --limit 10 --use-cache --upd-cache 1 -vv

# Check cache behavior (should use cache if fresh)
python ev_ocpi_pipeline.py --network "GB-CPS" --use-cache --upd-cache 7 -v

# Force refresh for testing
python ev_ocpi_pipeline.py --network "GB-CPS" --use-cache --upd-cache 0 --limit 5 -v

# Test per-CPO processing with error isolation
python ev_ocpi_pipeline.py --per-cpo-only --continue-on-error --limit 10 -v

# Check secret resolution
python ev_ocpi_pipeline.py --dry-run -v  # Secrets loaded but not used

# Verify geographic filtering
python ev_ocpi_pipeline.py --region "NonExistent" --dry-run -v

# Test cache age logic without processing
ls data/cache/*.json | ForEach-Object { Write-Host "$((Get-Item $_).Name): $((Get-Item $_).LastWriteTime)" }

# Test Tesla integration with verbose logging
python ev_ocpi_pipeline.py --network tesla --limit 10 -vv

# Check Tesla cache status
Get-Item data/cache/GB-TSL-*_locations.json | Select-Object Name, LastWriteTime

# Verify Tesla outputs were created
Get-ChildItem data/output/GB-TSL-PUB/, data/output/GB-TSL-PRI/ -Filter *.csv
```

### Version Information

- **Pipeline Version**: v2.0 (Per-CPO Processing Architecture)
- **OCPI Support**: 2.2, 2.2.1 with automatic fallback
- **Python Requirements**: 3.10+
- **Key Features**: Cache management, per-CPO processing, enriched GeoJSON, error resilience

## Static Data Sources

Some CPOs do not yet provide automated OCPI endpoints and instead supply data via downloadable static files. These require manual processes to obtain and update.

### Motor Fuels Group (GB-MFG)

- **Data Format**: JSON file (OCPI-like structure)
- **Acquisition**: Request from Customer Care (<CustomerCare@motorfuelgroup.com>)
- **Storage**: Place file in `data/downloaded/`, preprocess with `preprocess_mfg_locations.py`, then move to `data/static/GB-MFG_locations.json`
- **Configuration**: Uses `file://` URL scheme in `cpo_overrides.yml`
- **Update Frequency**: Manual - request new file as needed

### Zest (GB-ZST)

- **Data Format**: JSON file (OCPI-like structure)
- **Acquisition**: Request from Zest Support
- **Storage**: Place file in `data/downloaded/`, copy/rename to `data/static/GB-ZST_Locations.json`
- **Configuration**: Uses `file://` URL scheme in `cpo_overrides.yml`
- **Update Frequency**: Manual - request new file as needed

**Note**: Static data sources bypass API fetching and caching logic. The pipeline reads directly from the file:// path specified in `cpo_overrides.yml`.

## Known Issues

### ev-smart (GB-EVS) - AMPECO API Unavailable

- **Issue**: API endpoint returns 404 errors
- **API**: `https://cp.ev-smart.co.uk/public-api/charge-points/v1.0`
- **Status**: Missing endpoint or authentication credentials not provided
- **Impact**: No data collection possible from ev-smart
- **Workaround**: None available - requires CPO to provide working endpoint/credentials
- **Recommendation**: Contact ev-smart support to obtain valid API access

### be.EV (believ) - Rate Limiting

- **Issue**: Aggressive rate limiting on OCPI endpoint (429 Too Many Requests)
- **Endpoint**: `https://ocpi.be-ev.co.uk/open/2.2.1/8INsTB0dPWp6FRW/locations/`
- **Behavior**: Returns 429 immediately with no `Retry-After` header
- **Impact**: No realistic prospect of collecting complete dataset
- **Attempted Solutions**:
  - Conservative throttling (5+ seconds per request)
  - Exponential backoff with jitter
  - Pagination with small page sizes
- **Result**: Still triggers rate limiting after minimal requests
- **Status**: Unresolved - CPO's rate limits are incompatible with bulk data collection
- **Workaround**: None viable with current API configuration
- **Recommendation**: Contact be.EV to request increased rate limits or bulk data export

### GRIDSERVE (GB-GRD) - Authentication

- **Issue**: Subscription key placeholder not replaced (shows `paste-your-key-here`)
- **Cause**: Missing or invalid `GRIDSERVE_SUBSCRIPTION_KEY` in `secrets.yml`
- **Solution**: Obtain subscription key from GRIDSERVE and add to `config/secrets.yml`

## Future Enhancements

### InstaVolt Token C Expiration Handling

**Current Implementation**: Token C is acquired once via OCPI credential exchange and persisted indefinitely in `config/ocpi_credentials.yml`. The pipeline assumes Token C remains valid across runs.

**Potential Issues**:
1. **Token Expiration**: If InstaVolt expires Token C after a period (e.g., 90 days, 1 year), requests will begin failing with 401 Unauthorized
2. **OCPI Version Deprecation**: If InstaVolt deprecates OCPI 2.1.1 and the stored credentials reference an unsupported version, endpoints may become unavailable

**Planned Enhancements**:
- **Automatic Re-registration**: Detect 401 errors on Token C usage and automatically trigger credential re-exchange using Token A
- **Token Age Monitoring**: Log warnings when Token C exceeds a configurable age threshold (e.g., 60 days)
- **Version Migration**: Implement automatic version upgrade negotiation when stored version is deprecated
- **Token A Validation**: Before re-registration, verify Token A is still valid (may require separate out-of-band token refresh from InstaVolt)

**Current Workaround**: If Token C expires:
1. Contact InstaVolt support to obtain a new Token A
2. Update `INSTAVOLT_TOKEN` in `config/secrets.yml`
3. Manually delete `config/ocpi_credentials.yml`
4. Re-run pipeline to trigger fresh credential exchange

**Implementation Note**: The `--reset-instavolt-credentials` flag exists but currently raises an error explaining that Token A has been revoked (per OCPI spec). Future implementation should allow re-registration with a fresh Token A.

### Additional Planned Enhancements

- **Pagination Performance**: Parallel page fetching for CPOs with large datasets
- **Differential Updates**: Track individual site/EVSE changes for more granular delta processing
- **Data Validation**: Enhanced schema validation with OCPI specification compliance checks
- **Retry Intelligence**: ML-based prediction of optimal retry timings for rate-limited endpoints
- **Health Monitoring**: Automated alerting for stale data or failed CPO runs
