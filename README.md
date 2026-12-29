# SCPI Programmable Power Supply for Home Assistant

[![HACS Validation](https://github.com/Kludgenics/ha-scpi-psu/actions/workflows/validate.yml/badge.svg)](https://github.com/Kludgenics/ha-scpi-psu/actions/workflows/validate.yml)
[![GitHub Release](https://img.shields.io/github/v/release/Kludgenics/ha-scpi-psu?style=flat-square)](https://github.com/Kludgenics/ha-scpi-psu/releases)
[![HACS Badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg?style=flat-square)](https://github.com/hacs/integration)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=flat-square)](LICENSE)

A local-polling Home Assistant **Device** integration for programmable SCPI bench power supplies. Compatible with standard **IEEE 488.2 / SCPI** test and measurement instruments as well as high-performance vendor dialects (such as **OWON**, **Abestop**, **Kiprim**, and **Multicomp Pro**).

<img src="https://raw.githubusercontent.com/Kludgenics/ha-scpi-psu/main/images/logo.png" alt="SCPI Power Supply" width="400px" />

Built natively on Home Assistant's **`serialx`** async serial engine (`open_serial_connection` + `usb` proxy handlers), supporting:
- **Local USB / UART serial adapters**: `/dev/ttyUSB0`, `/dev/serial/by-id/...`
- **Remote TCP / RFC2217 serial bridges** (e.g., MikroTik `/port remote-access`, `ser2net`): `socket://host:port`, `rfc2217://host:port`
- **ESPHome Serial Proxies**: `esphome://...`

`socket://` and `rfc2217://` connections do not provide encryption or authentication.
Anyone with access to the bridge may be able to change the power supply's output. Keep
these bridges on a trusted, firewalled network or use a secure tunnel.

---

## Supported Hardware & Dialects

The integration automatically detects the device profile from the IEEE 488.2 `*IDN?` string during setup:

- **Siglent SPS5082X** (auto-detect via `*IDN?`): One channel, 80 V, 30 A, 720 W maximum.
  Connect over LAN with `socket://<host>:5025` and leave the profile on Auto.
  The instrument needs separate queries and the full `MEAS:POWER?` spelling.
  Status shows CV or CC while enabled and standby while disabled.
- **Standard SCPI / IEEE 488.2** (`standard` profile):
  - **Brands**: Rigol, Siglent, Keysight / Agilent, Rohde & Schwarz, B&K Precision, Korad / Tenma (with SCPI bridge).
  - **Models**: Rigol `DP832`, `DP832A`, `DP831A`, `DP711`, `DP712`; Siglent `SPD3303X`, `SPD3303X-E`, `SPD1168X`, `SPD1305X`; Keysight `E36311A`, `E36103B`, `E36105B`; Rohde & Schwarz `HMP4040`, `HMP2020`, etc.
  - **Protocol Features**: Standard IEEE 488.2 queries (`MEAS:VOLT?`, `MEAS:CURR?`, `MEAS:POW?`, `VOLT:PROT`, `CURR:PROT`, `INST:NSEL`).
- **OWON & Rebrands** (`owon` profile):
  - **Brands**: OWON, and rebadges / clones (Abestop, Kiprim, Multicomp Pro).
  - **Models**: `SPE` series (`SPE3103`, `SPE6103`, `SPE6053`), `SPM` series with integrated DMM (`SPM3103`, `SPM6103`), multi-channel `ODP` series (`ODP6062`), `P4000` series (`P4603`), and clones (`AT6301`, `AT6302`, `DC310`, `DC605`, `MP7200xx`).
  - **Protocol Features**: Single-transaction composite telemetry query (`MEAS:ALL:INFO?`), hardware OVP/OCP/over-temperature trip flags, integrated DMM readback (`:READ?` on SPM series), and output state reporting.

---

## Device Feature Support Matrix

| Manufacturer / Series | Example Models | Dialect Profile | Channels | Composite Telemetry (`MEAS:ALL:INFO?`) | Output Toggle (`OUTP`) | V / I Setpoints (`VOLT` / `CURR`) | OVP / OCP Protection Limits | Hardware Trip Flags | Multimeter / DMM | Sub-Device Hierarchy |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Rigol** | DP832, DP832A, DP831A, DP711 | `standard` | 1–3 | — (discrete) | ✅ | ✅ | ✅ (`VOLT:PROT`) | — | — | Chassis + Channels 1..N |
| **Siglent** | SPS5082X | `sps5082x` (auto) | 1 | — (discrete) | ✅ | ✅ | ✅ (`VOLT:PROT`) | — | — | Single channel |
| **Siglent** | SPD3303X, SPD1168X, SPD1305X | `standard` | 1–3 | — (discrete) | ✅ | ✅ | ✅ (`VOLT:PROT`) | — | — | Chassis + Channels 1..N |
| **Keysight / Agilent** | E36311A, E36103B, E36105B | `standard` | 1–3 | — (discrete) | ✅ | ✅ | ✅ (`VOLT:PROT`) | — | ✅ (`MEAS:VOLT:DC?`) | Chassis + Channels 1..N |
| **Rohde & Schwarz** | HMP4040, HMP2020 | `standard` | 2–4 | — (discrete) | ✅ | ✅ | ✅ (`VOLT:PROT`) | — | — | Chassis + Channels 1..N |
| **Generic SCPI** | Any IEEE 488.2 supply | `standard` | 1+ | — (discrete) | ✅ | ✅ | ✅ (if supported) | — | — | Conditional |
| **OWON Single-Ch & Rebrands** | SPE6103, SPE3103, P4603, AT6301, DC310 | `owon` | 1 | ✅ | ✅ | ✅ | ✅ (`VOLT:LIM`) | ✅ | — | Chassis (flat) |
| **OWON SPM (with DMM)** | SPM6103, SPM3103 | `owon` | 1 | ✅ | ✅ | ✅ | ✅ (`VOLT:LIM`) | ✅ | ✅ (`:READ?`) | Chassis + DMM Sub-Device |
| **OWON Multi-Channel** | ODP6062, ODP3033 | `owon` | 2–3 | ✅ | ✅ | ✅ | ✅ (`VOLT:LIM`) | ✅ | — | Chassis + Channels 1..N |

> [!NOTE]
> **Sub-Device Hierarchy**: Single-channel supplies without an integrated multimeter remain flat on the parent device to preserve existing entity IDs and dashboard configurations. Multi-channel supplies and DMM units use Home Assistant's `ChildDeviceInfo` to cleanly organize channels (`Channel 1..N`) and multimeter telemetry under the chassis device.

---

## Features

- **First-Class Device Integration (`"integration_type": "device"`)**:
  - Automatically queries `*IDN?` during setup to identify **Manufacturer**, **Model**, **Serial Number**, and **Firmware Version**.
  - Default device name is `<Manufacturer> <Model>` (e.g., `Rigol DP832` or `Abestop AT6301`) unless overridden during setup.
- **Dual Dialect Profiles**:
  - **OWON Profile**: Uses composite telemetry (`MEAS:ALL:INFO?`) returning voltage, current, power, OVP/OCP/over-temperature flags, and operating modes in a single transaction.
  - **Standard SCPI Profile**: Standard IEEE 488.2 queries (`MEAS:VOLT?`, `MEAS:CURR?`, `MEAS:POW?`, `VOLT:PROT`, `CURR:PROT`).
- **Hardware Safety Clamps**:
  - Optional **Safety Max Voltage Clamp** and **Safety Max Current Clamp** in Config and Options flows.
  - Hard enforced in the Home Assistant UI (`NumberEntity.native_max_value`) and SCPI command validation (`VOLT` and `VOLT:LIM`/`VOLT:PROT`) to prevent automations or accidental slider interactions from exceeding safe load limits.
- **Robust Serial Concurrency & Framing**:
  - Serialized via `asyncio.Lock` with automatic RX buffer flushing to eliminate desynchronized or shifted replies over remote networks.
  - Safe state preservation: Never blindly toggles `OUTP OFF` on Home Assistant restart; live state is polled from the hardware.

---

## Entities Created per Device

| Category | Entity | Type | Description |
| :--- | :--- | :--- | :--- |
| **Controls** | `Output` | `switch` | Turns DC output ON/OFF (`OUTP ON` / `OUTP OFF`), synced with hardware state |
| **Settings** | `Voltage Target` | `number` | Voltage setpoint in Volts (e.g., `VOLT 13.80`) with hardware/software safety limits |
| **Settings** | `Current Limit` | `number` | Current limit setpoint in Amperes (e.g., `CURR 3.00`) |
| **Sensors** | `Voltage` | `sensor` (`voltage`, V) | Live measured output voltage |
| **Sensors** | `Current` | `sensor` (`current`, A) | Live measured output current |
| **Sensors** | `Power` | `sensor` (`power`, W) | Real-time output power calculated/polled from supply |
| **Sensors** | `Mode` | `sensor` | Operating mode: `Constant Voltage (CV)`, `Constant Current (CC)`, or `OFF` |

---

## Siglent SPS5082X advanced settings

Administrators can use `scpi_psu.sps_setting` for on-demand access to the settings
below. Use Auto detection. Omit the value to read, or supply a quoted value to write
and read back. For example, read the voltage of step 1 in a script:

```yaml
action: scpi_psu.sps_setting
data:
  entry_id: "<config entry ID>"
  setting: list_voltage
  step: 1
response_variable: result
```

Add `value: "3.5"` to set this step to 3.5 V. Check `result.readback` for the actual
instrument response. The instrument can reject or round a value. After a timeout check
the front panel before retrying. Advanced writes require the output to be off.
Use one-based step numbers only for indexed fields. Times are seconds, rates V/s or
A/s, resistance ohms, voltage V and current A.

Check stored sequences, protection thresholds and wiring before enabling list mode,
external control or changing roles. Software setpoint clamps cannot constrain external
signals or existing sequences. Network diagnostics are read-only. The standard trip
flag queries are unsupported and are excluded from polling. The Clear Fault button
sends `*CLS` and does not reset a latched protection circuit.

| Setting | Values | Step required |
| --- | --- | --- |
| `alarm_sound` | ON / OFF / 1 / 0 | No |
| `averaging` | LOW / MIDDLE / HIGH | No |
| `channel_enabled` | ON / OFF / 1 / 0 | No |
| `current_control` | LOCAL / EXT_V / EXT_R / EXT_R_MAX | No |
| `current_fall_slope` | Nonnegative decimal | No |
| `current_response` | FAST / SLOPE | No |
| `current_rise_slope` | Nonnegative decimal | No |
| `dhcp` | Read only | No |
| `gateway` | Read only | No |
| `gpib_address` | Read only | No |
| `ip` | Read only | No |
| `key_sound` | ON / OFF / 1 / 0 | No |
| `lan_link` | Read only | No |
| `list_current` | Nonnegative decimal | Yes |
| `list_current_fall_slope` | Nonnegative decimal | Yes |
| `list_current_rise_slope` | Nonnegative decimal | Yes |
| `list_cycles` | Integer count | No |
| `list_delay` | Nonnegative decimal | Yes |
| `list_enabled` | ON / OFF / 1 / 0 | No |
| `list_steps` | Integer count | No |
| `list_voltage` | Nonnegative decimal | Yes |
| `list_voltage_fall_slope` | Nonnegative decimal | Yes |
| `list_voltage_rise_slope` | Nonnegative decimal | Yes |
| `list_width` | Nonnegative decimal | Yes |
| `load_control` | ON / OFF / 1 / 0 | No |
| `local_output` | ON / OFF / 1 / 0 | No |
| `mac` | Read only | No |
| `mask` | Read only | No |
| `ocp_enabled` | ON / OFF / 1 / 0 | No |
| `off_delay` | Nonnegative decimal | No |
| `on_delay` | Nonnegative decimal | No |
| `priority` | CV / CC | No |
| `resistance` | Nonnegative decimal | No |
| `role` | M_INDEPEN / M_PAREL_1 / M_PAREL_2 / M_SERIES / S_PAREL / S_SERIES | No |
| `slave_version` | Read only | No |
| `voltage_control` | LOCAL / EXT_V / EXT_R / EXT_R_MAX | No |
| `voltage_fall_slope` | Nonnegative decimal | No |
| `voltage_response` | FAST / SLOPE | No |
| `voltage_rise_slope` | Nonnegative decimal | No |

## Installation via HACS

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Kludgenics&repository=ha-scpi-psu&category=integration)

1. Click the **Add to HACS** button above, or manually add `https://github.com/Kludgenics/ha-scpi-psu` as a custom repository under **HACS** → **Integrations** → **Custom repositories** (Category: `Integration`).
2. Search for **SCPI Power Supply** and click **Download**.
3. Restart Home Assistant.

---

## Configuration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=scpi_psu)

1. Navigate to **Settings** → **Devices & Services** → **Add Integration**.
2. Search for **SCPI Power Supply**.
3. Select your serial port or enter a socket connection:
   - For USB adapters: select `/dev/serial/by-id/...` or `/dev/ttyUSB0`
   - For MikroTik / ser2net: `socket://192.168.88.1:4001` or `rfc2217://192.168.88.1:4001`
4. Confirm communication and adjust default voltage/current clamp limits.


## Development

The standalone client and its tests live in `packages/scpi_psu_client`. Edit the client there; the integration's `scpi_psu_client` directory is generated. Run `python3 scripts/build_integration.py` to synchronize that copy and create a self-contained HACS archive in `dist/scpi_psu.zip`. CI checks that the checked-in copy matches the package source.

Run the Home Assistant tests with `.venv/bin/pytest tests`, the standalone client tests with `.venv/bin/pytest packages/scpi_psu_client/tests`, or both with `.venv/bin/pytest`. The client can also be tested independently from its own directory after installing its `test` extra.
