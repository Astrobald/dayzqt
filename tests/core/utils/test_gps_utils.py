"""Tests for GPSUtils."""

from __future__ import annotations

from unittest.mock import patch

from core.utils.gps_utils import GPSUtils


class TestHaversineDistance:
    """Tests for GPSUtils.haversine_distance."""

    def test_same_point_returns_zero(self) -> None:
        """Distance from a point to itself is zero."""
        result = GPSUtils.haversine_distance(45.0, 5.0, 45.0, 5.0)
        assert result == 0.0

    def test_known_distance_paris_lyon(self) -> None:
        """Paris to Lyon is approximately 394 km (within 5%)."""
        paris_lat, paris_lon = 48.8566, 2.3522
        lyon_lat, lyon_lon = 45.7640, 4.8357
        result = GPSUtils.haversine_distance(paris_lat, paris_lon, lyon_lat, lyon_lon)
        assert 380 < result < 410

    def test_known_distance_new_york_los_angeles(self) -> None:
        """New York to Los Angeles is approximately 3935 km (within 5%)."""
        ny_lat, ny_lon = 40.7128, -74.0060
        la_lat, la_lon = 34.0522, -118.2437
        result = GPSUtils.haversine_distance(ny_lat, ny_lon, la_lat, la_lon)
        assert 3700 < result < 4200

    def test_antipodal_points(self) -> None:
        """Antipodal points are near half Earth circumference (~20015 km)."""
        result = GPSUtils.haversine_distance(0.0, 0.0, 0.0, 180.0)
        assert 20000 < result < 20100

    def test_symmetry(self) -> None:
        """Distance is symmetric regardless of order."""
        result_ab = GPSUtils.haversine_distance(48.0, 2.0, 50.0, 4.0)
        result_ba = GPSUtils.haversine_distance(50.0, 4.0, 48.0, 2.0)
        assert result_ab == result_ba


class TestCalculateDistanceToServer:
    """Tests for GPSUtils.calculate_distance_to_server."""

    def test_all_none_returns_none(self) -> None:
        """None coordinates return None."""
        assert GPSUtils.calculate_distance_to_server(None, None, None, None) is None

    def test_user_lat_none_returns_none(self) -> None:
        """Missing user latitude returns None."""
        assert GPSUtils.calculate_distance_to_server(None, 2.0, 48.0, 5.0) is None

    def test_user_lon_none_returns_none(self) -> None:
        """Missing user longitude returns None."""
        assert GPSUtils.calculate_distance_to_server(48.0, None, 48.0, 5.0) is None

    def test_server_lat_none_returns_none(self) -> None:
        """Missing server latitude returns None."""
        assert GPSUtils.calculate_distance_to_server(48.0, 2.0, None, 5.0) is None

    def test_server_lon_none_returns_none(self) -> None:
        """Missing server longitude returns None."""
        assert GPSUtils.calculate_distance_to_server(48.0, 2.0, 48.0, None) is None

    def test_valid_coordinates_returns_distance(self) -> None:
        """Valid coordinates return a positive distance."""
        result = GPSUtils.calculate_distance_to_server(48.8566, 2.3522, 45.7640, 4.8357)
        assert result is not None
        assert result > 0

    def test_same_point_returns_zero(self) -> None:
        """Same coordinates return distance of zero (not None)."""
        result = GPSUtils.calculate_distance_to_server(45.0, 5.0, 45.0, 5.0)
        assert result is not None
        assert result == 0.0

    def test_zero_coordinates_not_none(self) -> None:
        """Zero coordinates (0,0,0,0) are valid and return a distance."""
        result = GPSUtils.calculate_distance_to_server(0.0, 0.0, 0.0, 0.0)
        assert result is not None
        assert result == 0.0

    def test_value_error_during_calculation_returns_none(self) -> None:
        """ValueError from haversine_distance is caught, returns None."""
        with patch(
            "core.utils.gps_utils.GPSUtils.haversine_distance",
            side_effect=ValueError("invalid"),
        ):
            result = GPSUtils.calculate_distance_to_server(48.0, 2.0, 50.0, 4.0)
        assert result is None

    def test_type_error_during_calculation_returns_none(self) -> None:
        """TypeError from haversine_distance is caught, returns None."""
        with patch(
            "core.utils.gps_utils.GPSUtils.haversine_distance",
            side_effect=TypeError("bad type"),
        ):
            result = GPSUtils.calculate_distance_to_server(48.0, 2.0, 50.0, 4.0)
        assert result is None


class TestFormatDistance:
    """Tests for GPSUtils.format_distance."""

    def test_none_returns_na(self) -> None:
        """None distance returns 'N/A'."""
        assert GPSUtils.format_distance(None) == "N/A"

    def test_zero_meters(self) -> None:
        """Zero distance shows as 0 m."""
        assert GPSUtils.format_distance(0.0) == "0 m"

    def test_less_than_one_km_shows_meters(self) -> None:
        """Distances below 1 km are shown in meters."""
        assert GPSUtils.format_distance(0.5) == "500 m"

    def test_less_than_one_km_rounds_down(self) -> None:
        """Sub-kilometer distances round to nearest integer meter."""
        assert GPSUtils.format_distance(0.750) == "750 m"

    def test_between_one_and_ten_km_shows_one_decimal(self) -> None:
        """Distances between 1 and 10 km show one decimal place."""
        result = GPSUtils.format_distance(5.5)
        assert result == "5.5 km"

    def test_between_one_and_ten_km_boundary_one(self) -> None:
        """Distance of exactly 1 km shows one decimal."""
        result = GPSUtils.format_distance(1.0)
        assert result == "1.0 km"

    def test_between_one_and_ten_km_boundary_ten(self) -> None:
        """Distance of just under 10 km shows one decimal."""
        result = GPSUtils.format_distance(9.9)
        assert result == "9.9 km"

    def test_ten_km_or_more_shows_integer(self) -> None:
        """Distances of 10 km or more show as integer."""
        result = GPSUtils.format_distance(15.7)
        assert result == "15 km"

    def test_large_distance_shows_integer(self) -> None:
        """Large distances are shown as integers."""
        result = GPSUtils.format_distance(1234.9)
        assert result == "1234 km"
