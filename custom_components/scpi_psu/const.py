"""Constants for the SCPI Programmable Power Supply integration."""

from hashlib import sha256
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .scpi_psu_client import DEFAULT_BAUDRATE, PROFILE_OWON, PROFILE_STANDARD

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

DOMAIN = "scpi_psu"


def serial_port_unique_id(serial_url: str) -> str:
    """Keep URI credentials out of Home Assistant's public unique IDs."""
    if any(char in serial_url for char in "?@#"):
        parts = urlsplit(serial_url)
        host = parts.netloc.rsplit("@", 1)[-1]
        query = urlencode(
            [
                (key, value)
                for key, value in parse_qsl(parts.query)
                if key.lower() not in {"key", "password", "noise_psk"}
            ]
        )
        identifier = urlunsplit((parts.scheme, host, parts.path, query, ""))
        return f"serialx_{sha256(identifier.encode()).hexdigest()}"
    return f"serialx_{serial_url}"


CONF_NAME = "name"
CONF_SERIAL_PORT = "serial_port"
CONF_BAUDRATE = "baudrate"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_MAX_VOLTAGE_CLAMP = "max_voltage_clamp"
CONF_MAX_CURRENT_CLAMP = "max_current_clamp"
CONF_PROFILE = "profile"
CONF_IDN = "idn"

DEFAULT_SCAN_INTERVAL = 2
FULL_POLL_INTERVAL = 30.0
FAILURES_BEFORE_UNRESPONSIVE = 2
FAILURES_BEFORE_DISCONNECT = 3

PROFILE_AUTO = "auto"

__all__ = [
    "CONF_BAUDRATE",
    "CONF_IDN",
    "CONF_MAX_CURRENT_CLAMP",
    "CONF_MAX_VOLTAGE_CLAMP",
    "CONF_NAME",
    "CONF_PROFILE",
    "CONF_SCAN_INTERVAL",
    "CONF_SERIAL_PORT",
    "DEFAULT_BAUDRATE",
    "DEFAULT_SCAN_INTERVAL",
    "DOMAIN",
    "FAILURES_BEFORE_DISCONNECT",
    "FAILURES_BEFORE_UNRESPONSIVE",
    "FULL_POLL_INTERVAL",
    "PROFILE_AUTO",
    "PROFILE_OWON",
    "PROFILE_STANDARD",
    "channel_identifier",
    "dmm_identifier",
    "merged_entry_config",
]


def merged_entry_config(entry: ConfigEntry) -> dict[str, Any]:
    """Return config entry data overlaid with user options."""
    return {**entry.data, **entry.options}


def channel_identifier(entry_id: str, channel: int) -> str:
    """Format child device identifier for a specific channel."""
    return f"{entry_id}_ch{channel}"


def dmm_identifier(entry_id: str) -> str:
    """Format child device identifier for the built-in multimeter."""
    return f"{entry_id}_dmm"
