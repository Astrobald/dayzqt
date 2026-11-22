# A2S Query Service Integration

## Overview

This directory contains `a2s_query_service.py`, a self-contained implementation of A2S (Source Engine Query) protocol functionality for the DayZQt project.

## License Attribution

This service contains reimplemented logic inspired by the following MIT-licensed projects:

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

1. **Including Copyright Notice**: The original copyright notices are preserved in the source code comments
2. **Including License Notice**: This attribution document serves as the license notice
3. **Preserving Original Licenses**: The original MIT license files are preserved in the gui/vendor/licenses directory

## Implementation Details

### What's Reimplemented
- A2S protocol constants and message structures (based on public Source Engine Query protocol specifications)
- DayZ-specific mod parsing logic (inspired by dayzquery structure)
- Server info and player data structures
- Network communication protocols

### What's Different
- **Complete Rewrite**: All code has been rewritten from scratch for the DayZQt project
- **Self-Contained**: No external dependencies on the original libraries
- **Project Integration**: Integrated with DayZQt's logging, caching, and service architecture
- **Enhanced Error Handling**: Better error handling and retry logic specific to DayZ server queries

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

*Note: This structure is inspired by dayzquery's implementation but rewritten for this project.*

## Usage

```python
from core.services.servers.a2s_query_service import A2SQueryService

# Get service instance from the application context
service = ctx.get("a2s_query_service")

# Query server info
server_info = service.get_server_info(ip, port)

# Query server rules
rules = service.get_server_rules(ip, port)

# Query player info
players = service.get_server_players(ip, port)
```

## Benefits of Integration

- **No External Dependencies**: Eliminates need for python-a2s and dayzquery packages
- **Project-Specific Optimization**: Tailored for DayZ server requirements
- **Enhanced Error Handling**: Better integration with project's error handling patterns
- **Performance**: Optimized for the specific use cases in DayZ Launcher
- **Maintenance**: Full control over the implementation for bug fixes and enhancements

## Compliance Statement

This integration complies with the MIT license terms:

- ✅ **Copyright notice included**: Original copyright notices preserved
- ✅ **License notice included**: This document serves as license attribution
- ✅ **Permission granted**: MIT license permits modification, distribution, and use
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
