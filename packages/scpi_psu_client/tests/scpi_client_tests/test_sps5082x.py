"""Regression tests for SPS5082X-specific settings."""

import pytest
from scpi_psu_client import ScpiPsuClient
from scpi_psu_client.sps5082x import commands

from .serial_responder import mock_serial_responder

IDN = "Siglent Technologies,SPS5082X,TEST,3.1.1.9R2"


@pytest.mark.parametrize(
    ("name", "step", "value"),
    [
        ("list_voltage", 1, "81"),
        ("list_current", 1, "30.01"),
        ("list_current", None, "1"),
        ("list_width", 0, "3"),
        ("list_steps", None, "0"),
        ("list_cycles", None, "2.1"),
        ("priority", None, "CV;OUTP ON"),
        ("on_delay", None, "1\nOUTP ON"),
        ("mac", None, "0"),
        ("missing", None, None),
        ("priority", 1, None),
    ],
)
def test_invalid_setting(name: str, step: int | None, value: str | None) -> None:
    with pytest.raises(ValueError):
        commands(name, step, value)


def test_commands() -> None:
    assert commands("list_voltage", 3, "5.25") == ("LIST:VOLT CH1,3,5.25", "LIST:VOLT? CH1,3")
    assert commands("averaging", None, "high") == (
        "SYSTEM:MEASURE:AVERAGE HIGH",
        "SYSTEM:MEASURE:AVERAGE?",
    )
    assert commands("priority", None, "cv") == ("PRIO CH1,CV", "PRIO? CH1")
    assert commands("ocp_enabled", None, None) == (None, "SYSTEM:OCP:STATE? CH1")
    assert commands("list_voltage_rise_slope", 2, None) == (None, "LIST:VOLT:RISE:SLOP? CH1,2")


async def test_settings_and_errors() -> None:
    client = ScpiPsuClient(
        "socket://localhost:5025", initial_idn=IDN, write_delay=0, command_delay=0
    )
    responses: dict[str, str | None] = {
        "*IDN?": IDN,
        "OUTP?": "0",
        "PRIO CH1,CV": None,
        "PRIO? CH1": "CV",
        "SYST:ERR?": "-113,Undefined header,MEAS:POW?",
        "LIST:CYCL? CH1": None,
    }
    with mock_serial_responder(responses.__getitem__):
        assert await client.sps_setting("priority") == "CV"
        assert await client.sps_setting("priority", value="CV") == "CV"
        assert await client.get_system_error() == responses["SYST:ERR?"]
        responses["OUTP?"] = "1"
        with pytest.raises(ValueError, match="output off"):
            await client.sps_setting("priority", value="CC")
        responses["*IDN?"] = IDN.replace("TEST", "OTHER")
        with pytest.raises(ValueError, match="identity"):
            await client.sps_setting("priority", value="CC")
        with pytest.raises(ConnectionError):
            await client.sps_setting("list_cycles")
        await client.close()
    other = ScpiPsuClient("socket://localhost:5025", initial_idn="Siglent,SPD3303X,TEST,1")
    with pytest.raises(ValueError, match="profile"):
        await other.sps_setting("priority")
