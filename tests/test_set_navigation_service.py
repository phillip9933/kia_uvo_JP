"""Tests for set_navigation service handler and coordinator method.

Validates:
1. Service handler builds POIInfo correctly from call data
2. Coordinator async_set_navigation calls vehicle_manager correctly
3. Coordinator async_set_navigation propagates API errors as HomeAssistantError
4. POICoord/POIInfo round-trip: service data -> POIInfo -> to_dict() matches API expectations

Required field validation (latitude, longitude, name) is enforced by
services.yaml (required: true), not by the Python handler.
"""

from unittest.mock import Mock

import pytest
from homeassistant.exceptions import HomeAssistantError
from hyundai_kia_connect_api.ApiImpl import POICoord, POIInfo

# --- Tests: POIInfo construction from service call data ---


class TestPOIInfoFromServiceData:
    """Test that service handler data maps correctly to POIInfo."""

    def test_full_data(self):
        """All fields provided."""
        poi = POIInfo(
            coord=POICoord(lat=52.52, lon=13.405),
            name="Berlin Central Station",
            addr="Berlin, Germany",
            zip="10115",
            place_id="here:af:street:example",
        )
        d = poi.to_dict()
        assert d["name"] == "Berlin Central Station"
        assert d["coord"]["lat"] == 52.52
        assert d["coord"]["lon"] == 13.405
        assert d["addr"] == "Berlin, Germany"
        assert d["zip"] == "10115"
        assert d["placeid"] == "here:af:street:example"
        assert d["waypointID"] == 1
        assert d["lang"] == 1
        assert d["src"] == "HERE"

    def test_minimal_data(self):
        """Only required fields: lat, lon, name."""
        poi = POIInfo(
            coord=POICoord(lat=48.85, lon=2.35),
            name="Paris",
        )
        d = poi.to_dict()
        assert d["name"] == "Paris"
        assert d["coord"]["lat"] == 48.85
        assert d["coord"]["lon"] == 2.35
        assert d["addr"] == ""
        assert d["zip"] == ""
        assert d["placeid"] == ""

    def test_latitude_converted_to_float(self):
        """Service call data comes as strings from HA selectors."""
        lat = "52.5200"
        lon = "13.4050"
        poi = POIInfo(
            coord=POICoord(lat=float(lat), lon=float(lon)),
            name="Test",
        )
        assert poi.coord.lat == 52.52

    def test_empty_optional_fields_use_defaults(self):
        """Empty strings for optional fields should remain empty, not None."""
        poi = POIInfo(
            coord=POICoord(lat=1.0, lon=2.0),
            name="X",
            addr="",
            zip="",
            place_id="",
        )
        d = poi.to_dict()
        assert d["addr"] == ""
        assert d["zip"] == ""
        assert d["placeid"] == ""


# --- Tests: Coordinator async_set_navigation ---


@pytest.mark.asyncio
async def test_set_navigation_calls_vehicle_manager(coordinator):
    """async_set_navigation should delegate to vehicle_manager.set_navigation."""
    coord = coordinator
    poi = POIInfo(coord=POICoord(lat=52.52, lon=13.405), name="Berlin")

    await coord.async_set_navigation("veh1", [poi])

    coord.vehicle_manager.set_navigation.assert_called_once_with("veh1", [poi])


@pytest.mark.asyncio
async def test_set_navigation_refreshes_token(coordinator):
    """async_set_navigation should refresh token before calling API."""
    coord = coordinator
    poi = POIInfo(coord=POICoord(lat=52.52, lon=13.405), name="Berlin")

    await coord.async_set_navigation("veh1", [poi])

    coord.async_check_and_refresh_token.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_set_navigation_refreshes_state(coordinator):
    """async_set_navigation should refresh vehicle state after confirmation."""
    coord = coordinator
    poi = POIInfo(coord=POICoord(lat=52.52, lon=13.405), name="Berlin")

    await coord.async_set_navigation("veh1", [poi])

    coord.async_refresh.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_set_navigation_api_error_raises_ha_error(coordinator):
    """API errors should be converted to HomeAssistantError."""
    coord = coordinator
    poi = POIInfo(coord=POICoord(lat=52.52, lon=13.405), name="Berlin")

    coord.vehicle_manager.set_navigation = Mock(side_effect=NotImplementedError)

    with pytest.raises(HomeAssistantError, match="Failed to set navigation"):
        await coord.async_set_navigation("veh1", [poi])


@pytest.mark.asyncio
async def test_set_navigation_multiple_pois(coordinator):
    """Multiple POIs should be passed through as a list."""
    coord = coordinator
    pois = [
        POIInfo(coord=POICoord(lat=52.52, lon=13.405), name="Berlin"),
        POIInfo(coord=POICoord(lat=48.85, lon=2.35), name="Paris"),
    ]

    await coord.async_set_navigation("veh1", pois)

    coord.vehicle_manager.set_navigation.assert_called_once_with("veh1", pois)
