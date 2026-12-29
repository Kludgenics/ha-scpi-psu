"""Async SCPI client using serialx transport."""

from __future__ import annotations

import asyncio
import logging
import math
import re
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from typing import Any

from serialx import Parity, SerialException, StopBits, open_serial_connection

from . import sps5082x
from .dialects import PROFILES, ScpiProfile, parse_output_state
from .models import (
    DEFAULT_BAUDRATE,
    PROFILE_SPS5082X,
    PROFILE_STANDARD,
    PsuIdentity,
    TelemetrySnapshot,
    parse_idn,
    parse_strict_float,
)
from .query_planner import (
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
    QueryPlanner,
    compound_command,
    split_compound_response,
)

_LOGGER = logging.getLogger(__name__)
MAX_RESPONSE_BYTES = 1024


class _MalformedCompoundReply(Exception):
    """A compound reply cannot be assigned to its component queries."""


class ScpiPsuClient:
    """Serialized async client for SCPI programmable power supplies."""

    def __init__(
        self,
        serial_url: str,
        baudrate: int = DEFAULT_BAUDRATE,
        initial_idn: str | None = None,
        profile_key: str | None = None,
        command_delay: float = 0.10,
        write_delay: float = 0.15,
        read_timeout: float = 1.8,
    ) -> None:
        self.serial_url = serial_url
        self.baudrate = baudrate
        self.identity: PsuIdentity = parse_idn(initial_idn)
        self.configured_profile: str | None = profile_key
        self.command_delay = command_delay
        self.write_delay = write_delay
        self.read_timeout = read_timeout
        self._compound_queries_enabled = True
        self._needs_resynchronization = False
        self._pending_identity_replies = 0
        self._lock = asyncio.Lock()
        self._reader: asyncio.StreamReader | None = None
        self._writer: Any = None

    @property
    def is_connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    @property
    def profile(self) -> ScpiProfile:
        if self.configured_profile and self.configured_profile in PROFILES:
            return PROFILES[self.configured_profile]
        return PROFILES.get(self.identity.profile_key, PROFILES[PROFILE_STANDARD])

    @property
    def planner(self) -> QueryPlanner:
        return QueryPlanner(
            self.profile, self.identity.has_dmm, compound_queries=self._compound_queries_enabled
        )

    def default_fields_by_channel(self) -> dict[int, set[str]]:
        """Return the default telemetry fields to poll for each hardware channel."""
        prof = self.profile
        ch1_fields = {
            FIELD_VOLTAGE,
            FIELD_CURRENT,
            FIELD_POWER,
            FIELD_OUTPUT_ENABLED,
            FIELD_STATUS_TEXT,
        }
        if prof.reports_status_in_telemetry:
            ch1_fields.add(FIELD_FAULT_ALARM)
        if prof.supports_ovp:
            ch1_fields.add(FIELD_OVP_TRIPPED)
        if prof.supports_ocp:
            ch1_fields.add(FIELD_OCP_TRIPPED)
        if prof.supports_opp:
            ch1_fields.add(FIELD_OPP_TRIPPED)
        if self.identity.has_dmm:
            ch1_fields.add(FIELD_DMM)
        result: dict[int, set[str]] = {1: ch1_fields}
        for ch in range(2, self.identity.channels + 1):
            result[ch] = {FIELD_OUTPUT_ENABLED}
        return result

    async def connect(self) -> None:
        async with self._lock:
            await self._ensure_connected_unlocked()

    async def close(self) -> None:
        async with self._lock:
            await self._close_transport_unlocked()
            self._needs_resynchronization = False
            self._pending_identity_replies = 0

    async def _close_transport_unlocked(self) -> None:
        if self._writer is not None:
            try:
                self._writer.close()
                await asyncio.wait_for(self._writer.wait_closed(), timeout=1.5)
            except (OSError, SerialException, TimeoutError) as err:
                _LOGGER.debug("Error while closing transport: %s", type(err).__name__)
            self._writer = None
            self._reader = None

    def _flush_rx_unlocked(self) -> None:
        """Purge unread characters from transport and StreamReader internal buffer."""
        if self._writer is not None:
            transport = getattr(self._writer, "transport", None)
            if transport is not None:
                # serialx BaseSerialTransport / PosixSerialTransport
                serial_obj = getattr(transport, "serial", None) or getattr(
                    transport, "_serial", None
                )
                if serial_obj is not None:
                    reset_fn = getattr(serial_obj, "reset_read_buffer", None) or getattr(
                        serial_obj, "reset_input_buffer", None
                    )
                    if callable(reset_fn):
                        # serialx SocketSerial._socket_timeout raises AssertionError when _socket is None
                        with suppress(OSError, SerialException, AssertionError):
                            reset_fn()

        if self._reader is not None:
            buf = getattr(self._reader, "_buffer", None)
            if buf is not None and hasattr(buf, "clear"):
                buf.clear()

    async def _ensure_connected_unlocked(self) -> bool:
        if self.is_connected:
            return True

        await self._close_transport_unlocked()
        try:
            self._reader, self._writer = await asyncio.wait_for(
                open_serial_connection(
                    url=self.serial_url,
                    baudrate=self.baudrate,
                    bytesize=8,
                    parity=Parity.NONE,
                    stopbits=StopBits.ONE,
                    xonxoff=False,
                    rtscts=False,
                    dsrdtr=False,
                ),
                timeout=3.5,
            )
            _LOGGER.info("Connected to SCPI PSU")
            if self.write_delay > 0:
                await asyncio.sleep(self.write_delay)
            self._flush_rx_unlocked()
            if self._needs_resynchronization:
                if not await self._resynchronize_unlocked():
                    await self._close_transport_unlocked()
                    return False
                self._needs_resynchronization = False
            return await self._select_channel_unlocked(1, ensure_connected=False)
        except asyncio.CancelledError:
            await self._close_transport_unlocked()
            raise
        except (OSError, SerialException, TimeoutError, ValueError) as err:
            _LOGGER.debug("serialx connection failed: %s", type(err).__name__)
            await self._close_transport_unlocked()
            return False

    @staticmethod
    def _is_structured_identity(line: str) -> bool:
        parts = line.split(",")
        return len(parts) == 4 and any(c.isalpha() for c in parts[0])

    def _is_identity_reply(self, line: str) -> bool:
        if self.identity.is_valid:
            return line == self.identity.raw_idn.strip()
        return self._is_structured_identity(line)

    async def _invalidate_session_unlocked(self) -> None:
        self._needs_resynchronization = True
        await self._close_transport_unlocked()

    async def _resynchronize_unlocked(self) -> bool:
        """Drain through every outstanding identity reply before reusing the serial link.

        SCPI replies must remain ordered and this client must be the only controller.
        A lost identity reply leaves recovery incomplete rather than admitting an
        older marker as the boundary for a newer exchange.
        """
        assert self._writer is not None
        assert self._reader is not None
        try:
            async with asyncio.timeout(3.5):
                self._pending_identity_replies += 1
                self._writer.write(b"*IDN?\n")
                await self._writer.drain()
                for _ in range(32):
                    raw = await self._reader.readline()
                    if len(raw) > MAX_RESPONSE_BYTES:
                        return False
                    if not raw:
                        return False
                    line = raw.decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue
                    if self._is_identity_reply(line):
                        self._pending_identity_replies -= 1
                        if self._pending_identity_replies == 0:
                            return True
        except (OSError, SerialException, TimeoutError, ValueError):
            return False
        return False

    async def query(self, cmd: str, expect_reply: bool = True) -> str | None:
        """Send an SCPI query and return response line."""
        async with self._lock:
            return await self._query_unlocked(cmd, expect_reply=expect_reply)

    async def _query_unlocked(self, cmd: str, expect_reply: bool = True) -> str | None:
        if not await self._ensure_connected_unlocked():
            return None

        return await self._exchange_unlocked(cmd, expect_reply)

    async def _exchange_unlocked(self, cmd: str, expect_reply: bool = True) -> str | None:
        payload = (cmd.strip() + "\n").encode("ascii", errors="ignore")

        identity_query = expect_reply and cmd.strip().upper() == "*IDN?"
        try:
            assert self._writer is not None
            assert self._reader is not None
            if identity_query:
                self._pending_identity_replies += 1
            self._writer.write(payload)
            await asyncio.wait_for(self._writer.drain(), timeout=1.5)
            if not expect_reply:
                if self.write_delay > 0:
                    await asyncio.sleep(self.write_delay)
                return ""

            raw_line = b""
            async with asyncio.timeout(self.read_timeout):
                for _ in range(16):
                    raw = await self._reader.readline()
                    if not raw or len(raw) > MAX_RESPONSE_BYTES:
                        await self._invalidate_session_unlocked()
                        return None
                    if raw.strip():
                        raw_line = raw
                        break
                else:
                    await self._invalidate_session_unlocked()
                    return None

            line = raw_line.decode("utf-8", errors="ignore").strip()
            if identity_query:
                if not self._is_structured_identity(line):
                    await self._invalidate_session_unlocked()
                    return None
                self._pending_identity_replies -= 1
            if self.command_delay > 0:
                await asyncio.sleep(self.command_delay)
            return line

        except TimeoutError:
            _LOGGER.debug("SCPI timeout waiting for reply to '%s'", cmd)
            await self._invalidate_session_unlocked()
            return None
        except asyncio.CancelledError:
            await self._invalidate_session_unlocked()
            raise
        except (OSError, SerialException, ValueError) as err:
            _LOGGER.warning("serialx transport error on '%s': %s", cmd, type(err).__name__)
            await self._invalidate_session_unlocked()
            return None

    async def _query_compound_unlocked(self, cmd: str, count: int) -> str | None:
        raw = await self._query_unlocked(cmd)
        if not self.is_connected:
            self._compound_queries_enabled = False
            return None
        if split_compound_response(raw, count) is None:
            await self._disable_compound_queries_unlocked()
            raise _MalformedCompoundReply
        return raw

    async def _select_channel_unlocked(
        self, channel: int, *, ensure_connected: bool = True
    ) -> bool:
        if self.identity.channels <= 1:
            return True
        cmd = self.profile.format_select_channel(channel)
        res = (
            await self._query_unlocked(cmd, expect_reply=False)
            if ensure_connected
            else await self._exchange_unlocked(cmd, expect_reply=False)
        )
        return res is not None

    @asynccontextmanager
    async def _restore_primary_channel_unlocked(self, restore: bool = True) -> AsyncGenerator[None]:
        try:
            yield
        finally:
            if restore and self.is_connected:
                await self._select_channel_unlocked(1)

    async def probe_identity(self) -> PsuIdentity:
        async with self._lock:
            raw_idn = await self._query_unlocked("*IDN?")
            candidate = parse_idn(raw_idn)
            if candidate.is_valid or not self.identity.is_valid:
                self.identity = candidate
            if self.is_connected:
                await self._select_channel_unlocked(1)
            return self.identity

    async def select_channel(self, channel: int) -> bool:
        cmd = self.profile.format_select_channel(channel)
        async with self._lock:
            return await self._query_unlocked(cmd, expect_reply=False) is not None

    async def _poll_channel_unlocked(
        self,
        channel: int = 1,
        needed_fields: set[str] | None = None,
    ) -> TelemetrySnapshot | None:
        fields = (
            needed_fields
            if needed_fields is not None
            else self.default_fields_by_channel().get(channel, {FIELD_OUTPUT_ENABLED})
        )
        if not fields:
            return None

        results: dict[str, Any] = {}
        for _ in range(2):
            plan = self.planner.plan_queries(fields, channel=channel)
            if not plan:
                return None

            if not await self._select_channel_unlocked(channel):
                return None

            results = {}
            try:
                for desc in plan:
                    raw = (
                        await self._query_compound_unlocked(desc.command, desc.component_count)
                        if desc.component_count > 1
                        else await self._query_unlocked(desc.command)
                    )
                    if not self.is_connected:
                        return None
                    if desc.parser:
                        results.update(desc.parser(raw))
                break
            except _MalformedCompoundReply:
                results = {}

        if not results:
            return None

        outp = results.get(FIELD_OUTPUT_ENABLED)

        raw_v = results.get(FIELD_VOLTAGE)
        raw_i = results.get(FIELD_CURRENT)
        raw_p = results.get(FIELD_POWER)

        if FIELD_VOLTAGE in fields and raw_v is None:
            return None
        if FIELD_CURRENT in fields and raw_i is None:
            return None

        val_v = float(raw_v) if raw_v is not None else None
        val_i = float(raw_i) if raw_i is not None else None
        if raw_p is not None:
            val_p: float | None = float(raw_p)
        elif val_v is not None and val_i is not None:
            val_p = round(val_v * val_i, 3)
        else:
            val_p = None

        status = results.get(FIELD_STATUS_TEXT)

        return TelemetrySnapshot(
            voltage=val_v,
            current=val_i,
            power=val_p,
            output_enabled=outp,
            status_text=str(status) if status is not None else None,
            fault_alarm=results.get(FIELD_FAULT_ALARM),
            ovp_tripped=results.get(FIELD_OVP_TRIPPED),
            ocp_tripped=results.get(FIELD_OCP_TRIPPED),
            opp_tripped=results.get(FIELD_OPP_TRIPPED),
            dmm_reading=results.get(FIELD_DMM),
            channel=channel,
        )

    async def poll_telemetry(
        self,
        channel: int = 1,
        needed_fields: set[str] | None = None,
    ) -> TelemetrySnapshot | None:
        async with self._lock, self._restore_primary_channel_unlocked(restore=channel != 1):
            return await self._poll_channel_unlocked(channel=channel, needed_fields=needed_fields)

    async def _get_output_unlocked(self, channel: int = 1) -> bool | None:
        if self.identity.channels > 1:
            if channel == 1 and not await self._select_channel_unlocked(1):
                return None
            cmd = self.profile.format_get_output(channel)
            parsed = parse_output_state(await self._query_unlocked(cmd))
            if parsed is not None:
                return parsed
            if not self.is_connected:
                return None
            if channel > 1:
                if not await self._select_channel_unlocked(channel):
                    return None
                async with self._restore_primary_channel_unlocked():
                    return parse_output_state(
                        await self._query_unlocked(self.profile.format_get_output(1))
                    )
        return parse_output_state(await self._query_unlocked(self.profile.format_get_output(1)))

    async def poll_all_channels(
        self,
        needed_fields_by_channel: dict[int, set[str]] | None = None,
    ) -> dict[int, TelemetrySnapshot] | None:
        """Poll telemetry across all configured channels."""
        total_ch = max(1, self.identity.channels)
        field_map = (
            needed_fields_by_channel
            if needed_fields_by_channel is not None
            else self.default_fields_by_channel()
        )
        results: dict[int, TelemetrySnapshot] = {}
        async with self._lock, self._restore_primary_channel_unlocked():
            for ch in range(1, total_ch + 1):
                ch_fields = field_map.get(ch)
                if not ch_fields:
                    continue
                snap = await self._poll_channel_unlocked(channel=ch, needed_fields=ch_fields)
                if snap is None:
                    if ch == 1 or not self.is_connected:
                        return None
                    continue
                results[ch] = snap
        return results if results else None

    async def _set_and_verify_float(
        self, set_cmd: str, get_cmd: str, fallback: float, channel: int | None = None
    ) -> float:
        if not math.isfinite(fallback) or fallback < 0 or len(set_cmd) > 64:
            raise ValueError("Setpoint must be finite and nonnegative")
        restore = channel is not None and channel != 1
        async with self._lock, self._restore_primary_channel_unlocked(restore=restore):
            if channel is not None and self.identity.channels > 1:
                await self._select_channel_unlocked(channel)
            await self._write_unlocked(set_cmd)
            readback = parse_strict_float(await self._query_unlocked(get_cmd))
            return readback if readback is not None else fallback

    async def _write_unlocked(self, cmd: str) -> None:
        if await self._query_unlocked(cmd, expect_reply=False) is None:
            raise ConnectionError(f"Failed to send SCPI command {cmd!r}")

    async def _write_channel_select_unlocked(self, channel: int) -> None:
        if self.identity.channels > 1:
            await self._write_unlocked(self.profile.format_select_channel(channel))

    async def get_output(self, channel: int = 1) -> bool | None:
        async with self._lock:
            return await self._get_output_unlocked(channel=channel)

    async def set_output(self, enabled: bool, channel: int = 1) -> bool:
        async with self._lock:
            if channel == 1:
                await self._write_channel_select_unlocked(1)
            cmd = self.profile.format_set_output(enabled, channel)
            await self._write_unlocked(cmd)
            parsed = await self._get_output_unlocked(channel=channel)
            return parsed if parsed is not None else enabled

    async def set_all_outputs(self, enabled: bool) -> bool:
        """Set all outputs on a multi-channel power supply."""
        async with self._lock:
            await self._write_channel_select_unlocked(1)
            cmd = self.profile.format_set_all_outputs(enabled)
            await self._write_unlocked(cmd)
            for ch in range(1, self.identity.channels + 1):
                ch_cmd = self.profile.format_set_output(enabled, ch)
                await self._write_unlocked(ch_cmd)
            return enabled

    async def set_voltage(self, value: float, channel: int | None = None) -> float:
        return await self._set_and_verify_float(
            self.profile.format_set_voltage(value),
            self.profile.cmd_get_voltage_setpoint,
            value,
            channel=channel,
        )

    async def set_current(self, value: float, channel: int | None = None) -> float:
        return await self._set_and_verify_float(
            self.profile.format_set_current(value),
            self.profile.cmd_get_current_setpoint,
            value,
            channel=channel,
        )

    async def set_voltage_limit(self, value: float, channel: int | None = None) -> float:
        return await self._set_and_verify_float(
            self.profile.format_set_voltage_limit(value),
            self.profile.cmd_get_voltage_limit,
            value,
            channel=channel,
        )

    async def set_current_limit(self, value: float, channel: int | None = None) -> float:
        return await self._set_and_verify_float(
            self.profile.format_set_current_limit(value),
            self.profile.cmd_get_current_limit,
            value,
            channel=channel,
        )

    async def get_system_error(self) -> str | None:
        async with self._lock:
            err = await self._query_unlocked("SYST:ERR?")
            if err is None:
                return None
            # Siglent can append the offending header as a third field.
            if (
                self.profile.key == PROFILE_SPS5082X
                and re.fullmatch(r"[+-]?\d+,[^,\r\n]+,[^\r\n]+", err)
                and len(err) <= 255
            ):
                return err
            if len(err) <= 255 and re.fullmatch(
                r'(?:[+-]?\d+\s*,\s*(?:"[^"\r\n]*"|[^,\r\n]+)|0[xX][0-9a-fA-F]+)', err
            ):
                return err
            _LOGGER.warning("Unexpected reply to SYST:ERR?; discarding unsynchronized session")
            await self._invalidate_session_unlocked()
            return None

    @staticmethod
    def _parse_bounded_float(raw: str | None, max_val: float) -> float | None:
        val = parse_strict_float(raw)
        return round(val, 3) if val is not None and 0.0 <= val <= max_val else None

    async def _query_float_group_unlocked(
        self, spec: list[tuple[str, str, float]]
    ) -> dict[str, float | None]:
        if (
            self._compound_queries_enabled
            and self.profile.supports_compound_queries
            and len(spec) > 1
        ):
            cmd = compound_command([c for _, c, _ in spec])
            try:
                raw = await self._query_compound_unlocked(cmd, len(spec))
            except _MalformedCompoundReply:
                if self.identity.channels > 1:
                    return dict.fromkeys(key for key, _, _ in spec)
            else:
                if raw is None:
                    return dict.fromkeys(key for key, _, _ in spec)
                parts = split_compound_response(raw, len(spec))
                assert parts is not None
                return {
                    key: self._parse_bounded_float(part, max_val)
                    for (key, _, max_val), part in zip(spec, parts, strict=True)
                }

        results: dict[str, float | None] = dict.fromkeys(key for key, _, _ in spec)
        for key, command, max_val in spec:
            results[key] = self._parse_bounded_float(await self._query_unlocked(command), max_val)
            if not self.is_connected:
                break
        return results

    async def _disable_compound_queries_unlocked(self) -> None:
        """Discard a possibly misframed session and use scalar queries from now on."""
        self._compound_queries_enabled = False
        await self._invalidate_session_unlocked()

    def _hardware_ceilings(self) -> tuple[float, float]:
        return (self.identity.hw_max_voltage * 1.15, self.identity.hw_max_current * 1.15)

    def _setpoint_spec(self) -> list[tuple[str, str, float]]:
        prof = self.profile
        max_v_hw, max_i_hw = self._hardware_ceilings()
        return [
            ("voltage_setpoint", prof.cmd_get_voltage_setpoint, max_v_hw),
            ("current_setpoint", prof.cmd_get_current_setpoint, max_i_hw),
        ]

    async def get_setpoints(self, channel: int | None = None) -> dict[str, float | None]:
        restore = channel is not None and channel != 1
        async with self._lock, self._restore_primary_channel_unlocked(restore=restore):
            if (
                channel is not None
                and self.identity.channels > 1
                and not await self._select_channel_unlocked(channel)
            ):
                return {"voltage_setpoint": None, "current_setpoint": None}
            return await self._query_float_group_unlocked(self._setpoint_spec())

    async def get_config_registers(self, channel: int | None = None) -> dict[str, float | None]:
        prof = self.profile
        max_v_hw, max_i_hw = self._hardware_ceilings()
        spec = [
            ("voltage_limit", prof.cmd_get_voltage_limit, max_v_hw),
            ("current_limit", prof.cmd_get_current_limit, max_i_hw),
            *self._setpoint_spec(),
        ]
        restore = channel is not None and channel != 1
        async with self._lock, self._restore_primary_channel_unlocked(restore=restore):
            if (
                channel is not None
                and self.identity.channels > 1
                and not await self._select_channel_unlocked(channel)
            ):
                return dict.fromkeys(key for key, _, _ in spec)
            return await self._query_float_group_unlocked(spec)

    async def clear_faults(self) -> None:
        async with self._lock:
            await self._write_unlocked("*CLS")

    async def sps_setting(
        self, name: str, *, step: int | None = None, value: str | None = None
    ) -> str:
        """Read or write one SPS5082X register under the transport lock."""
        write, query = sps5082x.commands(name, step, value)
        async with self._lock:
            if self.profile.key != PROFILE_SPS5082X:
                raise ValueError("Requires the SPS5082X auto-detected profile")
            if write:
                actual = parse_idn(await self._query_unlocked("*IDN?"))
                if (
                    actual.profile_key != PROFILE_SPS5082X
                    or actual.serial_number != self.identity.serial_number
                ):
                    raise ValueError("Instrument identity changed")
                if await self._get_output_unlocked() is not False:
                    raise ValueError("Turn output off before changing advanced settings")
                await self._write_unlocked(write)
            result = await self._query_unlocked(query)
            if result is None:
                raise ConnectionError(f"No readback for {name}")
            return result
