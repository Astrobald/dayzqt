r"""DayZ client log crash-signature analyzer.

Reads DayZ client log files (``*.rpt``, ``*.log``) written into the user-local
DayZ folder (``AppData\Local\DayZ`` on Windows, or the Proton prefix equivalent
on Linux) and matches their content against a curated set of crash signatures.
Each matched signature yields a plain-language explanation and an actionable
remediation hint.

The analyzer is deliberately side-effect free: it only reads log files and
returns structured results. It is used by the crash diagnostic flow and can
also be invoked on demand from the doctor or a GUI "analyze logs" button.

English is the source language for explanations and hints; their runtime
translations live in :func:`translate_signature` as literal ``_()`` msgids
so the catalogs can extract them automatically.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.utils.dayz_log_cleaner import find_dayz_logs_directories
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# Suffixes of DayZ log files worth analyzing (crash dumps .mdmp are binary and
# are skipped for text signature matching).
_LOG_SUFFIXES: tuple[str, ...] = (".rpt", ".log")

# Maximum number of bytes to read from each log file. DayZ .rpt files can grow
# very large; we only need the tail where crash signatures usually appear.
_READ_LIMIT_BYTES: int = 2_000_000

# Maximum number of most-recent log files to inspect per directory.
_MAX_LOG_FILES: int = 5


def _safe_mtime(path: Path) -> float:
    """Return a file's modification time, or 0.0 if it cannot be stat'ed.

    Used as a sort key so that a file disappearing between ``iterdir`` and
    ``stat`` does not abort the whole directory scan.
    """
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


@dataclass(frozen=True)
class DayzLogSignature:
    """A single crash signature match.

    Attributes:
        name: Short, stable identifier for the signature (e.g. ``"access_violation"``).
        pattern: Compiled regular expression matched against log text (case-insensitive).
        explanation: Plain-language description of what the signature means.
        fix_suggestion: Actionable remediation hint in English.
        severity: Relative severity hint (``"low"``, ``"medium"``, ``"high"``, ``"critical"``).

    """

    name: str
    pattern: re.Pattern[str]
    explanation: str
    fix_suggestion: str
    severity: str


# Curated crash signatures. Order matters: more specific patterns should be
# listed before more general ones so the most accurate explanation wins.
_SIGNATURES: tuple[DayzLogSignature, ...] = (
    DayzLogSignature(
        name="access_violation",
        pattern=re.compile(
            r"access violation|memory access violation|0x[0-9a-fA-F]{8}.*"
            r"(read|write) of address|exception code:\s*0xC0000005",
            re.IGNORECASE,
        ),
        explanation=(
            "DayZ tried to read or write a memory address it does not own "
            "(access violation). This is commonly caused by an incompatible "
            "Proton version, a broken mod framework, or corrupted game files."
        ),
        fix_suggestion=(
            "Verify DayZ game files via Steam, switch to a different Proton "
            "version in the launch options, or disable recently installed mods."
        ),
        severity="high",
    ),
    DayzLogSignature(
        name="out_of_memory",
        pattern=re.compile(
            r"out of memory|out of virtual memory|allocation failed|"
            r"failed to allocate|std::bad_alloc",
            re.IGNORECASE,
        ),
        explanation=(
            "DayZ ran out of memory while running. This can happen with many "
            "mods, high view distance settings, or insufficient system RAM."
        ),
        fix_suggestion=(
            "Close other applications, lower the view distance in game "
            "settings, or disable some mods before relaunching."
        ),
        severity="high",
    ),
    DayzLogSignature(
        name="d3d_device_lost",
        pattern=re.compile(
            r"d3d device lost|device lost|directx.*error|graphics device|"
            r"render device lost",
            re.IGNORECASE,
        ),
        explanation=(
            "The graphics device was lost or reset while DayZ was running. "
            "This is typically a driver crash, GPU overheating, or an "
            "unsupported graphics setting under Proton."
        ),
        fix_suggestion=(
            "Update your graphics drivers, lower graphics settings, or try a "
            "different Proton/GE-Proton version for the game."
        ),
        severity="medium",
    ),
    DayzLogSignature(
        name="stack_overflow",
        pattern=re.compile(r"stack overflow|stack overflow exception", re.IGNORECASE),
        explanation=(
            "DayZ exceeded its call-stack limit, usually due to a recursive "
            "script or a mod with deeply nested event calls."
        ),
        fix_suggestion=(
            "Disable recently added mods, especially script-heavy ones, and "
            "relaunch with a minimal mod set."
        ),
        severity="medium",
    ),
    DayzLogSignature(
        name="missing_mod",
        pattern=re.compile(
            r"missing mod|mod not found|cannot find mod|required mod.*missing",
            re.IGNORECASE,
        ),
        explanation=(
            "A mod required by the server is not installed locally. The game "
            "may fail to connect or crash shortly after joining."
        ),
        fix_suggestion=(
            "Use the mod manager to download the missing mods listed by the "
            "server, then relaunch."
        ),
        severity="medium",
    ),
    DayzLogSignature(
        name="connection_timeout",
        pattern=re.compile(
            r"connection timed out|server not responding|cannot connect to|"
            r"failed to connect to server",
            re.IGNORECASE,
        ),
        explanation=(
            "DayZ could not establish or maintain a connection to the game "
            "server. This is usually a network issue or the server being "
            "temporarily unreachable."
        ),
        fix_suggestion=(
            "Check your internet connection, verify the server is online, and "
            "try reconnecting after a few minutes."
        ),
        severity="low",
    ),
    DayzLogSignature(
        name="file_not_found",
        pattern=re.compile(
            r"file not found|cannot open file|failed to load|missing file",
            re.IGNORECASE,
        ),
        explanation=(
            "DayZ tried to load a file that does not exist. This can indicate "
            "a corrupted installation or a mod referencing a missing asset."
        ),
        fix_suggestion=(
            "Verify DayZ game files via Steam, or remove recently added mods "
            "that may reference missing assets."
        ),
        severity="medium",
    ),
    DayzLogSignature(
        name="assertion_failure",
        pattern=re.compile(r"\bassertion\s+(?:failed|failure|error)\b", re.IGNORECASE),
        explanation=(
            "An internal DayZ assertion failed, indicating an unexpected "
            "internal state. This is often triggered by a mod or a specific "
            "game situation."
        ),
        fix_suggestion=(
            "Note what you were doing when the crash happened, disable mods "
            "one at a time to isolate the culprit, and report persistent "
            "assertions with the .rpt log attached."
        ),
        severity="medium",
    ),
)


def translate_signature(signature: DayzLogSignature) -> tuple[str, str]:
    """Return the translated explanation and fix hint for a signature.

    Literal ``_()`` strings keep the msgids extractable by ``make i18n``.
    Unknown signature names fall back to their original English text.

    Args:
        signature: Matched crash signature.

    Returns:
        Tuple of ``(explanation, fix_suggestion)`` text in the active locale.

    """
    from core.i18n import _

    translations: dict[str, tuple[str, str]] = {
        "access_violation": (
            _(
                "DayZ tried to read or write a memory address it does not own "
                "(access violation). This is commonly caused by an incompatible "
                "Proton version, a broken mod framework, or corrupted game files."
            ),
            _(
                "Verify DayZ game files via Steam, switch to a different Proton "
                "version in the launch options, or disable recently installed mods."
            ),
        ),
        "out_of_memory": (
            _(
                "DayZ ran out of memory while running. This can happen with many "
                "mods, high view distance settings, or insufficient system RAM."
            ),
            _(
                "Close other applications, lower the view distance in game "
                "settings, or disable some mods before relaunching."
            ),
        ),
        "d3d_device_lost": (
            _(
                "The graphics device was lost or reset while DayZ was running. "
                "This is typically a driver crash, GPU overheating, or an "
                "unsupported graphics setting under Proton."
            ),
            _(
                "Update your graphics drivers, lower graphics settings, or try a "
                "different Proton/GE-Proton version for the game."
            ),
        ),
        "stack_overflow": (
            _(
                "DayZ exceeded its call-stack limit, usually due to a recursive "
                "script or a mod with deeply nested event calls."
            ),
            _(
                "Disable recently added mods, especially script-heavy ones, and "
                "relaunch with a minimal mod set."
            ),
        ),
        "missing_mod": (
            _(
                "A mod required by the server is not installed locally. The game "
                "may fail to connect or crash shortly after joining."
            ),
            _(
                "Use the mod manager to download the missing mods listed by the "
                "server, then relaunch."
            ),
        ),
        "connection_timeout": (
            _(
                "DayZ could not establish or maintain a connection to the game "
                "server. This is usually a network issue or the server being "
                "temporarily unreachable."
            ),
            _(
                "Check your internet connection, verify the server is online, and "
                "try reconnecting after a few minutes."
            ),
        ),
        "file_not_found": (
            _(
                "DayZ tried to load a file that does not exist. This can indicate "
                "a corrupted installation or a mod referencing a missing asset."
            ),
            _(
                "Verify DayZ game files via Steam, or remove recently added mods "
                "that may reference missing assets."
            ),
        ),
        "assertion_failure": (
            _(
                "An internal DayZ assertion failed, indicating an unexpected "
                "internal state. This is often triggered by a mod or a specific "
                "game situation."
            ),
            _(
                "Note what you were doing when the crash happened, disable mods "
                "one at a time to isolate the culprit, and report persistent "
                "assertions with the .rpt log attached."
            ),
        ),
    }
    return translations.get(
        signature.name, (signature.explanation, signature.fix_suggestion)
    )


@dataclass(frozen=True)
class DayzLogAnalysisResult:
    """Result of analyzing DayZ log files.

    Attributes:
        signatures: List of matched crash signatures, most relevant first.
        files_inspected: Number of log files actually read.
        files_considered: Number of log files found and eligible.
        latest_log_path: Path to the most recent log file inspected, if any.
        latest_log_mtime: Modification time (epoch seconds) of the latest log.

    """

    signatures: tuple[DayzLogSignature, ...]
    files_inspected: int
    files_considered: int
    latest_log_path: Path | None
    latest_log_mtime: float | None

    @property
    def has_crash_signatures(self) -> bool:
        """Return True when at least one crash signature was matched."""
        return bool(self.signatures)

    @property
    def most_severe(self) -> DayzLogSignature | None:
        """Return the signature with the highest severity, if any."""
        if not self.signatures:
            return None
        order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        return min(self.signatures, key=lambda s: order.get(s.severity, 9))

    def to_dict(self) -> dict[str, Any]:
        """Return a plain-dict, JSON-serialisable view of the result."""
        return {
            "signatures": [
                {
                    "name": s.name,
                    "explanation": s.explanation,
                    "fix_suggestion": s.fix_suggestion,
                    "severity": s.severity,
                }
                for s in self.signatures
            ],
            "files_inspected": self.files_inspected,
            "files_considered": self.files_considered,
            "latest_log_path": (
                str(self.latest_log_path) if self.latest_log_path else None
            ),
            "latest_log_mtime": self.latest_log_mtime,
            "has_crash_signatures": self.has_crash_signatures,
        }


class DayzLogAnalyzer:
    """Analyzes DayZ client log files for crash signatures.

    The analyzer is side-effect free: it only reads log files and returns
    structured results. Use :meth:`analyze` to run a full analysis over the
    DayZ logs directories resolved for the configured Steam libraries.
    """

    def __init__(self) -> None:
        """Initialize the DayzLogAnalyzer."""
        self._signatures = _SIGNATURES

    def _read_log_tail(self, log_path: Path) -> str:
        """Read the tail of a log file, bounded by ``_READ_LIMIT_BYTES``.

        Args:
            log_path: Path to the log file.

        Returns:
            The file's tail content as text (undecodable bytes are replaced).
        """
        try:
            size = log_path.stat().st_size
        except OSError:
            return ""
        if not size:
            return ""
        read_size = min(size, _READ_LIMIT_BYTES)
        offset = size - read_size
        try:
            with log_path.open("rb") as f:
                f.seek(offset)
                raw = f.read(read_size)
            return raw.decode("utf-8", errors="replace")
        except OSError as exc:
            logger.debug("Could not read log file %s: %s", log_path, exc)
            return ""

    def _match_signatures(self, text: str) -> list[DayzLogSignature]:
        """Return all signatures whose pattern matches the given text.

        Args:
            text: Log text to scan.

        Returns:
            List of matching signatures (deduplicated by name).
        """
        matched: list[DayzLogSignature] = []
        seen: set[str] = set()
        for sig in self._signatures:
            if sig.name in seen:
                continue
            if sig.pattern.search(text):
                matched.append(sig)
                seen.add(sig.name)
        return matched

    def analyze_log_file(self, log_path: Path) -> DayzLogAnalysisResult:
        """Analyze a single DayZ log file for crash signatures.

        Args:
            log_path: Path to the log file (``.rpt`` or ``.log``).

        Returns:
            Analysis result for this file.
        """
        text = self._read_log_tail(log_path)
        signatures = self._match_signatures(text)
        try:
            mtime = log_path.stat().st_mtime
        except OSError:
            mtime = None
        return DayzLogAnalysisResult(
            signatures=tuple(signatures),
            files_inspected=1,
            files_considered=1,
            latest_log_path=log_path,
            latest_log_mtime=mtime,
        )

    def analyze_logs_for_libraries(
        self, library_paths: list[Path], app_id: str
    ) -> DayzLogAnalysisResult:
        r"""Analyze DayZ log files across all Steam library log directories.

        Resolves the DayZ logs directories for the given libraries (Proton
        prefix on Linux, ``%LOCALAPPDATA%\\DayZ`` on Windows) and inspects the
        most recent log files from each directory.

        Args:
            library_paths: Steam library root paths (each containing
                ``steamapps``).
            app_id: Steam AppID used in the compatdata folder name.

        Returns:
            Aggregated analysis result across all log directories.
        """
        logs_dirs = find_dayz_logs_directories(library_paths, app_id=app_id)

        all_signatures: list[DayzLogSignature] = []
        seen_names: set[str] = set()
        files_considered = 0
        files_inspected = 0
        latest_path: Path | None = None
        latest_mtime: float | None = None

        for logs_dir in logs_dirs:
            try:
                eligible = [
                    p
                    for p in logs_dir.iterdir()
                    if p.is_file() and p.suffix.lower() in _LOG_SUFFIXES
                ]
                entries = sorted(eligible, key=_safe_mtime, reverse=True)[
                    :_MAX_LOG_FILES
                ]
            except OSError as exc:
                logger.debug("Could not list logs directory %s: %s", logs_dir, exc)
                continue

            files_considered += len(eligible)
            for log_path in entries:
                try:
                    mtime = log_path.stat().st_mtime
                except OSError:
                    mtime = None
                if latest_mtime is None or (mtime is not None and mtime > latest_mtime):
                    latest_mtime = mtime
                    latest_path = log_path

                result = self.analyze_log_file(log_path)
                files_inspected += result.files_inspected
                for sig in result.signatures:
                    if sig.name not in seen_names:
                        all_signatures.append(sig)
                        seen_names.add(sig.name)

        return DayzLogAnalysisResult(
            signatures=tuple(all_signatures),
            files_inspected=files_inspected,
            files_considered=files_considered,
            latest_log_path=latest_path,
            latest_log_mtime=latest_mtime,
        )

    async def analyze_for_preferences(
        self,
        preferences: Any,
        steam_service: Any,
    ) -> DayzLogAnalysisResult:
        """Analyze DayZ logs using preferences + steam service for context.

        Convenience entry point that resolves library paths and app id from
        the injected services, mirroring how :func:`clean_dayz_logs_on_launch`
        locates the logs.

        Args:
            preferences: Preferences controller (provides ``CLEAN_DAYZ_LOGS_ON_LAUNCH``-style
                reads and ``USER_STEAM_ID`` / app id resolution).
            steam_service: Steam integration service (provides
                ``get_steam_library_paths``).

        Returns:
            Aggregated analysis result across all log directories.
        """
        from core.utils.game_app_id import get_game_app_id

        try:
            library_paths = await steam_service.get_steam_library_paths()
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError) as exc:
            logger.debug("Could not resolve Steam library paths: %s", exc)
            library_paths = []

        app_id = get_game_app_id(preferences)
        return self.analyze_logs_for_libraries(library_paths, app_id)


def analyze_dayz_logs(library_paths: list[Path], app_id: str) -> DayzLogAnalysisResult:
    """Analyze DayZ log files for crash signatures (module-level helper).

    Args:
        library_paths: Steam library root paths (each containing ``steamapps``).
        app_id: Steam AppID used in the compatdata folder name.

    Returns:
        Aggregated analysis result across all log directories.
    """
    analyzer = DayzLogAnalyzer()
    return analyzer.analyze_logs_for_libraries(library_paths, app_id)
