# macOS Compatibility Guide

This document explains how to run DayZQt on macOS and what functionality is supported.

## Quick Start

### Prerequisites
- Python 3.12+ installed and in PATH
- Steam installed (recommended for full integration)
- Xcode Command Line Tools (for some system calls)

### Installation
```bash
# Clone the repository
git clone <repository-url>
cd dayzqt

# Install dependencies
pip install -r requirements.txt

# Or install with macOS-specific dependencies
pip install -e .[macos]

# Run the launcher
python -m main

# Test macOS compatibility
python scripts/platform_checks/test_macos_compatibility.py
```

## macOS-Specific Features

### ✅ Fully Supported
- **GUI Interface**: PyQt6 works natively on macOS
- **Process Naming**: sets `__CF_PROCESS_IDENTIFIER=dayzqt`; inside an `.app` bundle the bundle process is renamed via Foundation, outside a bundle the executable name is unchanged
- **Steam Integration**: Enhanced Steam detection in Applications folder
- **Configuration**: SQLite database and JSON config files
- **Network Operations**: Server browsing and mod management
- **Bundle Support**: Detects and uses Steam.app bundles

### 🔧 macOS-Specific Implementation

#### Steam Detection
The launcher automatically detects Steam installation on macOS using:
1. **Applications Folder**: Searches for `Steam.app` in `~/Applications`
2. **Bundle Binary**: Uses the binary inside `Steam.app/Contents/MacOS/steam`
3. **PATH Fallback**: Uses `steam` command if in PATH

#### Process Management
- Uses `__CF_PROCESS_IDENTIFIER` for Activity Monitor visibility
- Attempts to set bundle name via Foundation framework
- Process naming via enhanced macOS-specific methods

#### File Paths
- Automatic path separator handling (`/` for macOS)
- User home expansion via `os.path.expanduser()`
- Application bundle detection

## Testing macOS Compatibility

Run the compatibility test script:
```bash
python scripts/platform_checks/test_macos_compatibility.py
```

This tests:
- Platform detection
- Dependency imports
- Steam integration (macOS-specific)
- GUI components
- File path handling
- macOS-specific features (Foundation/AppKit)

## Enhanced macOS Features

### 🚀 New in this implementation:
- **Bundle Detection**: Automatically finds Steam.app in Applications
- **Process Checking**: Uses `pgrep` to detect Steam processes
- **Framework Integration**: Attempts to use Foundation when available
- **Environment Variables**: Sets `__CF_PROCESS_IDENTIFIER` for system integration

### 🔧 Framework Support

The launcher tries to use macOS frameworks when available:
- **Foundation**: For bundle and process identification (`NSBundle.mainBundle()`, `setProcessName_`)

## Limitations

### ⚠️ Known Limitations
- **Flatpak Support**: Linux-only (not applicable to macOS)
- **Windows Registry**: Windows-only (not applicable to macOS)
- **System Integration**: Limited without proper code signing

### 🔧 Workarounds
- Use `python -m main` instead of app bundles
- Install Steam normally for full integration
- Ensure Python is in PATH
- Run from Terminal for debugging

## Troubleshooting

### Common Issues

#### "Python not found"
```bash
# Check Python installation
python3 --version

# Add to PATH if needed
export PATH="/usr/local/bin:$PATH"
# Or use full path:
python3.12 -m main   # /usr/bin/python3 is older than the required 3.12
```

#### "Steam not found"
- Install Steam from steampowered.com
- Check Applications folder for Steam.app
- Verify Steam is in PATH

#### GUI doesn't start
- Install PyQt6: `pip install PyQt6`
- Check display drivers
- Run from Terminal if needed

#### Import errors
```bash
# Install all dependencies
pip install PyQt6 requests urllib3 chardet charset_normalizer pyqt6-sip qasync vdf psutil aiohttp aiofiles cryptography keyring maxminddb

# Install with macOS extras
pip install -e .[macos]

# Or install from requirements
pip install -r requirements.txt
```

#### Framework errors
```bash
# Install Xcode Command Line Tools
xcode-select --install

# Install macOS framework bindings (Foundation comes from PyObjC)
pip install pyobjc-framework   # or: pip install -e .[macos]
```

## Development Notes

### Platform-Specific Code
The codebase uses `sys.platform.startswith()` checks:
- `"darwin"`: macOS-specific code
- `"linux"`: Linux-specific code  
- `"win"`: Windows-specific code

### macOS APIs Used
- `os.path.expanduser()`: User home directory
- `pgrep` (async subprocess): Steam process checking
- `Foundation.NSBundle.mainBundle()`: App bundle detection
- `os.environ["__CF_PROCESS_IDENTIFIER"]`: Process identification

### File Structure
```
core/utils/process_name.py          # Cross-platform process naming (macOS enhanced)
core/services/steam/               # Steam integration
├── steam_executable_finder.py     # Linux/Windows detection
└── steam_executable_finder_macos.py # macOS-specific detection
scripts/platform_checks/test_macos_compatibility.py  # macOS testing
```

## Future Enhancements

### Planned macOS Features
- macOS app bundle creation (.app)
- Code signing support
- macOS notification integration
- Spotlight integration
- macOS menu bar integration
- Auto-updater support for macOS

### Contributing
When adding macOS-specific features:
1. Use `sys.platform.startswith("darwin")` checks
2. Add macOS-specific tests
3. Document macOS behavior
4. Test on clean macOS installation
5. Handle framework imports gracefully

## Support

For macOS-specific issues:
1. Run `python scripts/platform_checks/test_macos_compatibility.py`
2. Check the logs in Terminal output
3. Verify prerequisites are installed
4. Report issues with system information

---

**Note**: This implementation focuses on command-line usage (`python -m main`) rather than creating a standalone .app file. This approach provides better debugging and easier maintenance while maintaining full macOS compatibility.
