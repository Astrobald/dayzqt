"""Tests for ExternalLinkService protocol/URL dispatch branches."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.services.infra.external_link_service import ExternalLinkService

MODULE = "core.services.infra.external_link_service"


def _service() -> ExternalLinkService:
    finder = MagicMock()
    return ExternalLinkService(steam_executable_finder=finder)


class TestExecuteSteamProtocolCommand:
    """_execute_steam_protocol_command platform branches."""

    def test_linux_xdg_open_success(self) -> None:
        with (
            patch(f"{MODULE}.platform.system", return_value="Linux"),
            patch(f"{MODULE}.subprocess.Popen") as popen,
            patch(f"{MODULE}.webbrowser.open") as wb,
        ):
            ExternalLinkService._execute_steam_protocol_command(
                "steam://x", "https://fallback", "msg"
            )
        popen.assert_called_once()
        wb.assert_not_called()

    def test_linux_xdg_open_fails_with_fallback(self) -> None:
        with (
            patch(f"{MODULE}.platform.system", return_value="Linux"),
            patch(
                f"{MODULE}.subprocess.Popen",
                side_effect=OSError("no xdg-open"),
            ),
            patch(f"{MODULE}.webbrowser.open") as wb,
        ):
            ExternalLinkService._execute_steam_protocol_command(
                "steam://x", "https://fallback", "msg"
            )
        wb.assert_called_once_with("https://fallback")

    def test_linux_xdg_open_fails_no_fallback(self) -> None:
        with (
            patch(f"{MODULE}.platform.system", return_value="Linux"),
            patch(
                f"{MODULE}.subprocess.Popen",
                side_effect=OSError("no xdg-open"),
            ),
            patch(f"{MODULE}.webbrowser.open") as wb,
        ):
            ExternalLinkService._execute_steam_protocol_command(
                "steam://x", None, "msg"
            )
        wb.assert_not_called()

    def test_non_linux_uses_webbrowser(self) -> None:
        with (
            patch(f"{MODULE}.platform.system", return_value="Windows"),
            patch(f"{MODULE}.webbrowser.open") as wb,
        ):
            ExternalLinkService._execute_steam_protocol_command(
                "steam://x", None, "msg"
            )
        wb.assert_called_once_with("steam://x")

    def test_webbrowser_fails_falls_back(self) -> None:
        with (
            patch(f"{MODULE}.platform.system", return_value="Windows"),
            patch(
                f"{MODULE}.webbrowser.open",
                side_effect=[OSError("no browser"), None],
            ) as wb,
        ):
            ExternalLinkService._execute_steam_protocol_command(
                "steam://x", "https://fallback", "msg"
            )
        assert wb.call_count == 2
        wb.assert_called_with("https://fallback")


class TestOpenUrlDispatch:
    """open_url steam:// URL routing."""

    def test_workshop_download_item_malformed_falls_back_to_open_url(
        self,
    ) -> None:
        svc = _service()
        with patch.object(svc, "open_url") as mock_open:
            svc.open_url("steam://url/CommunityFilePage/123+workshop_download_item abc")
        mock_open.assert_called_once_with(
            "steam://url/CommunityFilePage/123+workshop_download_item abc"
        )

    def test_workshop_download_item_command(self) -> None:
        svc = _service()
        with patch.object(svc, "_execute_steam_protocol_command") as cmd:
            svc.open_url(
                "steam://url/CommunityFilePage/123+workshop_download_item 1 123"
            )
        cmd.assert_called_once()
        args = cmd.call_args.args
        assert "123" in args[1]  # fallback web url contains mod id

    def test_workshop_download_item_uses_steam_client_command(self) -> None:
        finder = MagicMock()
        finder.find_steam_executable = AsyncMock(return_value="/usr/bin/steam")
        svc = ExternalLinkService(steam_executable_finder=finder)
        with (
            patch.object(svc, "_execute_steam_protocol_command") as cmd,
            patch(f"{MODULE}.subprocess.Popen") as popen,
        ):
            svc.open_url(
                "steam://url/CommunityFilePage/123" "+workshop_download_item 221100 123"
            )
        popen.assert_called_once()
        argv = popen.call_args.args[0]
        assert argv == ["/usr/bin/steam", "+workshop_download_item", "221100", "123"]
        # The Workshop page is also surfaced in the Steam client.
        cmd.assert_called_once()
        assert cmd.call_args.args[0] == "steam://url/CommunityFilePage/123"
        assert "123" in cmd.call_args.args[1]

    def test_workshop_download_item_flatpak_command(self) -> None:
        finder = MagicMock()
        finder.find_steam_executable = AsyncMock(return_value="flatpak")
        svc = ExternalLinkService(steam_executable_finder=finder)
        with (
            patch.object(svc, "_execute_steam_protocol_command") as cmd,
            patch(f"{MODULE}.subprocess.Popen") as popen,
        ):
            svc.open_url(
                "steam://url/CommunityFilePage/456" "+workshop_download_item 221100 456"
            )
        argv = popen.call_args.args[0]
        assert argv == [
            "flatpak",
            "run",
            "com.valvesoftware.Steam",
            "+workshop_download_item",
            "221100",
            "456",
        ]
        cmd.assert_called_once()
        assert cmd.call_args.args[0] == "steam://url/CommunityFilePage/456"
        assert "456" in cmd.call_args.args[1]

    def test_workshop_download_item_falls_back_without_steam(self) -> None:
        finder = MagicMock()
        finder.find_steam_executable = AsyncMock(return_value=None)
        svc = ExternalLinkService(steam_executable_finder=finder)
        with (
            patch.object(svc, "_execute_steam_protocol_command") as cmd,
            patch(f"{MODULE}.subprocess.Popen") as popen,
        ):
            svc.open_url(
                "steam://url/CommunityFilePage/123" "+workshop_download_item 221100 123"
            )
        popen.assert_not_called()
        cmd.assert_called_once()
        # Fallback opens the plain Workshop page, not the broken command URL.
        assert cmd.call_args.args[0] == "steam://url/CommunityFilePage/123"
        assert "123" in cmd.call_args.args[1]

    def test_nav_workshop_subscribe(self) -> None:
        svc = _service()
        with patch.object(svc, "_open_steam_mod_download") as dl:
            svc.open_url("steam://nav/workshop/subscribe/999")
        dl.assert_called_once_with("999")

    def test_community_file_page(self) -> None:
        svc = _service()
        with patch.object(svc, "open_steam_workshop_item") as op:
            svc.open_url("steam://url/CommunityFilePage/555")
        op.assert_called_once_with("555")

    def test_friends_subscribe(self) -> None:
        svc = _service()
        with patch.object(svc, "_execute_steam_protocol_command") as cmd:
            svc.open_url("steam://friends/subscribe/777")
        cmd.assert_called_once()
        assert "777" in cmd.call_args.args[0]

    def test_validate_no_fallback(self) -> None:
        svc = _service()
        with patch.object(svc, "_execute_steam_protocol_command") as cmd:
            svc.open_url("steam://validate/107410")
        cmd.assert_called_once()
        assert cmd.call_args.args[1] is None  # no web fallback

    def test_generic_steam_url(self) -> None:
        svc = _service()
        with patch.object(svc, "_execute_steam_protocol_command") as cmd:
            svc.open_url("steam://something/else")
        cmd.assert_called_once()
        assert cmd.call_args.args[1] == "https://store.steampowered.com"

    def test_generic_web_url(self) -> None:
        svc = _service()
        with patch(f"{MODULE}.webbrowser.open") as wb:
            svc.open_url("https://example.com/page")
        wb.assert_called_once_with("https://example.com/page")

    def test_generic_web_url_restores_appimage_env(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import os

        svc = _service()
        monkeypatch.setenv("APPDIR", "/tmp/.mount_DayZQtXYZ")
        monkeypatch.setenv(
            "LD_LIBRARY_PATH",
            "/tmp/.mount_DayZQtXYZ/usr/share/dayzqt/_internal:/opt/gpu/lib",
        )
        with patch(f"{MODULE}.webbrowser.open") as wb:
            svc.open_url("https://example.com/page")
        wb.assert_called_once_with("https://example.com/page")
        assert os.environ["LD_LIBRARY_PATH"] == (
            "/tmp/.mount_DayZQtXYZ/usr/share/dayzqt/_internal:/opt/gpu/lib"
        )

    def test_open_steam_workshop_item_delegates(self) -> None:
        svc = _service()
        with patch.object(svc, "_execute_steam_protocol_command") as cmd:
            svc.open_steam_workshop_item("42")
        cmd.assert_called_once()
        assert "42" in cmd.call_args.args[0]
        assert "42" in cmd.call_args.args[1]

    def test_open_steam_mod_download_delegates(self) -> None:
        svc = _service()
        with patch.object(svc, "_execute_steam_protocol_command") as cmd:
            svc._open_steam_mod_download("88")
        cmd.assert_called_once()
        assert "88" in cmd.call_args.args[0]
