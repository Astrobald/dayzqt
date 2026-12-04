# DayZQt on Linux

## Installation

### Dependencies

```bash
# Arch Linux
sudo pacman -S python python-pip python-pyqt6 python-aiohttp python-aiofiles \
  python-psutil python-vdf python-keyring python-cryptography \
  python-maxminddb python-requests python-qasync hicolor-icon-theme

# Ubuntu/Debian
sudo apt install python3 python3-pip python3-pyqt6 python3-aiohttp \
  python3-aiofiles python3-psutil python3-vdf python3-keyring \
  python3-cryptography python3-maxminddb python3-requests
# python3-qasync is only in recent Debian/Ubuntu releases; if apt cannot
# find it, run: pip install --user qasync

# Fedora (python3-qasync is not packaged: use the RPM, or
# `pip install --user qasync` after installing the packages below)
sudo dnf install python3 python3-pip python3-qt6 python3-aiohttp \
  python3-aiofiles python3-psutil python3-vdf python3-keyring \
  python3-cryptography python3-maxminddb python3-requests
```

### Install from source

```bash
git clone <repository-url>
cd dayzqt
pip install -r requirements.txt
python main.py
```

### Flatpak

DayZQt may be available as a Flatpak package. Check [Flathub](https://flathub.org) for availability.

## Platform Notes

- **Wayland**: DayZQt auto-detects Wayland. Override with `--force-x11` or `--force-wayland`.
- **Flatpak Steam**: If using Steam via Flatpak, DayZQt auto-detects and uses `flatpak run com.valvesoftware.Steam`.
- **GTK Modules**: Optional for Qt applications. On GNOME, install `appmenu-gtk-module` if menu integration is missing.

## Performance

- Server browser loads up to 2,000 servers by default (configurable via settings).
- A2S queries for favorite servers run in parallel (up to 5 concurrent).
- Intelligent caching with SQLite for offline fallback.

## Troubleshooting

### Steam not found
1. Ensure Steam is installed (not Flatpak) or install Flatpak support
2. Run `python main.py --verbose` for detailed logging

### A2S queries failing
- Check firewall allows UDP connections to game servers
- Some servers may block queries from residential IPs

### Wayland issues
- Use `--force-x11` to force X11 backend
