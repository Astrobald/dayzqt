"""Steam client log probes (``content_log.txt`` and ``workshop_log.txt``).

When the Steam client starts (or resumes an update), it runs a "Verifying
Installed" pass over the workshop content folder before it stages any
download, queues jobs behind other updates, and can cancel them with a
reason.  During those windows no chunk data reaches the temporary folders,
so the download monitor cannot tell a queued download apart from a stalled
one — nor a Steam-side failure apart from a slow transfer.

This module tails both client logs and reports a :class:`SteamLogSnapshot`:
whether the client is verifying installed files, whether it started a
workshop download job, which mods it explicitly acknowledged, which mods it
reported as failed, and the last cancellation reason.
"""

import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)

# Only the tail of the logs is relevant: the reported states are always
# recent events, and the files grow unboundedly over Steam sessions.
_LOG_TAIL_BYTES = 512 * 1024

# The probe result is cached briefly: the monitor evaluates every mod every
# cycle and re-reading megabytes per cycle is wasted I/O.
_PROBE_INTERVAL_SECONDS = 2.0

# Events slightly older than the monitoring session still count: the client
# may have started its verification just before the first trigger.
_SINCE_SKEW_SECONDS = 120.0

_TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"
_CONTENT_LINE_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] (.*)$")
_WORKSHOP_LINE_RE = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] \[AppID (\d+)\] (.*)$"
)
_REQUESTED_ITEM_RE = re.compile(r"requested item (\d+)")
_DOWNLOAD_ITEM_RE = re.compile(r"Download item (\d+) requested by app")
_ITEM_RESULT_RE = re.compile(r"Download item (\d+) result :\s*(.*)$")
_JOB_RESULT_RE = re.compile(r"Finished Workshop download job :\s*(.*)$")

# Markers in content_log.txt that end the verification state for the
# monitored AppID.
_CLEAR_MARKERS = (
    "Downloading",
    "update started",
    "Committing",
    "Workshop update changed : None",
)

_APP_ID_RE = "AppID {app_id} "


@dataclass(frozen=True)
class SteamLogSnapshot:
    """Latest known state of the Steam client's workshop activity.

    Attributes:
        verifying: The client is running its "verifying installed" pass.
        job_started: A workshop download job started since the session.
        acked_mods: Mod IDs the client explicitly acknowledged.
        failed_mods: Mod IDs the client reported as failed, with the result.
        job_failure: Failure result of the last finished download job.
        cancel_reason: Reason of the last ``Update canceled`` entry.
        delayed: Steam postponed the next workshop update.

    """

    verifying: bool = False
    job_started: bool = False
    acked_mods: frozenset[str] = frozenset()
    failed_mods: dict[str, str] = field(default_factory=dict)
    job_failure: str | None = None
    cancel_reason: str | None = None
    delayed: bool = False


class SteamLogMonitor:
    """Reports the Steam client's workshop activity from its log files.

    Both ``content_log.txt`` and ``workshop_log.txt`` are optional: missing
    files are skipped at probe time so a log created later is still found,
    and an absent log simply contributes nothing to the snapshot.
    """

    def __init__(
        self,
        content_log_paths: list[Path],
        workshop_log_paths: list[Path],
    ) -> None:
        """Initialize the monitor with candidate log file paths.

        Args:
            content_log_paths: ``content_log.txt`` candidates.
            workshop_log_paths: ``workshop_log.txt`` candidates.
        """
        self._content_log_paths = content_log_paths
        self._workshop_log_paths = workshop_log_paths
        self._cache: tuple[float, int, float, SteamLogSnapshot] | None = None

    def probe(self, app_id: int, since: float) -> SteamLogSnapshot:
        """Return the latest workshop activity snapshot for ``app_id``.

        The result is throttled per ``(app_id, since)`` pair: repeated calls
        with the same pair within ``_PROBE_INTERVAL_SECONDS`` return the
        cached snapshot; a different pair always rescans.

        Args:
            app_id: Steam AppID being monitored.
            since: Session start timestamp; only log events at or after
                ``since - _SINCE_SKEW_SECONDS`` are considered.

        Returns:
            The merged snapshot; empty when no log holds relevant events.
        """
        now = time.time()
        if (
            self._cache is not None
            and self._cache[1] == app_id
            and self._cache[2] == since
            and now - self._cache[0] < _PROBE_INTERVAL_SECONDS
        ):
            return self._cache[3]

        snapshot = SteamLogSnapshot()
        for path in self._workshop_log_paths:
            snapshot = self._merge(
                snapshot, self._scan_workshop_log(path, app_id, since)
            )
        for path in self._content_log_paths:
            snapshot = self._merge(
                snapshot, self._scan_content_log(path, app_id, since)
            )
        self._cache = (now, app_id, since, snapshot)
        return snapshot

    @staticmethod
    def _merge(base: SteamLogSnapshot, extra: SteamLogSnapshot) -> SteamLogSnapshot:
        """Merge two snapshots, keeping the most informative values."""
        return SteamLogSnapshot(
            verifying=base.verifying or extra.verifying,
            job_started=base.job_started or extra.job_started,
            acked_mods=base.acked_mods | extra.acked_mods,
            failed_mods={**extra.failed_mods, **base.failed_mods},
            job_failure=base.job_failure or extra.job_failure,
            cancel_reason=base.cancel_reason or extra.cancel_reason,
            delayed=base.delayed or extra.delayed,
        )

    @staticmethod
    def _read_tail(path: Path) -> tuple[list[str], bool] | None:
        """Read the tail of a log file.

        Args:
            path: Log file to read.

        Returns:
            ``(lines, truncated)`` or None when the file cannot be read.
        """
        try:
            if not path.is_file():
                return None
            with open(path, "rb") as f:
                truncated = path.stat().st_size > _LOG_TAIL_BYTES
                if truncated:
                    f.seek(-_LOG_TAIL_BYTES, 2)
                raw = f.read()
        except OSError as e:
            logger.debug(f"Cannot read Steam log {path}: {e}")
            return None
        lines = raw.decode("utf-8", errors="replace").splitlines()
        if truncated:
            # The first line may be cut mid-way through a log entry.
            lines = lines[1:]
        return lines, truncated

    @classmethod
    def _iter_entries(
        cls, lines: list[str], pattern: re.Pattern[str], since: float
    ) -> list[tuple[float, re.Match[str]]]:
        """Parse timestamped log lines newer than ``since - skew``.

        Args:
            lines: Raw log lines.
            pattern: Line regex whose group 1 is the timestamp.
            since: Session start timestamp.

        Returns:
            ``(epoch, match)`` pairs in file order.
        """
        cutoff = since - _SINCE_SKEW_SECONDS
        entries: list[tuple[float, re.Match[str]]] = []
        for line in lines:
            match = pattern.match(line)
            if match is None:
                continue
            try:
                timestamp = datetime.strptime(
                    match.group(1), _TIMESTAMP_FORMAT
                ).timestamp()
            except ValueError:
                continue
            if timestamp >= cutoff:
                entries.append((timestamp, match))
        return entries

    @classmethod
    def _scan_workshop_log(
        cls, path: Path, app_id: int, since: float
    ) -> SteamLogSnapshot:
        """Replay the workshop state from one ``workshop_log.txt`` tail."""
        tail = cls._read_tail(path)
        if tail is None:
            return SteamLogSnapshot()
        lines, _ = tail

        verifying = False
        job_started = False
        acked: set[str] = set()
        failed: dict[str, str] = {}
        job_failure: str | None = None
        cancel_reason: str | None = None
        delayed = False

        for ts, match in cls._iter_entries(lines, _WORKSHOP_LINE_RE, since):
            if int(match.group(2)) != app_id:
                continue
            text = match.group(3)

            if "Running full workshop file validation" in text:
                verifying = True
            elif text.startswith("Starting Workshop download job"):
                job_started = True
                descriptor = text[text.find("(") :]
                if "verifying" in descriptor:
                    verifying = True
                elif "downloading" in descriptor:
                    verifying = False
                requested = _REQUESTED_ITEM_RE.search(descriptor)
                if requested:
                    acked.add(requested.group(1))
            elif (result := _JOB_RESULT_RE.search(text)) is not None:
                outcome = result.group(1).strip()
                verifying = False
                # Failures must postdate the session: the skewed window
                # exists for state detection, but replaying an earlier
                # attempt's failure would abort every retry at once.
                # Log timestamps have one-second resolution, so the
                # comparison happens at second granularity.
                if outcome.lower() != "no error" and int(ts) >= int(since):
                    job_failure = outcome
            elif (item := _ITEM_RESULT_RE.search(text)) is not None:
                outcome = item.group(2).strip()
                if outcome != "OK" and int(ts) >= int(since):
                    failed[item.group(1)] = outcome
            elif (req := _DOWNLOAD_ITEM_RE.search(text)) is not None:
                acked.add(req.group(1))
            elif text.startswith("Update canceled:"):
                cancel_reason = text.split(":", 1)[1].strip()
            elif text.startswith("Delaying next workshop update"):
                delayed = True

        return SteamLogSnapshot(
            verifying=verifying,
            job_started=job_started,
            acked_mods=frozenset(acked),
            failed_mods=failed,
            job_failure=job_failure,
            cancel_reason=cancel_reason,
            delayed=delayed,
        )

    @classmethod
    def _scan_content_log(
        cls, path: Path, app_id: int, since: float
    ) -> SteamLogSnapshot:
        """Replay the verification state from one ``content_log.txt`` tail."""
        tail = cls._read_tail(path)
        if tail is None:
            return SteamLogSnapshot()
        lines, _ = tail

        verifying = False
        app_marker = _APP_ID_RE.format(app_id=app_id)
        for _ts, match in cls._iter_entries(lines, _CONTENT_LINE_RE, since):
            text = match.group(2)
            # ``Validation:`` entries carry no AppID: they only appear while
            # the client scans installed content, so they always count.
            if "Validation:" in text:
                verifying = True
                continue
            if app_marker not in text:
                continue
            if "Verifying Installed" in text:
                verifying = True
            elif any(marker in text for marker in _CLEAR_MARKERS):
                verifying = False
            elif "state changed :" in text:
                state = text.split("state changed :", 1)[1]
                if "Update" not in state:
                    verifying = False

        return SteamLogSnapshot(verifying=verifying)
