"""Tests for SCPI PSU platforms (sensor, binary_sensor, switch, number, button)."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.scpi_psu import (
    binary_sensor,
    button,
    number,
    sensor,
    switch,
)
from custom_components.scpi_psu.const import CONF_SERIAL_PORT, DOMAIN
from custom_components.scpi_psu.coordinator import ScpiPsuCoordinator, ScpiPsuData
from custom_components.scpi_psu.scpi_psu_client import (
    FIELD_CURRENT,
    FIELD_DMM,
    FIELD_FAULT_ALARM,
    FIELD_OCP_TRIPPED,
    FIELD_OPP_TRIPPED,
    FIELD_OUTPUT_ENABLED,
    FIELD_OVP_TRIPPED,
    FIELD_POWER,
    FIELD_STATUS_TEXT,
    FIELD_VOLTAGE,
    ChannelTelemetry,
)

_STANDARD_DEFAULT_CH1 = {
    FIELD_VOLTAGE,
    FIELD_CURRENT,
    FIELD_POWER,
    FIELD_OUTPUT_ENABLED,
    FIELD_STATUS_TEXT,
    FIELD_OVP_TRIPPED,
    FIELD_OCP_TRIPPED,
}
_OWON_DEFAULT_CH1 = _STANDARD_DEFAULT_CH1 | {FIELD_FAULT_ALARM, FIELD_OPP_TRIPPED}


def _setup_coordinator(
    hass: HomeAssistant,
    entry_id: str,
    data: ScpiPsuData | None = None,
    *,
    title: str = "Test PSU",
) -> tuple[MockConfigEntry, ScpiPsuCoordinator]:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=title,
        data={CONF_SERIAL_PORT: "socket://127.0.0.1:5025"},
        entry_id=entry_id,
    )
    entry.add_to_hass(hass)
    coordinator = ScpiPsuCoordinator(hass, entry)
    if data is not None:
        coordinator.data = data
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    return entry, coordinator


async def _collect_entities(platform_mod: Any, hass: HomeAssistant, entry: MockConfigEntry) -> list:
    added: list = []
    await platform_mod.async_setup_entry(hass, entry, added.extend)  # type: ignore[attr-defined]
    return added


async def test_sensor_entities(hass: HomeAssistant) -> None:
    entry, coordinator = _setup_coordinator(
        hass,
        "test_sensor_entry",
        ScpiPsuData(
            system_error="0,No error",
            channels={
                1: ChannelTelemetry(
                    channel=1,
                    voltage=12.34,
                    current=1.5,
                    power=18.51,
                    status_text="Active",
                )
            },
        ),
    )

    added: list[sensor.ScpiPsuSensor] = await _collect_entities(sensor, hass, entry)
    assert len(added) == 5

    for ent in added:
        ent.hass = hass
        await ent.async_added_to_hass()

    assert coordinator.active_fields_by_channel == {
        1: {FIELD_VOLTAGE, FIELD_CURRENT, FIELD_POWER, FIELD_STATUS_TEXT}
    }

    sensor_map = {ent.entity_description.key: ent for ent in added}
    assert sensor_map["voltage"].available is True
    assert sensor_map["voltage"].native_value == 12.34
    assert sensor_map["current"].native_value == 1.5
    assert sensor_map["power"].native_value == 18.51
    assert sensor_map["status"].native_value == "Active"
    assert sensor_map["error_register"].native_value == "0,No error"

    for ent in added:
        await ent.async_will_remove_from_hass()
    assert coordinator.active_fields_by_channel == {1: _STANDARD_DEFAULT_CH1}

    from custom_components.scpi_psu.scpi_psu_client.models import PsuIdentity

    coordinator.client.identity = PsuIdentity(
        manufacturer="OWON",
        model="SPM6103",
        serial_number="123",
        firmware="1.0",
        raw_idn="OWON,SPM6103,123,1.0",
        profile_key="owon",
        hw_max_voltage=60.0,
        hw_max_current=10.0,
        has_dmm=True,
    )
    coordinator.data.dmm_reading = 3.3
    dmm_added: list[sensor.ScpiPsuSensor] = await _collect_entities(sensor, hass, entry)
    assert len(dmm_added) == 6
    dmm_map = {ent.entity_description.key: ent for ent in dmm_added}
    dmm_map["dmm"].hass = hass
    await dmm_map["dmm"].async_added_to_hass()
    assert FIELD_DMM in coordinator.active_fields_by_channel[1]
    assert dmm_map["dmm"].native_value == 3.3
    await dmm_map["dmm"].async_will_remove_from_hass()


async def test_binary_sensor_entities(hass: HomeAssistant) -> None:
    entry, coordinator = _setup_coordinator(
        hass,
        "test_bin_sensor_entry",
        ScpiPsuData(
            connected=True,
            responding=True,
            channels={
                1: ChannelTelemetry(
                    channel=1,
                    fault_alarm=False,
                    ovp_tripped=False,
                    ocp_tripped=True,
                    opp_tripped=False,
                )
            },
        ),
    )

    std_added: list[binary_sensor.ScpiPsuBinarySensor] = await _collect_entities(
        binary_sensor, hass, entry
    )
    assert len(std_added) == 3
    std_keys = {b.entity_description.key for b in std_added}
    assert std_keys == {"connected", "ovp_tripped", "ocp_tripped"}
    std_map = {b.entity_description.key: b for b in std_added}
    assert std_map["connected"].is_on is True
    assert std_map["ovp_tripped"].is_on is False
    assert std_map["ocp_tripped"].is_on is True

    from custom_components.scpi_psu.scpi_psu_client.models import parse_idn

    coordinator.client.identity = parse_idn("OWON,SPE6103,123,1.0")
    added: list[binary_sensor.ScpiPsuBinarySensor] = await _collect_entities(
        binary_sensor, hass, entry
    )
    assert {e.entity_description.key for e in added} == {
        "fault",
        "connected",
        "ovp_tripped",
        "ocp_tripped",
        "opp_tripped",
    }

    for ent in added:
        ent.hass = hass
        await ent.async_added_to_hass()

    assert coordinator.active_fields_by_channel == {
        1: {FIELD_FAULT_ALARM, FIELD_OVP_TRIPPED, FIELD_OCP_TRIPPED, FIELD_OPP_TRIPPED}
    }

    bin_map = {ent.entity_description.key: ent for ent in added}
    assert bin_map["connected"].is_on is True
    assert bin_map["fault"].is_on is False
    assert bin_map["ocp_tripped"].is_on is True
    assert bin_map["opp_tripped"].name == "Over-temperature Protection (OTP)"
    assert bin_map["opp_tripped"].unique_id == f"{entry.entry_id}_opp_tripped"

    for ent in added:
        await ent.async_will_remove_from_hass()
    assert coordinator.active_fields_by_channel == {1: _OWON_DEFAULT_CH1}


async def test_switch_entity(hass: HomeAssistant) -> None:
    entry, coordinator = _setup_coordinator(
        hass,
        "test_switch_entry",
        ScpiPsuData(channels={1: ChannelTelemetry(channel=1, output_enabled=True)}),
    )

    added: list[switch.ScpiPsuOutputSwitch] = await _collect_entities(switch, hass, entry)
    assert len(added) == 1

    sw = added[0]
    sw.hass = hass
    await sw.async_added_to_hass()
    assert coordinator.active_fields_by_channel == {1: {FIELD_OUTPUT_ENABLED}}
    assert sw.is_on is True

    with patch.object(coordinator, "async_set_output", new_callable=AsyncMock) as mock_set:
        await sw.async_turn_off()
        mock_set.assert_awaited_once_with(False, channel=1)

        await sw.async_turn_on()
        mock_set.assert_awaited_with(True, channel=1)

    await sw.async_will_remove_from_hass()
    assert coordinator.active_fields_by_channel == {1: _STANDARD_DEFAULT_CH1}


async def test_multichannel_switch_entities(hass: HomeAssistant) -> None:
    entry, coordinator = _setup_coordinator(
        hass,
        "test_multi_switch_entry",
        ScpiPsuData(
            channel_count=3,
            channels={
                1: ChannelTelemetry(channel=1, output_enabled=True),
                2: ChannelTelemetry(channel=2, output_enabled=False),
                3: ChannelTelemetry(channel=3),
            },
        ),
        title="Rigol DP832",
    )
    coordinator.client.identity = coordinator.identity.__class__(
        manufacturer="RIGOL",
        model="DP832",
        serial_number="DP80000001",
        firmware="00.01.16",
        raw_idn="RIGOL TECHNOLOGIES,DP832,DP80000001,00.01.16",
        profile_key="standard",
        hw_max_voltage=30.0,
        hw_max_current=3.0,
        channels=3,
    )

    added: list[switch.SwitchEntity] = await _collect_entities(switch, hass, entry)
    assert len(added) == 4
    for ent in added:
        ent.hass = hass
        await ent.async_added_to_hass()

    assert coordinator.active_fields_by_channel == {
        1: {FIELD_OUTPUT_ENABLED},
        2: {FIELD_OUTPUT_ENABLED},
        3: {FIELD_OUTPUT_ENABLED},
    }

    master_sw = added[0]
    ch1_sw = added[1]
    ch2_sw = added[2]
    ch3_sw = added[3]

    assert isinstance(master_sw, switch.ScpiPsuMasterOutputSwitch)
    assert master_sw.is_on is True

    assert isinstance(ch1_sw, switch.ScpiPsuOutputSwitch)
    assert ch1_sw.is_on is True
    assert ch2_sw.is_on is False
    assert ch3_sw.is_on is None

    with patch.object(coordinator, "async_set_all_outputs", new_callable=AsyncMock) as mock_set_all:
        await master_sw.async_turn_on()
        mock_set_all.assert_awaited_once_with(True)
        await master_sw.async_turn_off()
        mock_set_all.assert_awaited_with(False)

    with patch.object(coordinator, "async_set_output", new_callable=AsyncMock) as mock_set_ch:
        await ch2_sw.async_turn_on()
        mock_set_ch.assert_awaited_once_with(True, channel=2)
        await ch2_sw.async_turn_off()
        mock_set_ch.assert_awaited_with(False, channel=2)

    for ent in added:
        await ent.async_will_remove_from_hass()
    assert coordinator.active_fields_by_channel == {
        1: _STANDARD_DEFAULT_CH1,
        2: {FIELD_OUTPUT_ENABLED},
        3: {FIELD_OUTPUT_ENABLED},
    }


async def test_button_entity(hass: HomeAssistant) -> None:
    entry, coordinator = _setup_coordinator(hass, "test_button_entry")

    added: list[button.ScpiPsuResetButton] = await _collect_entities(button, hass, entry)
    assert len(added) == 1

    btn = added[0]
    with patch.object(coordinator, "async_reset_errors", new_callable=AsyncMock) as mock_reset:
        await btn.async_press()
        mock_reset.assert_awaited_once()


async def test_number_entities(hass: HomeAssistant) -> None:
    entry, coordinator = _setup_coordinator(
        hass,
        "test_number_entry",
        ScpiPsuData(
            voltage_setpoint=5.0,
            current_setpoint=2.0,
            voltage_limit=30.0,
            current_limit=5.0,
        ),
    )

    added: list[number.ScpiPsuNumber] = await _collect_entities(number, hass, entry)
    assert len(added) == 4

    num_map = {ent.entity_description.key: ent for ent in added}
    assert num_map["voltage_setpoint"].native_value == 5.0
    assert num_map["current_setpoint"].native_value == 2.0
    assert num_map["current_setpoint"].native_step == 0.001
    assert num_map["overcurrent_limit"].native_step == 0.001
    assert num_map["voltage_setpoint"].native_max_value == 60.0

    with patch.object(coordinator, "async_set_voltage", new_callable=AsyncMock) as mock_v:
        await num_map["voltage_setpoint"].async_set_native_value(12.0)
        mock_v.assert_awaited_once_with(12.0)

    coordinator.data = ScpiPsuData(
        voltage_setpoint=5.0,
        current_setpoint=2.0,
        voltage_limit=None,
        current_limit=None,
    )
    partial_added: list[number.ScpiPsuNumber] = await _collect_entities(number, hass, entry)
    assert len(partial_added) == 2
    assert {e.entity_description.key for e in partial_added} == {
        "voltage_setpoint",
        "current_setpoint",
    }


async def test_number_entities_discovered_after_initial_failed_read(hass: HomeAssistant) -> None:
    entry, coordinator = _setup_coordinator(
        hass,
        "test_number_discovery_entry",
        ScpiPsuData(voltage_setpoint=5.0, current_setpoint=2.0),
    )

    added: list[number.ScpiPsuNumber] = await _collect_entities(number, hass, entry)
    assert {entity.entity_description.key for entity in added} == {
        "voltage_setpoint",
        "current_setpoint",
    }

    coordinator.data.voltage_limit = 30.0
    coordinator.async_set_updated_data(coordinator.data)
    assert [entity.entity_description.key for entity in added].count("overvoltage_limit") == 1
    assert "overcurrent_limit" not in {entity.entity_description.key for entity in added}

    coordinator.data.current_limit = 5.0
    coordinator.async_set_updated_data(coordinator.data)
    coordinator.async_set_updated_data(coordinator.data)
    assert {entity.entity_description.key for entity in added} == {
        "voltage_setpoint",
        "current_setpoint",
        "overvoltage_limit",
        "overcurrent_limit",
    }
    assert len(added) == 4


def test_master_output_requires_all_channels_to_be_known_for_off() -> None:
    data = ScpiPsuData(
        channel_count=2, channels={1: ChannelTelemetry(channel=1, output_enabled=False)}
    )
    assert data.all_outputs_enabled is None
    data.channels[2] = ChannelTelemetry(channel=2, output_enabled=True)
    assert data.all_outputs_enabled is True
    data.channels[2].output_enabled = False
    assert data.all_outputs_enabled is False


async def test_multichannel_sensor_binary_sensor_and_number_entities(
    hass: HomeAssistant,
) -> None:
    from custom_components.scpi_psu.scpi_psu_client.models import PsuIdentity

    entry, coordinator = _setup_coordinator(
        hass,
        "test_multi_ch_entry",
        ScpiPsuData(
            connected=True,
            responding=True,
            channel_count=2,
            channels={
                1: ChannelTelemetry(
                    channel=1,
                    voltage=5.0,
                    current=1.0,
                    power=5.0,
                    status_text="Active",
                    ovp_tripped=False,
                    ocp_tripped=False,
                    voltage_setpoint=5.0,
                    current_setpoint=1.0,
                    voltage_limit=10.0,
                    current_limit=2.0,
                ),
                2: ChannelTelemetry(
                    channel=2,
                    voltage=12.0,
                    current=0.5,
                    power=6.0,
                    status_text="Active",
                    ovp_tripped=True,
                    ocp_tripped=False,
                    voltage_setpoint=12.0,
                    current_setpoint=0.5,
                    voltage_limit=20.0,
                    current_limit=1.5,
                ),
            },
        ),
    )
    coordinator.client.identity = PsuIdentity(
        manufacturer="Rigol",
        model="DP832",
        serial_number="123",
        firmware="1.0",
        raw_idn="Rigol,DP832,123,1.0",
        profile_key="standard",
        hw_max_voltage=30.0,
        hw_max_current=3.0,
        channels=2,
    )

    sensors: list[sensor.ScpiPsuSensor] = await _collect_entities(sensor, hass, entry)
    assert len(sensors) == 9  # 4 per-channel * 2 + 1 error_register
    ch2_voltage = next(
        s for s in sensors if s.entity_description.key == "voltage" and s.channel == 2
    )
    assert ch2_voltage.native_value == 12.0
    assert ch2_voltage.unique_id == "test_multi_ch_entry_ch2_voltage"

    bin_sensors: list[binary_sensor.ScpiPsuBinarySensor] = await _collect_entities(
        binary_sensor, hass, entry
    )
    assert len(bin_sensors) == 5  # 2 per-channel (ovp, ocp) * 2 + 1 connected
    ch2_ovp = next(
        b for b in bin_sensors if b.entity_description.key == "ovp_tripped" and b.channel == 2
    )
    assert ch2_ovp.is_on is True
    assert ch2_ovp.unique_id == "test_multi_ch_entry_ch2_ovp_tripped"

    numbers: list[number.ScpiPsuNumber] = await _collect_entities(number, hass, entry)
    assert len(numbers) == 8  # 4 per-channel * 2
    ch2_v_set = next(
        n for n in numbers if n.entity_description.key == "voltage_setpoint" and n.channel == 2
    )
    assert ch2_v_set.native_value == 12.0
    assert ch2_v_set.unique_id == "test_multi_ch_entry_ch2_voltage_setpoint"

    with patch.object(coordinator, "async_set_voltage", new_callable=AsyncMock) as mock_v:
        await ch2_v_set.async_set_native_value(15.0)
        mock_v.assert_awaited_once_with(15.0, channel=2)
