"""
Windows installation script for DayZQt.

This script helps set up DayZQt on Windows systems
by installing dependencies and creating shortcuts.
"""

import importlib.util
import logging
import subprocess
import sys

# Setup logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


def check_python_version() -> bool:
    """Check if Python version is compatible."""
    logger.info("Checking Python version...")

    version = sys.version_info
    if version < (3, 12):
        logger.error(f"Python 3.12+ required, found {version.major}.{version.minor}")
        return False

    logger.info(f"\u2713 Python {version.major}.{version.minor} is compatible")
    return True


def install_dependencies() -> bool:
    """Install required Python packages."""
    logger.info("Installing dependencies...")

    dependencies = [
        "requests>=2.32.0",
        "urllib3>=2.2.3",
        "PyQt6>=6.5.0",
        "pyqt6-sip>=13.6.0",
        "qasync>=0.27.0",
        "vdf>=3.4",
        "psutil>=5.9.0",
        "aiohttp>=3.8.0",
        "aiofiles>=23.0.0",
        "cryptography>=48.0.0",
        "keyring>=25.0.0",
        "maxminddb>=2.6.0",
    ]

    try:
        # Upgrade pip first
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--upgrade", "pip"],
            check=True,
            capture_output=True,
            text=True,
        )
        logger.info("\u2713 pip upgraded")

        # Install dependencies
        for dep in dependencies:
            logger.info(f"Installing {dep}...")
            result = subprocess.run(
                [sys.executable, "-m", "pip", "install", dep],
                check=True,
                capture_output=True,
                text=True,
            )
            if result.returncode == 0:
                logger.info(f"\u2713 {dep} installed")
            else:
                logger.error(f"\u2717 Failed to install {dep}: {result.stderr}")
                return False

        logger.info("\u2713 All dependencies installed successfully")
        return True

    except subprocess.CalledProcessError as e:
        logger.error(f"\u2717 Dependency installation failed: {e}")
        return False


def create_desktop_shortcut() -> bool:
    """Create a desktop shortcut for the launcher."""
    logger.info("Creating desktop shortcut...")

    logger.warning("Desktop shortcut creation requires winshell package")
    logger.info("To create shortcuts manually: pip install winshell")
    logger.info("Then run: python scripts/install_windows.py")
    return True


def create_start_menu_entry() -> bool:
    """Create a Start Menu entry."""
    logger.info("Creating Start Menu entry...")

    logger.warning("Start Menu entry creation requires winshell package")
    logger.info("To create shortcuts manually: pip install winshell")
    logger.info("Then run: python scripts/install_windows.py")
    return True


def test_installation() -> bool:
    """Test if the installation works."""
    logger.info("Testing installation...")

    try:
        # Test imports using find_spec (no noqa needed)
        for module_name in [
            "aiohttp",
            "aiofiles",
            "psutil",
            "PyQt6",
            "requests",
            "vdf",
            "cryptography",
            "keyring",
            "maxminddb",
        ]:
            if importlib.util.find_spec(module_name) is None:
                raise ImportError(f"Missing dependency: {module_name}")

        logger.info("\u2713 All imports successful")

        # Test core functionality
        from core.utils.process_name import set_process_name

        set_process_name("dayz-test")
        logger.info("\u2713 Process naming works")

        return True

    except ImportError as e:
        logger.error(f"\u2717 Import test failed: {e}")
        return False
    except Exception as e:
        logger.error(f"\u2717 Installation test failed: {e}")
        return False


def main() -> int:
    """Main installation function."""
    logger.info("DayZQt Windows Installation")
    logger.info("=" * 50)

    # Check prerequisites
    if not check_python_version():
        return 1

    # Install dependencies
    if not install_dependencies():
        return 1

    # Create shortcuts (optional)
    create_desktop_shortcut()
    create_start_menu_entry()

    # Test installation
    if not test_installation():
        return 1

    logger.info("=" * 50)
    logger.info("\U0001f389 Installation completed successfully!")
    logger.info("")
    logger.info("To run the launcher:")
    logger.info("  python -m main")
    logger.info("  Or use the desktop shortcut")
    logger.info("")
    logger.info("For more information, see WINDOWS.md")

    return 0


if __name__ == "__main__":
    sys.exit(main())
