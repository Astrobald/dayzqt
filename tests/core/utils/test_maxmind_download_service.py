"""Tests for core.services.geolocation.maxmind_download_service."""

from __future__ import annotations

import gzip
import io
from pathlib import Path
from typing import Any
from unittest import mock

import aiohttp
import pytest

from core.services.geolocation.maxmind_download_service import (
    DBIP_BASE_URL,
    DOWNLOAD_TIMEOUT,
    MAX_RETRIES,
    MaxMindDownloadService,
    _decompress_gzip,
)


def make_async_cm(return_value: Any) -> mock.AsyncMock:
    """Create a mock that works as an async context manager."""
    cm = mock.AsyncMock()
    cm.__aenter__ = mock.AsyncMock(return_value=return_value)
    cm.__aexit__ = mock.AsyncMock(return_value=None)
    return cm


def make_mock_response(
    status: int = 200,
    headers: dict[str, str] | None = None,
    content: bytes = b"",
) -> mock.MagicMock:
    """Create a mock HTTP response with async context manager support."""
    response = mock.MagicMock()
    response.status = status
    response.headers = headers or {}
    response.__aenter__ = mock.AsyncMock(return_value=response)
    response.__aexit__ = mock.AsyncMock(return_value=None)
    response.raise_for_status = mock.Mock()
    if content:

        class _AsyncIter:
            def __init__(self, data: bytes) -> None:
                self._iter = iter([data])

            def __aiter__(self) -> _AsyncIter:
                return self

            async def __anext__(self) -> bytes:
                try:
                    return next(self._iter)
                except StopIteration:
                    raise StopAsyncIteration from None

        response.content.iter_chunked = mock.Mock(return_value=_AsyncIter(content))
    else:

        class _EmptyAsyncIter:
            def __aiter__(self) -> _EmptyAsyncIter:
                return self

            async def __anext__(self) -> bytes:
                raise StopAsyncIteration

        response.content.iter_chunked = mock.Mock(return_value=_EmptyAsyncIter())
    return response


def make_mock_session(response: mock.MagicMock) -> mock.AsyncMock:
    """Create a mock aiohttp session supporting async context manager."""
    session = mock.AsyncMock()
    session.__aenter__ = mock.AsyncMock(return_value=session)
    session.__aexit__ = mock.AsyncMock(return_value=None)
    session.get = mock.Mock(return_value=response)
    session.head = mock.Mock(return_value=make_async_cm(response))
    return session


@pytest.fixture
def service(tmp_path: Path) -> MaxMindDownloadService:
    """Create a MaxMindDownloadService with mocked geolocation dir."""
    svc = MaxMindDownloadService.__new__(MaxMindDownloadService)
    svc.geo_dir = tmp_path
    svc.target_file = tmp_path / "dbip-country-lite.mmdb"
    return svc


def test_dbip_base_url_format() -> None:
    """Test the DBIP base URL template format."""
    url = DBIP_BASE_URL.format(year=2024, month=1)
    assert url == ("https://download.db-ip.com/free/dbip-country-lite-2024-01.mmdb.gz")


def test_download_timeout_is_300() -> None:
    """Test that download timeout is set to 300 seconds."""
    assert DOWNLOAD_TIMEOUT == 300


def test_max_retries_is_3() -> None:
    """Test that max retries is set to 3."""
    assert MAX_RETRIES == 3


class TestInit:
    """Tests for MaxMindDownloadService initialization."""

    def test_init_sets_geo_dir(self, tmp_path: Path) -> None:
        """Test that __init__ sets the geo_dir attribute."""
        with mock.patch(
            "core.config.app_config.AppConfig.get_geolocation_dir",
            return_value=tmp_path,
        ):
            svc = MaxMindDownloadService()

        assert svc.geo_dir == tmp_path

    def test_init_sets_target_file(self, tmp_path: Path) -> None:
        """Test that __init__ sets the target_file attribute."""
        with mock.patch(
            "core.config.app_config.AppConfig.get_geolocation_dir",
            return_value=tmp_path,
        ):
            svc = MaxMindDownloadService()

        assert svc.target_file == tmp_path / "dbip-country-lite.mmdb"


class TestFindLatestDownloadUrl:
    """Tests for _find_latest_download_url."""

    @pytest.mark.asyncio
    async def test_finds_url_on_first_attempt(
        self, service: MaxMindDownloadService, tmp_path: Path
    ) -> None:
        """Test that the URL is found when the first attempt returns 200."""
        response = make_mock_response(status=200)
        session = make_mock_session(response)

        with mock.patch(
            "core.services.geolocation.maxmind_download_service.aiohttp.ClientSession",
            return_value=session,
        ):
            result = await service._find_latest_download_url()

        assert result is not None
        assert "dbip-country-lite" in result

    @pytest.mark.asyncio
    async def test_returns_none_when_not_found(
        self, service: MaxMindDownloadService
    ) -> None:
        """Test that None is returned when no URL returns 200."""
        response = make_mock_response(status=404)
        session = make_mock_session(response)

        with mock.patch(
            "core.services.geolocation.maxmind_download_service.aiohttp.ClientSession",
            return_value=session,
        ):
            result = await service._find_latest_download_url()

        assert result is None

    @pytest.mark.asyncio
    async def test_skips_timeout_errors(self, service: MaxMindDownloadService) -> None:
        """Test that TimeoutError is caught and the loop continues."""
        good_response = make_mock_response(status=200)
        session = mock.AsyncMock()
        session.__aenter__ = mock.AsyncMock(return_value=session)
        session.__aexit__ = mock.AsyncMock(return_value=None)

        call_count = [0]

        def mock_head(*args: Any, **kwargs: Any) -> Any:
            call_count[0] += 1
            if call_count[0] == 1:
                raise TimeoutError("timeout")
            return make_async_cm(good_response)

        session.head = mock_head

        with mock.patch(
            "core.services.geolocation.maxmind_download_service.aiohttp.ClientSession",
            return_value=session,
        ):
            result = await service._find_latest_download_url()

        assert result is not None
        assert call_count[0] == 2

    @pytest.mark.asyncio
    async def test_skips_client_errors(self, service: MaxMindDownloadService) -> None:
        """Test that ClientError is caught and the loop continues."""
        good_response = make_mock_response(status=200)
        session = mock.AsyncMock()
        session.__aenter__ = mock.AsyncMock(return_value=session)
        session.__aexit__ = mock.AsyncMock(return_value=None)

        call_count = [0]

        def mock_head(*args: Any, **kwargs: Any) -> Any:
            call_count[0] += 1
            if call_count[0] == 1:
                raise aiohttp.ClientError("connection failed")
            return make_async_cm(good_response)

        session.head = mock_head

        with mock.patch(
            "core.services.geolocation.maxmind_download_service.aiohttp.ClientSession",
            return_value=session,
        ):
            result = await service._find_latest_download_url()

        assert result is not None
        assert call_count[0] == 2


class TestDownloadDatabase:
    """Tests for download_database."""

    @pytest.mark.asyncio
    async def test_returns_false_when_url_not_found(
        self, service: MaxMindDownloadService
    ) -> None:
        """Test that download returns False when no URL is found."""
        with mock.patch.object(service, "_find_latest_download_url", return_value=None):
            success, message = await service.download_database()

        assert success is False
        assert "Could not find" in message

    @pytest.mark.asyncio
    async def test_calls_progress_callback_finding(
        self, service: MaxMindDownloadService
    ) -> None:
        """Test that progress callback is called during finding phase."""
        with mock.patch.object(service, "_find_latest_download_url", return_value=None):
            progress_calls: list[tuple[int, int, str]] = []

            def callback(downloaded: int, total: int, msg: str) -> None:
                progress_calls.append((downloaded, total, msg))

            await service.download_database(progress_callback=callback)

        assert any("Finding latest" in msg for _, _, msg in progress_calls)

    @pytest.mark.asyncio
    async def test_progress_callback_preparing(
        self, service: MaxMindDownloadService
    ) -> None:
        """Test that progress callback is called during preparing phase."""
        response = mock.MagicMock()
        response.status = 200
        response.headers = {"content-length": "0"}
        response.__aenter__ = mock.AsyncMock(return_value=response)
        response.__aexit__ = mock.AsyncMock(return_value=None)
        response.raise_for_status = mock.Mock()
        response.content.iter_chunked = mock.Mock(return_value=iter([]))

        session = mock.AsyncMock()
        session.__aenter__ = mock.AsyncMock(return_value=session)
        session.__aexit__ = mock.AsyncMock(return_value=None)
        session.get = mock.Mock(return_value=response)

        progress_calls: list[tuple[int, int, str]] = []

        def callback(d: int, t: int, msg: str) -> None:
            progress_calls.append((d, t, msg))

        with (
            mock.patch.object(
                service,
                "_find_latest_download_url",
                return_value="http://fake-url",
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service."
                "aiohttp.ClientSession",
                return_value=session,
            ),
            mock.patch("builtins.open", mock.mock_open()),
            mock.patch(
                "core.services.geolocation.maxmind_download_service._decompress_gzip"
            ),
            mock.patch.object(Path, "unlink"),
            mock.patch.object(Path, "rename"),
        ):
            await service.download_database(progress_callback=callback)

        assert any("Preparing download" in msg for _, _, msg in progress_calls)

    @pytest.mark.asyncio
    async def test_timeout_retry_and_fail(
        self, service: MaxMindDownloadService
    ) -> None:
        """Test that TimeoutError triggers retries and eventually fails."""
        session = mock.AsyncMock()
        session.__aenter__ = mock.AsyncMock(return_value=session)
        session.__aexit__ = mock.AsyncMock(return_value=None)
        session.get = mock.Mock(side_effect=TimeoutError("timeout"))

        with (
            mock.patch.object(
                service,
                "_find_latest_download_url",
                return_value="http://fake-url",
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service."
                "aiohttp.ClientSession",
                return_value=session,
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service.asyncio.sleep"
            ) as mock_sleep,
        ):
            mock_sleep.return_value = None

            success, message = await service.download_database()

        assert success is False
        assert "timeout" in message.lower()
        assert mock_sleep.call_count == MAX_RETRIES - 1

    @pytest.mark.asyncio
    async def test_client_error_retry_and_fail(
        self, service: MaxMindDownloadService
    ) -> None:
        """Test that ClientError triggers retries and eventually fails."""
        session = mock.AsyncMock()
        session.__aenter__ = mock.AsyncMock(return_value=session)
        session.__aexit__ = mock.AsyncMock(return_value=None)
        session.get = mock.Mock(side_effect=aiohttp.ClientError("connection failed"))

        with (
            mock.patch.object(
                service,
                "_find_latest_download_url",
                return_value="http://fake-url",
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service."
                "aiohttp.ClientSession",
                return_value=session,
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service.asyncio.sleep"
            ) as mock_sleep,
        ):
            mock_sleep.return_value = None

            success, message = await service.download_database()

        assert success is False
        assert "after" in message.lower()

    @pytest.mark.asyncio
    async def test_unexpected_error_is_caught(
        self, service: MaxMindDownloadService
    ) -> None:
        """Test that unexpected errors are caught and return failure."""
        session = mock.AsyncMock()
        session.__aenter__ = mock.AsyncMock(return_value=session)
        session.__aexit__ = mock.AsyncMock(return_value=None)
        session.get = mock.Mock(side_effect=RuntimeError("unexpected failure"))

        with (
            mock.patch.object(
                service,
                "_find_latest_download_url",
                return_value="http://fake-url",
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service."
                "aiohttp.ClientSession",
                return_value=session,
            ),
        ):
            success, message = await service.download_database()

        assert success is False
        assert "Unexpected error" in message

    @pytest.mark.asyncio
    async def test_successful_download(self, service: MaxMindDownloadService) -> None:
        """Test a successful download with decompression."""
        original_data = b"fake mmdb database content"
        compressed_buffer = io.BytesIO()
        with gzip.GzipFile(fileobj=compressed_buffer, mode="wb") as gz:
            gz.write(original_data)
        compressed_data = compressed_buffer.getvalue()

        service.geo_dir.mkdir(parents=True, exist_ok=True)

        response = make_mock_response(
            headers={"content-length": str(len(compressed_data))},
            content=compressed_data,
        )
        session = mock.AsyncMock()
        session.__aenter__ = mock.AsyncMock(return_value=session)
        session.__aexit__ = mock.AsyncMock(return_value=None)
        session.get = mock.Mock(return_value=response)

        mock_decompress = mock.Mock()

        with (
            mock.patch.object(
                service,
                "_find_latest_download_url",
                return_value="http://fake-url",
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service."
                "aiohttp.ClientSession",
                return_value=session,
            ),
            mock.patch("builtins.open", mock.mock_open()),
            mock.patch(
                "core.services.geolocation.maxmind_download_service._decompress_gzip",
                mock_decompress,
            ),
            mock.patch.object(Path, "unlink"),
            mock.patch.object(Path, "rename"),
        ):
            success, message = await service.download_database()

        assert success is True
        assert "successfully" in message
        mock_decompress.assert_called_once()

    @pytest.mark.asyncio
    async def test_progress_callback_during_download(
        self, service: MaxMindDownloadService
    ) -> None:
        """Test that progress callback is called during download with data."""
        original_data = b"fake mmdb content here"
        compressed_buffer = io.BytesIO()
        with gzip.GzipFile(fileobj=compressed_buffer, mode="wb") as gz:
            gz.write(original_data)
        compressed_data = compressed_buffer.getvalue()

        service.geo_dir.mkdir(parents=True, exist_ok=True)

        progress_calls: list[tuple[int, int, str]] = []

        def callback(d: int, t: int, msg: str) -> None:
            progress_calls.append((d, t, msg))

        response = make_mock_response(
            headers={"content-length": str(len(compressed_data))},
            content=compressed_data,
        )
        session = mock.AsyncMock()
        session.__aenter__ = mock.AsyncMock(return_value=session)
        session.__aexit__ = mock.AsyncMock(return_value=None)
        session.get = mock.Mock(return_value=response)

        with (
            mock.patch.object(
                service,
                "_find_latest_download_url",
                return_value="http://fake-url",
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service."
                "aiohttp.ClientSession",
                return_value=session,
            ),
            mock.patch("builtins.open", mock.mock_open()),
            mock.patch(
                "core.services.geolocation.maxmind_download_service._decompress_gzip"
            ),
            mock.patch.object(Path, "unlink"),
            mock.patch.object(Path, "rename"),
        ):
            await service.download_database(progress_callback=callback)

        download_calls = [msg for _, _, msg in progress_calls if "Downloading" in msg]
        assert len(download_calls) >= 1

    @pytest.mark.asyncio
    async def test_progress_callback_with_total_size_zero(
        self, service: MaxMindDownloadService
    ) -> None:
        """Test that download handles missing content-length gracefully."""
        service.geo_dir.mkdir(parents=True, exist_ok=True)

        response = make_mock_response(content=b"")
        session = mock.AsyncMock()
        session.__aenter__ = mock.AsyncMock(return_value=session)
        session.__aexit__ = mock.AsyncMock(return_value=None)
        session.get = mock.Mock(return_value=response)

        called_count = [0]

        def callback(d: int, t: int, msg: str) -> None:
            called_count[0] += 1

        with (
            mock.patch.object(
                service,
                "_find_latest_download_url",
                return_value="http://fake-url",
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service."
                "aiohttp.ClientSession",
                return_value=session,
            ),
            mock.patch("builtins.open", mock.mock_open()),
            mock.patch(
                "core.services.geolocation.maxmind_download_service._decompress_gzip"
            ),
            mock.patch.object(Path, "unlink"),
            mock.patch.object(Path, "rename"),
        ):
            await service.download_database(progress_callback=callback)

        assert called_count[0] >= 2

    @pytest.mark.asyncio
    async def test_no_progress_callback_no_crash(
        self, service: MaxMindDownloadService
    ) -> None:
        """Test that download works without a progress callback."""
        session = mock.AsyncMock()
        session.__aenter__ = mock.AsyncMock(return_value=session)
        session.__aexit__ = mock.AsyncMock(return_value=None)
        session.get = mock.Mock(side_effect=TimeoutError("timeout"))

        with (
            mock.patch.object(
                service,
                "_find_latest_download_url",
                return_value="http://fake-url",
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service."
                "aiohttp.ClientSession",
                return_value=session,
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service.asyncio.sleep"
            ) as mock_sleep,
        ):
            mock_sleep.return_value = None

            success, _ = await service.download_database()

        assert success is False


class TestIsDatabaseAvailable:
    """Tests for is_database_available."""

    def test_returns_true_when_file_exists(
        self, service: MaxMindDownloadService, tmp_path: Path
    ) -> None:
        """Test that True is returned when the database file exists."""
        db_file = tmp_path / "test.mmdb"
        db_file.write_text("data")
        service.target_file = db_file

        assert service.is_database_available() is True

    def test_returns_false_when_file_missing(
        self, service: MaxMindDownloadService
    ) -> None:
        """Test that False is returned when the database file doesn't exist."""
        service.target_file = service.geo_dir / "nonexistent.mmdb"

        assert service.is_database_available() is False


class TestGetDatabasePath:
    """Tests for get_database_path."""

    def test_returns_target_file_path(self, service: MaxMindDownloadService) -> None:
        """Test that the target file path is returned."""
        result = service.get_database_path()
        assert result == service.target_file


class TestDecompressGzip:
    """Tests for the bounded gzip decompression helper."""

    def test_decompresses_under_limit(self, tmp_path: Path) -> None:
        """Test that a small payload round-trips correctly."""
        src = tmp_path / "src.mmdb.gz"
        dst = tmp_path / "dst.mmdb"
        payload = b"x" * 1000
        with gzip.open(src, "wb") as f:
            f.write(payload)

        _decompress_gzip(src, dst, max_size=2048)

        assert dst.read_bytes() == payload

    def test_raises_past_limit(self, tmp_path: Path) -> None:
        """Test that decompression aborts once max_size is exceeded."""
        src = tmp_path / "src.mmdb.gz"
        dst = tmp_path / "dst.mmdb"
        with gzip.open(src, "wb") as f:
            f.write(b"x" * 1000)

        with pytest.raises(ValueError, match="exceeds limit"):
            _decompress_gzip(src, dst, max_size=100)

    @pytest.mark.asyncio
    async def test_download_size_limit_aborts(
        self, service: MaxMindDownloadService
    ) -> None:
        """Test that an oversized download fails without retrying."""
        service.geo_dir.mkdir(parents=True, exist_ok=True)
        response = make_mock_response(content=b"x" * 100)
        session = mock.AsyncMock()
        session.__aenter__ = mock.AsyncMock(return_value=session)
        session.__aexit__ = mock.AsyncMock(return_value=None)
        session.get = mock.Mock(return_value=response)

        with (
            mock.patch.object(
                service,
                "_find_latest_download_url",
                return_value="http://fake-url",
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service."
                "aiohttp.ClientSession",
                return_value=session,
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service.MAX_DOWNLOAD_SIZE",
                50,
            ),
        ):
            success, message = await service.download_database()

        assert success is False
        assert "size limit" in message.lower()
        assert not service.target_file.exists()

    def test_raises_on_invalid_gzip(self, tmp_path: Path) -> None:
        """Test that a non-gzip source raises instead of writing garbage."""
        src = tmp_path / "src.mmdb.gz"
        dst = tmp_path / "dst.mmdb"
        src.write_bytes(b"this is not gzip data")

        with pytest.raises(OSError):
            _decompress_gzip(src, dst, max_size=2048)

        # gzip.open is lazy: the target may exist but must stay empty.
        assert not dst.exists() or dst.read_bytes() == b""

    @pytest.mark.asyncio
    async def test_failed_decompression_cleans_temp_files(
        self, service: MaxMindDownloadService
    ) -> None:
        """Test that temp files are removed when decompression fails."""
        service.geo_dir.mkdir(parents=True, exist_ok=True)
        response = make_mock_response(content=b"not really gzip")
        session = mock.AsyncMock()
        session.__aenter__ = mock.AsyncMock(return_value=session)
        session.__aexit__ = mock.AsyncMock(return_value=None)
        session.get = mock.Mock(return_value=response)

        with (
            mock.patch.object(
                service,
                "_find_latest_download_url",
                return_value="http://fake-url",
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service."
                "aiohttp.ClientSession",
                return_value=session,
            ),
            mock.patch(
                "core.services.geolocation.maxmind_download_service._decompress_gzip",
                side_effect=ValueError("boom"),
            ),
        ):
            success, _ = await service.download_database()

        assert success is False
        assert not (service.geo_dir / "dbip-country-lite.mmdb.gz").exists()
        assert not (service.geo_dir / "dbip-country-lite.mmdb.tmp").exists()
        assert not service.target_file.exists()
