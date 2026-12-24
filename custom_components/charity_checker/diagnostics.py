"""Diagnostics of the Charity Checker integration.

The file is meant to be attached to a public issue. It only contains the fields
listed here, so the postal code, neighbourhood code and municipality stay out.
"""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import get_update_time, refresh_delay, refresh_times
from .coordinator import CharityCheckerConfigEntry, CharityCoordinator


def _error(err: BaseException | None) -> str | None:
    """Describe an error without personal data.

    Only the messages of this integration are known to be safe; other messages
    can contain an address with the postal code.
    """
    if err is None:
        return None
    if isinstance(err, UpdateFailed):
        return str(err)
    return type(err).__name__


def _roster(coordinator: CharityCoordinator) -> dict[str, Any]:
    """Return the diagnostics of one roster."""
    data = coordinator.data
    last_success = coordinator.last_success
    last_failure = coordinator.last_failure
    return {
        "available": coordinator.last_update_success,
        "status": data.status.value if data else None,
        "value": data.text if data else None,
        "last_success": last_success.isoformat() if last_success else None,
        "last_error": _error(coordinator.last_exception),
        "last_failure": last_failure.isoformat() if last_failure else None,
        "last_unreadable_page": coordinator.unreadable_page,
        "problems_since": {
            problem: since.isoformat() for problem, since in coordinator.problems.items()
        },
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: CharityCheckerConfigEntry
) -> dict[str, Any]:
    """Return the diagnostics of a config entry."""
    times = refresh_times(get_update_time(entry.options), refresh_delay(entry.entry_id))
    result: dict[str, Any] = {
        "state": entry.state.value,
        "refresh_times": [moment.isoformat() for moment in times],
    }
    # There is no runtime data if the integration could not be started
    if (data := getattr(entry, "runtime_data", None)) is not None:
        result["werving"] = _roster(data.werving)
        result["collecte"] = _roster(data.collecte)
    return result
