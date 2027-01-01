# A2S Query Service Integration

## Overview

This directory contains the self-contained A2S (Source Engine Query) protocol
implementation for the DayZQt project, split into focused modules under
`core/services/servers/`.

## License Attribution

This service contains reimplemented logic inspired by the following
MIT-licensed projects:

### python-a2s
- **Repository**: https://github.com/Yepoleb/python-a2s
- **Author**: Gabriel Huber
- **Copyright**: (c) 2020 Gabriel Huber
- **License**: MIT License
- **Original License Location**: `gui/vendor/licenses/python-a2s_LICENSE`

### dayzquery
- **Repository**: https://github.com/Yepoleb/dayzquery
- **Author**: Gabriel Huber
- **Copyright**: (c) 2022 Gabriel Huber
- **License**: MIT License
- **Original License Location**: `gui/vendor/licenses/dayzquery_LICENSE`

## MIT License Compliance

This implementation respects the MIT license requirements by:

1. **Including Copyright Notice**: The original copyright notices are preserved
   in the source code comments
2. **Including License Notice**: This attribution document serves as the
   license notice
3. **Preserving Original Licenses**: The original MIT license files are
   preserved in the `gui/vendor/licenses` directory

## Architecture

| Module | Responsibility |
|---|---|
| `async_a2s_query_service.py` | `AsyncA2SQueryService` — public facade exposing async and sync query APIs |
| `a2s_query_orchestrator.py` | `A2SQueryOrchestrator` — query orchestration, retries, adaptive timeouts, A2S/API/cache fallbacks |
| `a2s_query_rate_limiter.py` | `QueryRateLimiter` — per-server rate limiting and the A2S-rules blacklist |
| `a2s_query_stats_collector.py` | `QueryStatsCollector` — query counters, latency history, adaptive timeouts |
| `a2s_query_fallback_strategy.py` | `QueryFallbackStrategy` — BattleMetrics/DZSA mod fallback and callback-preserving retry wrapper |
| `a2s_protocol_handler.py` | `A2SProtocolHandler` — low-level UDP challenge/info/rules requests |
| `a2s_parser_service.py` | `A2SParserService` — response parsing and DayZ rules decoding |
| `a2s_cache_service.py` | `A2SCacheService` — TTL cache for mods, server info, and offline status |
| `core/types/a2s_data_classes.py` | `DayzMod`, `ServerInfo`, `DayzRules` (data classes live in `core/types/`, not here) |
| `a2s_query_lock.py` / `a2s_query_lock_manager.py` | Per-server query locking and dialog cache |

`AsyncA2SQueryService` is a thin wrapper: it owns the UDP client, parser,
cache, rate limiter and protocol handler, and delegates all query logic to the
orchestrator. It is registered in the application context under the key
`a2s_query_service` (see `gui/composition_root.py`).

## Implementation Details

### What's Reimplemented

- A2S protocol constants and message structures (based on public Source
  Engine Query protocol specifications)
- DayZ-specific mod parsing logic (inspired by dayzquery structure)
- Server info and player data structures
- Network communication protocols

### What's Different

- **Complete Rewrite**: All code has been rewritten from scratch for the
  DayZQt project
- **Self-Contained**: No external dependencies on the original libraries
- **Project Integration**: Integrated with DayZQt's logging, caching, and
  service architecture
- **Enhanced Error Handling**: Better error handling and retry logic specific
  to DayZ server queries

### Data Structures

#### DayzMod Class
```python
@dataclass
class DayzMod:
    hash: int
    workshop_id_len: int
    workshop_id: int
    name: str
```

*Note: This structure is inspired by dayzquery's implementation but rewritten
for this project. Defined in `core/types/a2s_data_classes.py`.*

*Note: `ModStatus` in `a2s_data_classes.py` is the server-side
modded/vanilla flag; the mod install-status enum lives separately in
`core/types/mod_status.py`.*

## Usage

```python
from core.services.servers.async_a2s_query_service import AsyncA2SQueryService

# Get service instance from the application context
service = ctx.get("a2s_query_service")

# Async API (preferred)
info = await service.get_server_info_async(ip, query_port)
mods, source = await service.get_server_mods_async(ip, query_port, game_port)
mods, info, source = await service.get_full_server_data_async(
    ip, game_port, query_port
)
rules = await service.get_rules(ip, query_port)

# Sync wrappers (blocking — non-GUI threads only)
info = service.get_server_info(ip, query_port)
mods, source = service.get_server_mods(ip, port, query_port)
```

`source` is `"A2S"` for direct protocol results, `"API"` for BattleMetrics /
mod-list API fallbacks, or `"CACHE"` for cached results.

## Benefits of Integration

- **No External Dependencies**: Eliminates need for python-a2s and dayzquery
  packages
- **Project-Specific Optimization**: Tailored for DayZ server requirements
- **Enhanced Error Handling**: Better integration with project's error
  handling patterns
- **Performance**: Optimized for the specific use cases in DayZ Launcher
- **Maintenance**: Full control over the implementation for bug fixes and
  enhancements

## Compliance Statement

This integration complies with the MIT license terms:

- ✅ **Copyright notice included**: Original copyright notices preserved
- ✅ **License notice included**: This document serves as license attribution
- ✅ **Permission granted**: MIT license permits modification, distribution,
  and use
- ✅ **No warranty disclaimer**: Original "AS IS" warranty terms apply
- ✅ **Liability limitation**: Original liability limitation terms apply

## Maintenance

When updating this implementation:

1. **Check Original Projects**: Monitor python-a2s and dayzquery for updates
2. **Protocol Compatibility**: Ensure compatibility with A2S protocol changes
3. **License Compliance**: Maintain attribution notices
4. **Testing**: Verify functionality with DayZ servers
5. **Documentation**: Update this document as needed

## Original Licenses

The original MIT licenses are preserved in their entirety at:
- `gui/vendor/licenses/python-a2s_LICENSE`
- `gui/vendor/licenses/dayzquery_LICENSE`

These licenses apply to the original code that inspired this implementation.
