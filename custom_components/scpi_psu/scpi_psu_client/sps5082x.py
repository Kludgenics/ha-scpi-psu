"""Named SPS5082X registers from the SPS5000X programming guide."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Register:
    command: str
    choices: tuple[str, ...] = ()
    channel: bool = True
    indexed: bool = False
    readonly: bool = False


ON_OFF = ("ON", "OFF", "1", "0")
CONTROL = ("LOCAL", "EXT_V", "EXT_R", "EXT_R_MAX")
SLOPES = {
    f"{quantity}_{direction}_slope": f"{prefix}:{direction.upper()}:SLOP"
    for quantity, prefix in (("voltage", "VOLT"), ("current", "CURR"))
    for direction in ("rise", "fall")
}
REGISTERS = {
    "ocp_enabled": Register("SYSTEM:OCP:STATE", ON_OFF),
    "voltage_response": Register("VOLT:RESP:MODE", ("FAST", "SLOPE")),
    "current_response": Register("CURR:RESP:MODE", ("FAST", "SLOPE")),
    "voltage_control": Register("CTRL:VOLT:MODE", CONTROL),
    "current_control": Register("CTRL:CURR:MODE", CONTROL),
    "load_control": Register("CTRL:LOAD:MODE", ON_OFF),
    "on_delay": Register("OUTP:ON:DEL"),
    "off_delay": Register("OUTP:OFF:DEL"),
    "channel_enabled": Register("OUTP:SET:ON:STAT", ON_OFF),
    "local_output": Register("OUTP:LOCAL:EN", ON_OFF),
    "resistance": Register("INIT:RESI"),
    "priority": Register("PRIO", ("CV", "CC")),
    "averaging": Register("SYSTEM:MEASURE:AVERAGE", ("LOW", "MIDDLE", "HIGH"), channel=False),
    "key_sound": Register("MENU:SOUN:KEY", ON_OFF, channel=False),
    "alarm_sound": Register("MENU:SOUN:ALAR", ON_OFF, channel=False),
    "list_enabled": Register("LIST", ON_OFF),
    "list_steps": Register("LIST:STEP"),
    "list_cycles": Register("LIST:CYCL"),
    "role": Register(
        "SYSTEM:DEVICE:ROLE",
        ("M_INDEPEN", "M_PAREL_1", "M_PAREL_2", "M_SERIES", "S_PAREL", "S_SERIES"),
    ),
    "slave_version": Register("SYSTEM:SLAVE:VERSION", readonly=True),
    **{name: Register(cmd) for name, cmd in SLOPES.items()},
    **{
        f"list_{name}": Register(f"LIST:{cmd}", indexed=True)
        for name, cmd in {
            "voltage": "VOLT",
            "current": "CURR",
            "width": "WID",
            "delay": "DELA",
            **SLOPES,
        }.items()
    },
    **{
        name: Register(cmd, channel=False, readonly=True)
        for name, cmd in {
            "lan_link": "LAN:LINK",
            "dhcp": "DHCP",
            "ip": "LAN:IPADDRESS",
            "mask": "LAN:SMASK",
            "gateway": "LAN:GATEWAY",
            "mac": "LAN:MAC",
            "gpib_address": "GPIB:ADDRESS",
        }.items()
    },
}


def commands(name: str, step: int | None, value: str | None) -> tuple[str | None, str]:
    """Format one setting and its readback without accepting arbitrary SCPI."""
    reg = REGISTERS.get(name)
    if reg is None or reg.indexed != (step is not None):
        raise ValueError("Supply a step only for indexed list settings")
    args = " CH1" if reg.channel else ""
    if step is not None:
        if type(step) is not int or step < 1:
            raise ValueError("List steps start at 1")
        args += f",{step}"
    query = f"{reg.command}?{args}"
    if value is None:
        return None, query
    if reg.readonly:
        raise ValueError("Read-only diagnostic")
    token = value.strip().upper()
    if reg.choices:
        if token not in reg.choices:
            raise ValueError(f"Choose from {reg.choices}")
    else:
        if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,6})?", token):
            raise ValueError("Expected a nonnegative decimal")
        if name in ("list_steps", "list_cycles") and (
            "." in token or (name == "list_steps" and not int(token))
        ):
            raise ValueError("Invalid list count")
        limit = {"list_voltage": 80, "list_current": 30}.get(name)
        if limit is not None and Decimal(token) > limit:
            raise ValueError("Outside SPS5082X output ratings")
    return f"{reg.command}{args}{',' if args else ' '}{token}", query
