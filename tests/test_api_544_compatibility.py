"""Exercise the integration using public library models and synthetic I/O."""

import datetime as dt
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from hyundai_kia_connect_api import Token, Vehicle
from hyundai_kia_connect_api.ApiImpl import OTPRequest
from hyundai_kia_connect_api.const import ORDER_STATUS, WINDOW_STATE
from hyundai_kia_connect_api.Vehicle import DailyDrivingStats

from custom_components.kia_uvo.binary_sensor import (
    SENSOR_DESCRIPTIONS,
)
from custom_components.kia_uvo.binary_sensor import (
    async_setup_entry as async_setup_binary_sensors,
)
from custom_components.kia_uvo.config_flow import (
    STEP_CREDENTIALS_DATA_SCHEMA,
    ConfigFlow,
    InvalidAuth,
    validate_input,
)
from custom_components.kia_uvo.const import DOMAIN
from custom_components.kia_uvo.coordinator import (
    HyundaiKiaConnectDataUpdateCoordinator,
    _restore_token,
)
from custom_components.kia_uvo.cover import COVER_DESCRIPTIONS, HyundaiKiaConnectCover
from custom_components.kia_uvo.number import (
    NUMBER_DESCRIPTIONS,
    HyundaiKiaConnectNumber,
)
from custom_components.kia_uvo.sensor import (
    DailyDrivingStatsEntity,
    TodaysDailyDrivingStatsEntity,
)


async def test_login_result_distinguishes_otp_and_missing_tokens():
    hass = MagicMock()

    async def executor(target, *args):
        return target(*args)

    hass.async_add_executor_job = AsyncMock(side_effect=executor)
    manager = MagicMock()
    otp = OTPRequest("synthetic-request", "synthetic-key", True, False, None, None)
    manager.login.return_value = otp
    manager.token = None
    assert await validate_input(hass, manager) is otp

    manager.login.return_value = True
    with pytest.raises(InvalidAuth):
        await validate_input(hass, manager)

    manager.token = Token(username="synthetic-user", password="synthetic-pass")
    assert await validate_input(hass, manager) is manager.token

    manager.login.return_value = False
    with pytest.raises(InvalidAuth):
        await validate_input(hass, manager)


async def test_password_setup_uses_hosts_schema_and_saves_validated_session(
    monkeypatch,
):
    token = Token(username="synthetic-user", password="synthetic-pass")
    manager = MagicMock(token=token)
    manager.login.return_value = True
    monkeypatch.setattr(
        "custom_components.kia_uvo.config_flow.VehicleManager", lambda **_: manager
    )
    flow = ConfigFlow()
    flow.hass = MagicMock()

    async def executor(target, *args):
        return target(*args)

    flow.hass.async_add_executor_job = AsyncMock(side_effect=executor)
    flow.async_set_unique_id = AsyncMock()
    flow._abort_if_unique_id_configured = MagicMock()
    flow.async_show_form = MagicMock()
    flow.async_create_entry = MagicMock()

    await flow.async_step_user({"region": "2", "brand": "2"})
    schema = flow.async_show_form.call_args.kwargs["data_schema"]
    assert schema is STEP_CREDENTIALS_DATA_SCHEMA
    assert isinstance(schema, type(cv.PLATFORM_SCHEMA))
    credentials = schema({"username": token.username, "password": token.password})

    await flow.async_step_credentials_password(credentials)

    manager.login.assert_called_once_with()
    assert flow.async_create_entry.call_args.kwargs["data"]["token"] == token.to_dict()


def test_saved_token_upgrade_ignores_unusable_cache():
    token = Token(
        username="synthetic-user",
        password="synthetic-pass",
        access_token="synthetic-access",
        valid_until=dt.datetime(2035, 1, 1, tzinfo=dt.UTC),
    )
    data = token.to_dict()
    assert _restore_token(data, token.username) == token
    assert _restore_token(data, "different-account") is None
    assert _restore_token({**data, "valid_until": "invalid"}, token.username) is None
    assert _restore_token({**data, "access_token": None}, token.username) is None


@pytest.mark.parametrize("region", [9, 10])
def test_unsupported_region_never_constructs_api(monkeypatch, region):
    manager = MagicMock(side_effect=AssertionError("Unexpected API routing"))
    monkeypatch.setattr("custom_components.kia_uvo.coordinator.VehicleManager", manager)
    with pytest.raises(ConfigEntryError, match="does not support the saved region"):
        HyundaiKiaConnectDataUpdateCoordinator(
            MagicMock(), MagicMock(data={"region": region})
        )
    manager.assert_not_called()


@pytest.mark.parametrize(
    ("receipt", "status", "error"),
    [
        ("synthetic-action", ORDER_STATUS.SUCCESS, None),
        ("synthetic-action", ORDER_STATUS.FAILED, "rejected"),
        ("synthetic-action", ORDER_STATUS.TIMEOUT, "not confirmed"),
        ("synthetic-action", ORDER_STATUS.UNKNOWN, "not confirmed"),
        ("synthetic-action", ORDER_STATUS.PENDING, "not confirmed"),
        (None, None, "no confirmation receipt"),
    ],
)
async def test_lock_does_not_repeat_command(coordinator, receipt, status, error):
    manager = coordinator.vehicle_manager
    manager.lock.return_value = receipt
    manager.check_action_status.return_value = status
    if error:
        with pytest.raises(HomeAssistantError, match=error):
            await coordinator.async_lock_vehicle("synthetic-vehicle")
    else:
        await coordinator.async_lock_vehicle("synthetic-vehicle")

    manager.lock.assert_called_once_with("synthetic-vehicle")
    if receipt:
        manager.check_action_status.assert_called_once_with(
            "synthetic-vehicle", receipt, True, 60
        )
    else:
        manager.check_action_status.assert_not_called()
    coordinator.async_refresh.assert_awaited_once_with()


async def test_schedule_charge_and_departure_edits_have_separate_scopes(coordinator):
    coordinator.async_schedule_charging_and_climate = AsyncMock()

    await coordinator.async_set_off_peak_charging("synthetic", start=dt.time(22))
    options = coordinator.async_schedule_charging_and_climate.call_args.args[1]
    assert options.off_peak_start_time == dt.time(22)
    assert options.first_departure is None and options.second_departure is None

    await coordinator.async_set_departure_climate_enabled("synthetic", 2, False)
    options = coordinator.async_schedule_charging_and_climate.call_args.args[1]
    assert options.first_departure is None
    assert options.second_departure.climate_enabled is False
    assert options.charging_enabled is None and options.off_peak_start_time is None


@pytest.mark.parametrize("description", COVER_DESCRIPTIONS, ids=lambda item: item.key)
async def test_window_open_targets_one_physical_window(coordinator, description):
    coordinator.async_set_windows = AsyncMock()
    cover = HyundaiKiaConnectCover(coordinator, description, Vehicle(id="synthetic"))

    await cover.async_open_cover()

    options = coordinator.async_set_windows.call_args.args[1]
    assert {
        name: value for name, value in vars(options).items() if value is not None
    } == {description.window_position: WINDOW_STATE.OPEN}


async def test_optional_telemetry_preserves_unknown_and_decodes_seat_heating(
    coordinator,
):
    vehicle = Vehicle(id="synthetic", front_left_seat_status="Off")
    coordinator.vehicle_manager.vehicles = {vehicle.id: vehicle}
    entry = MagicMock(unique_id="synthetic-entry")
    coordinator.hass.data = {DOMAIN: {entry.unique_id: coordinator}}
    entities = []

    await async_setup_binary_sensors(coordinator.hass, entry, entities.extend)

    by_key = {item.entity_description.key: item for item in entities}
    assert "front_left_door_is_locked" not in by_key
    sensor = by_key["front_left_seat_heater_on"]
    assert sensor.is_on is False

    vehicle.front_left_seat_status = "Low Heat"
    assert sensor.is_on is True

    vehicle.front_left_seat_status = None
    assert sensor.is_on is None
    lock = next(
        item for item in SENSOR_DESCRIPTIONS if item.key == "front_left_door_is_locked"
    )
    assert lock.is_on(vehicle) is None
    vehicle.front_left_door_is_locked = False
    assert lock.is_on(vehicle) is True


def test_undated_driving_stat_does_not_hide_dated_data(coordinator):
    now = dt.datetime.combine(dt.date.today(), dt.time())
    vehicle = Vehicle(
        id="synthetic",
        _daily_stats=[DailyDrivingStats(), DailyDrivingStats(date=now, distance=5)],
    )
    daily = DailyDrivingStatsEntity(coordinator, vehicle)
    today = TodaysDailyDrivingStatsEntity(coordinator, vehicle)
    assert daily.extra_state_attributes[now.date().isoformat()]["distance"] == 5
    assert today.extra_state_attributes["distance"] == 5


async def test_charge_limit_keeps_other_target_and_rejects_missing_state(coordinator):
    coordinator.async_set_charge_limits = AsyncMock()
    vehicle = Vehicle(id="synthetic", ev_charge_limits_ac=80, ev_charge_limits_dc=90)
    number = HyundaiKiaConnectNumber(coordinator, NUMBER_DESCRIPTIONS[0], vehicle)
    number.async_write_ha_state = MagicMock()

    await number.async_set_native_value(70.0)
    coordinator.async_set_charge_limits.assert_awaited_once_with(vehicle.id, 70, 90)

    with pytest.raises(HomeAssistantError, match="steps of 10%"):
        await number.async_set_native_value(70.5)
    vehicle.ev_charge_limits_dc = None
    with pytest.raises(HomeAssistantError, match="DC charging limit is unavailable"):
        await number.async_set_native_value(70.0)
    assert coordinator.async_set_charge_limits.await_count == 1
