"""
Tests for RestClient URL building.
"""

from unittest.mock import MagicMock

from core.services.network.async_http_client import RestClient


class TestRestClient:
    """Tests for RestClient URL building."""

    def test_build_url_with_trailing_slash_base(self) -> None:
        """Test _build_url with base URL having trailing slash."""
        mock_http_client = MagicMock()
        client = RestClient("https://api.example.com/", mock_http_client)

        url = client._build_url("endpoint/path")
        assert url == "https://api.example.com/endpoint/path"

    def test_build_url_without_trailing_slash_base(self) -> None:
        """Test _build_url with base URL without trailing slash."""
        mock_http_client = MagicMock()
        client = RestClient("https://api.example.com", mock_http_client)

        url = client._build_url("endpoint/path")
        assert url == "https://api.example.com/endpoint/path"

    def test_build_url_with_leading_slash_endpoint(self) -> None:
        """Test _build_url with endpoint having leading slash."""
        mock_http_client = MagicMock()
        client = RestClient("https://api.example.com", mock_http_client)

        url = client._build_url("/endpoint/path")
        assert url == "https://api.example.com/endpoint/path"

    def test_build_url_with_both_slashes(self) -> None:
        """Test _build_url with both base and endpoint having slashes."""
        mock_http_client = MagicMock()
        client = RestClient("https://api.example.com/", mock_http_client)

        url = client._build_url("/endpoint/path")
        assert url == "https://api.example.com/endpoint/path"

    def test_build_url_steam_api_example(self) -> None:
        """Test _build_url with Steam API example."""
        mock_http_client = MagicMock()
        client = RestClient("https://api.steampowered.com", mock_http_client)

        url = client._build_url("ISteamRemoteStorage/GetPublishedFileDetails/v0001/")
        assert (
            url
            == "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v0001/"
        )
