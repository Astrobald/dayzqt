"""
Test script to verify macOS compatibility for DayZQt.

This script checks if all macOS-specific functionality works correctly
when running on macOS systems.
"""

import asyncio
import importlib.util
import logging
import os
import sys

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


def test_platform_detection() -> bool:
    """Test platform detection functionality."""
    logger.info("=== Testing Platform Detection ===")

    logger.info("Platform: %s", sys.platform)
    logger.info("System: %s", os.name)
    logger.info("Python version: %s", sys.version)

    try:
        from core.utils.process_name import set_process_name

        set_process_name("dayz-test")
        logger.info("\u2713 Process name setting works")
    except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
        logger.error("\u2717 Process name setting failed: %s", e)

    if not sys.platform.startswith("darwin"):
        logger.error(
            "Platform mismatch: this script must run on macOS (detected %s)",
            sys.platform,
        )
        return False
    return True


async def test_steam_integration() -> bool:
    """Test Steam integration on macOS."""
    logger.info("=== Testing Steam Integration ===")

    try:
        from core.services.steam.steam_executable_finder_macos import (
            SteamExecutableFinderMacOS,
        )

        finder = SteamExecutableFinderMacOS()

        steam_exe = await finder.find_steam_executable()
        if steam_exe:
            logger.info("\u2713 Steam executable found: %s", steam_exe)
        else:
            logger.warning(
                "\u26a0 Steam executable not found (may be normal if Steam not installed)"
            )

        is_running = await finder.is_steam_running()
        logger.info("\u2713 Steam running check: %s", is_running)

        return True
    except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
        logger.error("\u2717 Steam integration test failed: %s", e)
        return False


def test_dependencies() -> bool:
    """Test core dependencies."""
    logger.info("=== Testing Dependencies ===")

    dependencies = [
        ("PyQt6", "PyQt6.QtWidgets"),
        ("requests", "requests"),
        ("aiohttp", "aiohttp"),
        ("psutil", "psutil"),
    ]

    all_good = True
    for name, module in dependencies:
        try:
            __import__(module)
            logger.info("\u2713 %s", name)
        except ImportError as e:
            logger.error("\u2717 %s: %s", name, e)
            all_good = False

    return all_good


def test_gui_imports() -> bool:
    """Test GUI imports without creating QApplication."""
    logger.info("=== Testing GUI Imports ===")

    try:
        from gui.common.log_buffer import LogBuffer

        logger.info("\u2713 Core GUI imports successful")

        LogBuffer()
        logger.info("\u2713 Log buffer creation successful")

        return True
    except (
        AttributeError,
        RuntimeError,
        OSError,
        ValueError,
        TypeError,
        ImportError,
    ) as e:
        logger.error("\u2717 GUI import test failed: %s", e)
        return False


def test_file_paths() -> bool:
    """Test file path handling."""
    logger.info("=== Testing File Paths ===")

    try:
        test_path = os.path.join("test", "path", "file.txt")
        logger.info("\u2713 Path joining: %s", test_path)

        if sys.platform.startswith("darwin"):
            home_expanded = os.path.expanduser("~")
            logger.info("\u2713 User home expansion: %s", home_expanded)

        return True
    except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
        logger.error("\u2717 File path test failed: %s", e)
        return False


def test_macos_specific() -> bool:
    """Test macOS-specific functionality."""
    logger.info("=== Testing macOS-Specific Features ===")

    try:
        if importlib.util.find_spec("Foundation") is not None:
            logger.info("\u2713 Foundation framework available")
        else:
            logger.warning("\u26a0 Foundation framework not available")

        if importlib.util.find_spec("AppKit") is not None:
            logger.info("\u2713 AppKit framework available")
        else:
            logger.warning("\u26a0 AppKit framework not available")

        os.environ["__CF_PROCESS_IDENTIFIER"] = "dayz-test"
        logger.info("\u2713 Process identifier set")

        return True
    except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
        logger.error("\u2717 macOS-specific test failed: %s", e)
        return False


async def main() -> int:
    """Run all compatibility tests."""
    logger.info("Starting macOS Compatibility Tests")
    logger.info("=" * 50)

    tests = [
        ("Platform Detection", test_platform_detection),
        ("Dependencies", test_dependencies),
        ("Steam Integration", test_steam_integration),
        ("GUI Imports", test_gui_imports),
        ("File Paths", test_file_paths),
        ("macOS-Specific", test_macos_specific),
    ]

    results: list[tuple[str, bool]] = []
    for test_name, test_func in tests:
        try:
            if asyncio.iscoroutinefunction(test_func):
                result = await test_func()
            else:
                result = test_func()
            results.append((test_name, result))
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as e:
            logger.error("Test %s crashed: %s", test_name, e)
            results.append((test_name, False))

    logger.info("=" * 50)
    logger.info("=== Test Summary ===")

    passed = 0
    total = len(results)

    for test_name, result in results:
        status = "\u2713 PASS" if result else "\u2717 FAIL"
        logger.info("%s: %s", test_name, status)
        if result:
            passed += 1

    logger.info("\nOverall: %d/%d tests passed", passed, total)

    if passed == total:
        logger.info("\U0001f389 All tests passed! macOS compatibility looks good.")
        return 0
    else:
        logger.warning("\u26a0 Some tests failed. Check the logs above.")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
