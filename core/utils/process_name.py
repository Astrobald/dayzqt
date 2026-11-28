"""Process name utility for cross-platform process identification.

This module provides a native implementation to set the process name
without requiring additional dependencies. Compatible with Linux, Windows,
and macOS platforms.

Functions:
    set_process_name: Set the process name using native system calls.
"""

import ctypes
import ctypes.util
import os
import sys


def set_process_name(process_name: str) -> None:
    """Set the process name using native system calls.

    Compatible with:
    - Linux: uses prctl(PR_SET_NAME)
    - Windows: uses SetConsoleTitle
    - macOS: limited support

    Args:
        process_name: The process name to set (max 15 characters on Linux)

    """
    try:
        if sys.platform.startswith("linux"):
            # Linux: use prctl(PR_SET_NAME, name)
            libc = ctypes.CDLL(ctypes.util.find_library("c"))
            pr_set_name = 15
            # Limit to 15 characters on Linux (16 including null terminator)
            name_bytes = process_name.encode("utf-8")[:15]
            libc.prctl(pr_set_name, name_bytes)

        elif sys.platform.startswith("win"):
            # Windows: use SetConsoleTitle for console visibility
            try:
                kernel32 = ctypes.windll.kernel32  # type: ignore[union-attr, attr-defined]
                kernel32.SetConsoleTitleW(process_name)
            except (OSError, AttributeError):
                # Fallback for non-console Windows applications
                pass

        elif sys.platform.startswith("darwin"):
            # macOS: set process name via environment and try to set app name
            pass

            # Set process identifier for Activity Monitor
            os.environ["__CF_PROCESS_IDENTIFIER"] = process_name

            # Try to set application name (works for some apps)
            try:
                # This is a macOS-specific way to set the process name
                # that might be visible in Activity Monitor
                import Foundation  # pyright: ignore[reportMissingImports]

                bundle = Foundation.NSBundle.mainBundle()
                if bundle:
                    # Set the bundle name if we're in a bundle
                    bundle.setProcessName_(process_name)
            except (ImportError, AttributeError):
                # Foundation/AppKit not available, fall back to environment only
                pass

    except (OSError, AttributeError, ImportError):
        # Silently fail if system calls are not available
        pass
