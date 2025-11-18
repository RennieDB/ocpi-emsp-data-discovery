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
| `pagination.py` | Offset pagination, 429 handling, backoff, partial exception types |
| `normalise.py` | OCPI → Sites/EVSEs/Connectors DataFrame normalization |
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
```text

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
```

## Future Enhancements

### Planned Features

- **Tariff Data Collection**: `--include-tariffs` flag implementation
- **Real-time Status**: Live availability monitoring with dynamic status updates
- **Historical Tracking**: Change detection and trend analysis across runs
- **Advanced Filtering**: Time-of-day, operator type, power level filters
- **Pagination Support**: Handle large datasets with OCPI pagination

### Cache Enhancements

- **Cache Cleanup**: Automatic removal of old cache files
- **Cache Statistics**: Reporting on cache hit rates and age distribution
- **Selective Cache Refresh**: Refresh specific CPOs based on data age or errors
- **Cache Validation**: Integrity checks and corruption detection

### Export Enhancements

- **Parquet Format**: Columnar storage for large datasets
- **Database Integration**: Direct writing to PostgreSQL/SQLite
- **API Output**: REST endpoints for real-time data access
- **Interactive Maps**: HTML map generation with enriched GeoJSON
- **Power BI Templates**: Pre-configured dashboard templates

### Per-CPO Processing Improvements

- **Parallel Processing**: Concurrent CPO processing for better performance
- **Retry Logic**: Configurable retry policies for failed CPOs
- **CPO Health Monitoring**: Track success rates and performance metrics
- **Custom Output Formats**: Per-CPO export format preferences

### Operational Improvements

- **Scheduling**: Cron-friendly automation modes with lock files
- **Notification**: Email/webhook alerts for failures and completion
- **Metrics**: Prometheus/Grafana integration with custom metrics
- **Configuration UI**: Web interface for operator management
- **Docker Support**: Containerized deployment with environment configs

## Support

For technical issues:

1. Run with `--dry-run -vv` for diagnostics
2. Check logs in `logs/run_{timestamp}.log`
3. Review processing summary in `data/output/processing_summary_{timestamp}.json`
4. Verify configuration files exist and contain valid YAML
5. Test individual operators with `--network`, `--limit`, and cache flags
6. For per-CPO issues, check individual CPO directories in `data/output/{CPO_ID}/`
7. Use `--continue-on-error` to identify which specific CPOs are failing

### Useful Diagnostic Commands

```powershell
# Check cache file ages
Get-ChildItem "data/cache/*.json" | Select-Object Name, LastWriteTime, @{n='AgeDays';e={((Get-Date) - $_.LastWriteTime).Days}}

# View processing summary
Get-Content "data/output/processing_summary_*.json" | ConvertFrom-Json | Format-Table

# Check per-CPO output structure
Get-ChildItem "data/output/" -Directory | ForEach-Object { Write-Host "$($_.Name): $(($_ | Get-ChildItem).Count) files" }
```

### Version Information

- **Pipeline Version**: v2.0 (Per-CPO Processing Architecture)
- **OCPI Support**: 2.2, 2.2.1 with automatic fallback
- **Python Requirements**: 3.10+
- **Key Features**: Cache management, per-CPO processing, enriched GeoJSON, error resilience
