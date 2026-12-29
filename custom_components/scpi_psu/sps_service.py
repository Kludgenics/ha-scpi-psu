"""Admin-only access to named Siglent settings, outside normal polling."""

from __future__ import annotations

import probatio
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from .const import DOMAIN
from .coordinator import ScpiPsuCoordinator
from .scpi_psu_client.sps5082x import REGISTERS


def register_sps_service(hass: HomeAssistant) -> None:
    """Register one action for all SPS5082X entries."""

    async def handle(call: ServiceCall) -> ServiceResponse:
        data = call.data
        coord: ScpiPsuCoordinator | None = hass.data[DOMAIN].get(data["entry_id"])
        if coord is None:
            raise ServiceValidationError("Select a loaded SCPI PSU entry")
        name = data["setting"]
        value = data.get("value")
        if (
            value is not None
            and (coord.effective_max_voltage < 80 or coord.effective_max_current < 30)
            and name
            in {
                "list_enabled",
                "list_current",
                "list_voltage",
                "role",
                "voltage_control",
                "current_control",
            }
        ):
            raise ServiceValidationError(
                "External control and list writes require unclamped hardware limits"
            )
        try:
            result = await coord.client.sps_setting(name, step=data.get("step"), value=value)
        except ValueError as exc:
            raise ServiceValidationError(str(exc)) from exc
        except OSError as exc:
            raise HomeAssistantError(str(exc)) from exc
        return {"setting": name, "readback": result}

    async_register_admin_service(
        hass,
        DOMAIN,
        "sps_setting",
        handle,
        schema=probatio.Schema(
            {
                probatio.Required("entry_id"): cv.string,
                probatio.Required("setting"): probatio.In(REGISTERS),
                probatio.Optional("step"): cv.positive_int,
                probatio.Optional("value"): cv.string,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
