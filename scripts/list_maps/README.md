# list_maps_from_all_apis

Script for analyzing DayZ maps available from multiple API sources,
providing a unified view of the DayZ server ecosystem.

## Data sources

The script can query 3 different APIs:

- **DayZSALauncher API** (`dzsa`) - Main source, always available
- **Steam API** (`steam`) - Requires a Steam API key
- **BattleMetrics API** (`battlemetrics`) - Requires a BattleMetrics API
  key (paid API: without a valid key, the source is skipped)

## Architecture

### 1. Mock classes

- `MockSignals(QObject)`: minimal `QObject` stub providing the signals
  expected by the Qt-based clients
- `MockPreferencesController`: simulates preferences (API keys, cache
  configuration)
- `MockBattleMetricsAPIClient`: HTTP client for BattleMetrics with Bearer
  authentication
- `MockBattleMetricsResponseParser`: extracts information from
  BattleMetrics servers
- `MockCacheService`: no-op cache stub used by the Steam server source

### 2. Fetch functions

Each API has its own dedicated function:

- `fetch_maps_from_dzsa()`: fetches maps from DayZSALauncher
- `fetch_maps_from_steam()`: fetches maps from Steam API
- `fetch_maps_from_battlemetrics()`: fetches maps from BattleMetrics

These functions return a tuple: `(set of maps, total number of servers)`

### 3. Data analysis

`analyze_maps()` performs several analyses:

- Combines all unique maps
- Counts maps per API
- Identifies maps unique to each API
- Finds maps common to all APIs
- Categorizes maps (official, popular, community)

### 4. Name normalization

Normalization is delegated to `MapFilterService.normalize_map_name`
(`core/services/map_filter_service.py`), a single source of truth
shared with the runtime: the generated values are therefore consistent
with what the server filter will produce. Examples:

- "chernarus" → "ChernarusPlus"
- "enoch"/"livonia" → "Enoch"
- Handles case variations and typos

### 5. Constant generation

`generate_map_filter_constants()` creates Python constants for:

- Map filtering options in the interface
- Normalization mappings
- List of official maps (from `MapFilterService.official_maps`)
- Maps to exclude (development/test)

## Execution flow

1. **Initialization**: cache, preferences, logging
2. **Fetch**: calls the fetch functions for each selected API
3. **Analysis**: processes the collected data
4. **Generation**: creates the filtering constants
5. **Save**: exports the results as JSON/Markdown and the Python constants

## Command-line options

```bash
python scripts/list_maps/list_maps_from_all_apis.py \
    --apis dzsa steam battlemetrics \
    --output-dir ./reports \
    --format both
```

- `--apis`: selects which APIs to query
- `--output-dir`: report output directory
- `--format`: output format (json/markdown/both)
- `--constants-output`: path of the generated constants file
  (defaults to `core/constants/map_filter_constants.py`, the file read
  by `MapFilterService` at runtime)

Defaults: `--apis dzsa`, `--output-dir .`, `--format both`. If no map data is
collected, the script exits with an error and leaves the constants file
unchanged.

## Generated files

- `map_analysis_report.md`: human-readable analysis report
- `map_analysis.json`: raw data for further processing
- `map_filter_constants.py`: Python constants for the launcher interface

This script is useful for keeping the list of available maps in the
launcher up to date and for analyzing DayZ ecosystem trends.
