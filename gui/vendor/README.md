# Vendor Libraries

This directory contains third-party libraries that have been integrated into the DayZQt project to eliminate external dependencies and provide full control over functionality.

## Integrated Libraries

### python-a2s (Inspired Implementation)
- **Original Repository**: https://github.com/Yepoleb/python-a2s
- **Author**: Gabriel Huber
- **Copyright**: (c) 2020 Gabriel Huber
- **License**: MIT License
- **License File**: `licenses/python-a2s_LICENSE`
- **Implementation**: Reimplemented in `core/services/servers/` (A2S protocol modules; see `[core/services/servers/README.md](../../core/services/servers/README.md)`)

### dayzquery (Inspired Implementation)
- **Original Repository**: https://github.com/Yepoleb/dayzquery
- **Author**: Gabriel Huber
- **Copyright**: (c) 2022 Gabriel Huber
- **License**: MIT License
- **License File**: `licenses/dayzquery_LICENSE`
- **Implementation**: Reimplemented in `core/services/servers/` (A2S protocol modules; see `[core/services/servers/README.md](../../core/services/servers/README.md)`)

### DB-IP Country Lite Database
- **Source**: https://db-ip.com/db/download/ip-to-country-lite
- **Provider**: DB-IP.com
- **Copyright**: (c) 2024 DB-IP
- **License**: Creative Commons Attribution 4.0 International
- **License File**: `licenses/DB-IP_LICENSE`
- **Usage**: IP geolocation database for server location detection
- **Location**: `~/.local/share/dayzqt/geolocation/dbip-country-lite.mmdb` (downloaded automatically)
- **Attribution Required**: Link to https://db-ip.com must be included when using the database
- **Update Frequency**: Monthly (automatic download of latest version)

### IP-API.com (Online Geolocation API)
- **Source**: https://ip-api.com
- **Provider**: IP-API.com
- **Terms of Service**: Non-commercial use only, 45 requests per minute limit
- **Terms File**: `licenses/IP-API_LICENSE`
- **Usage**: Online IP geolocation lookup (optional, user-enabled)
- **Attribution Required**: IP-API.com and MaxMind (GeoLite2) attribution displayed in Settings
- **Data Sources**: Uses multiple sources including GeoLite2 data from MaxMind
- **Rate Limit**: 45 requests per minute (batch API: 100 IPs per request)
- **Usage Compliance**: DayZQt is non-commercial (GPL-3.0-or-later), uses batch API to stay within limits

## License Compliance

### MIT License (python-a2s, dayzquery)
All integrated libraries (except DB-IP database and IP-API.com) are licensed under the MIT License, which permits:

- ✅ **Commercial use**: Using the code in commercial software
- ✅ **Modification**: Altering the source code
- ✅ **Distribution**: Distributing the software
- ✅ **Private use**: Using the software privately
- ✅ **Sublicensing**: Distributing modified versions under different terms

### IP-API.com Terms of Service (Free Tier)
IP-API.com's free API has specific usage restrictions:

- ✅ **Non-commercial use**: Only for non-commercial purposes (DayZQt is GPL-3.0-or-later)
- ✅ **Rate limit compliance**: 45 requests per minute (batch API: 100 IPs per request)
- ✅ **Attribution**: IP-API.com and MaxMind (GeoLite2) attribution displayed in Settings
- ❌ **Commercial use**: Not allowed (pro subscription required)
- ❌ **Rate limit violation**: Temporary blocking or IP ban for violations

### Creative Commons Attribution 4.0 International (DB-IP Database)
The DB-IP Country Lite database is licensed under CC BY 4.0, which requires:

- ✅ **Attribution**: Must credit DB-IP.com and include link to https://db-ip.com
- ✅ **Commercial use**: Using the database in commercial software
- ✅ **Modification**: Altering the database
- ✅ **Distribution**: Distributing the database
- ✅ **Private use**: Using the database privately
- ❌ **Sublicensing**: Not allowed (must use same license)

## Requirements Met

### MIT License Requirements (python-a2s, dayzquery)
The DayZQt project meets all MIT license requirements:

1. **Copyright Notice**: Original copyright notices are preserved in source code and documentation
2. **License Notice**: This document and individual license files serve as proper attribution
3. **Permission Grant**: MIT license terms permit the integration and modifications made
4. **No Warranty**: Original "AS IS" warranty terms are preserved
5. **Limitation of Liability**: Original liability limitations are maintained

### IP-API.com Terms of Service Requirements
The DayZQt project meets all IP-API.com free tier requirements:

1. **Non-commercial use**: DayZQt is free and open-source (GPL-3.0-or-later)
2. **Rate limit compliance**: Uses batch API (100 IPs per request) to stay within 45 requests/minute limit
3. **Attribution**: IP-API.com and MaxMind (GeoLite2) attribution displayed in Settings when online geolocation is enabled
4. **Terms compliance**: Terms of service documented in IP-API_LICENSE file
5. **Privacy**: No personal data sent to IP-API.com (only server IPs for geolocation)

### CC BY 4.0 Requirements (DB-IP Database)
The DayZQt project meets all CC BY 4.0 requirements:

1. **Attribution**: DB-IP.com is credited with link in geolocation settings UI
2. **License Notice**: CC BY 4.0 license file included and linked in UI
3. **ShareAlike**: Adapted database uses same CC BY 4.0 license
4. **No Additional Restrictions**: No technical measures restrict database usage
5. **Disclaimer**: Original warranty disclaimers are preserved

## Integration Benefits

- **No External Dependencies**: Eliminates need for pip installations
- **Version Control**: Library versions locked with project releases
- **Custom Modifications**: Project-specific enhancements and fixes
- **Reduced Installation Size**: No additional package downloads
- **Offline Capability**: All functionality available without internet

## File Structure

```
gui/
├── vendor/                       # Original vendor directory (minimal now)
│   ├── README.md                 # This file
│   ├── __init__.py               # Package initialization
│   └── licenses/                 # Original license files
│       ├── python-a2s_LICENSE    # python-a2s MIT license
│       ├── dayzquery_LICENSE    # dayzquery MIT license
│       ├── DB-IP_LICENSE        # DB-IP Creative Commons Attribution 4.0 license
│       └── IP-API_LICENSE        # IP-API.com Terms of Service
├── common/                       # Common GUI components
│   └── theme_manager.py         # Theme management system
├── theme/                        # Theme engine
│   ├── theme_registry.py        # Theme discovery and resolution
│   ├── colors.py                # ThemePalette color definitions
│   └── ...                      # Palette engine, factory, stylesheet builder
└── resources/themes/            # Bundled color themes (JSON)
    └── *.json                   # e.g. brume.json
```

## Maintenance

When updating vendor integrations:

1. **Check Original Projects**: Monitor for updates and breaking changes
2. **Review License Changes**: Ensure license compatibility
3. **Update Attribution**: Maintain proper copyright notices
4. **Test Functionality**: Verify integrations work correctly
5. **Update Documentation**: Keep this document current

## Questions?

For questions about vendor library integration or licensing:
- Review individual library documentation
- Check original repositories for latest information
- Consult project maintainers for integration-specific questions