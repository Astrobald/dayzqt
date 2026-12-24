# Windows Compatibility Guide

This document explains how to run DayZQt on Windows and what functionality is supported.

## Quick Start

### Prerequisites
- Python 3.12+ installed and in PATH
- Steam installed (optional but recommended)

### Installation
```cmd
# Clone the repository
git clone <repository-url>
cd dayzqt

# Install dependencies
pip install -r requirements.txt

# Or install from pyproject.toml
pip install -e .
```

### Running the Application
```cmd
# Run the launcher
python -m main

# Or with explicit python path
python.exe -m main
```

## Windows-Specific Features

### ✅ Fully Supported
- **GUI Interface**: PyQt6 works natively on Windows
- **Process Naming**: console title set to "dayzqt" via `SetConsoleTitleW()` (Task Manager still shows the interpreter)
- **Steam Integration**: Basic Steam URL handling
- **Configuration**: SQLite database and JSON config files
- **Network Operations**: Server browsing and mod management

### 🔧 Windows-Specific Implementation

#### Steam Detection
The launcher automatically detects Steam installation on Windows using:
1. **Windows Registry**: Checks `HKEY_LOCAL_MACHINE\SOFTWARE\Valve\Steam` and `HKEY_CURRENT_USER\SOFTWARE\Valve\Steam`
2. **Common Paths**: Searches in:
   - `%ProgramFiles(x86)%\Steam\steam.exe`
   - `%ProgramFiles%\Steam\steam.exe`
   - `%LocalAppData%\Steam\steam.exe`
3. **PATH Fallback**: Uses `steam` command if in PATH

#### Process Management
- Steam URLs open through the OS protocol handler via the `webbrowser` module (`webbrowser.open`), with a web-page fallback when the handler fails
- Workshop downloads invoke the Steam client directly (`<steam> +workshop_download_item ...`) through `subprocess.Popen`
- Process naming via `SetConsoleTitleW()` Windows API: it renames the console title only, the executable name shown in Task Manager is unchanged

#### File Paths
- Automatic path separator handling (`\` vs `/`)
- Environment variable expansion (`%ProgramFiles%`, etc.)

## Testing Windows Compatibility

Run the compatibility test script:
```cmd
python scripts/platform_checks/test_windows_compatibility.py
```

This tests:
- Platform detection
- Dependency imports
- Steam integration
- GUI components
- File path handling

## Limitations

### ⚠️ Known Limitations
- **Flatpak Support**: Linux-only (not applicable to Windows)
- **Wayland Support**: Linux-only (not applicable to Windows)
- **System Integration**: No Windows installer/exe creation (yet)

### 🔧 Workarounds
- Use `python -m main` instead of exe
- Install Steam normally for full integration
- Ensure Python is in PATH

## Troubleshooting

### Common Issues

#### "Python not found"
```cmd
# Check Python installation
python --version

# Add to PATH if needed
# Or use full path:
C:\Python312\python.exe -m main
```

#### "Steam not found"
- Install Steam from steampowered.com
- Check if Steam is in default location
- Verify Windows Registry entries

#### GUI doesn't start
- Install PyQt6: `pip install PyQt6`
- Check display drivers
- Run as administrator if needed

#### Import errors
```cmd
# Install all dependencies
pip install PyQt6 requests urllib3 chardet charset_normalizer pyqt6-sip qasync vdf psutil aiohttp aiofiles cryptography keyring maxminddb

# Or install from requirements
pip install -r requirements.txt
```

## Development Notes

### Platform-Specific Code
The codebase uses `sys.platform.startswith()` checks:
- `"win"`: Windows-specific code
- `"linux"`: Linux-specific code  
- `"darwin"`: macOS-specific code

### Windows APIs Used
- `winreg`: Registry access for Steam detection
- `ctypes.windll.kernel32`: Process naming (`SetConsoleTitleW`)
- `webbrowser`: URL handling (protocol handler + web fallback)
- `psutil.process_iter`: Steam client running check in the service; `subprocess` with `tasklist` in the finder diagnostic

### File Structure
```
core/utils/process_name.py          # Cross-platform process naming
core/services/steam/               # Steam integration
├── steam_executable_finder.py     # Windows registry/path detection
└── steam_integration_service.py    # Steam client launch, library and DayZ paths
core/services/infra/external_link_service.py  # Steam protocol URLs and web fallbacks
scripts/platform_checks/test_windows_compatibility.py  # Windows testing
```

## Future Enhancements

### Planned Windows Features
- Windows installer (NSIS/Inno Setup)
- Windows service integration
- Auto-updater support
- Windows notification integration
- Registry-based configuration

### Contributing
When adding Windows-specific features:
1. Use `sys.platform.startswith("win")` checks
2. Add Windows-specific tests
3. Document Windows behavior
4. Test on clean Windows installation

## Support

For Windows-specific issues:
1. Run `python scripts/platform_checks/test_windows_compatibility.py`
2. Check the logs in the console output
3. Verify prerequisites are installed
4. Report issues with system information

---

**Note**: This implementation focuses on command-line usage (`python -m main`) rather than creating a standalone .exe file. This approach provides better debugging and easier maintenance.
