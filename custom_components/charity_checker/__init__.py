"""The Charity Checker integration."""
from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .coordinator import (
    PAGE_CHANGED,
    CharityCheckerConfigEntry,
    RefreshSchedule,
    async_refresh_all,
    create_coordinators,
)

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(
    hass: HomeAssistant, entry: CharityCheckerConfigEntry
) -> bool:
    """Set up Charity Checker from a config entry."""
    data = create_coordinators(hass, entry)
    failed = await async_refresh_all(data.coordinators)
    if len(failed) == len(data.coordinators) and not any(
        PAGE_CHANGED in coordinator.problems for coordinator in failed
    ):
        # The CBF is down: Home Assistant tries again by itself. If only one roster
        # fails, the other one is still useful, and the schedule below retries the
        # failed one. That also goes for changed pages: the coordinators have to
        # stay alive to show a repair notice after a while.
        raise ConfigEntryNotReady("The CBF rosters cannot be read")

    entry.runtime_data = data
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    schedule = RefreshSchedule(hass, data.coordinators)
    schedule.async_start(entry, failed)
    entry.async_on_unload(schedule.async_stop)
    for coordinator in data.coordinators:
        entry.async_on_unload(coordinator.async_clear_problems)

    # Reload the entry when it is changed through the options flow (cogwheel)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(
    hass: HomeAssistant, entry: CharityCheckerConfigEntry
) -> None:
    """Reload the entry after its data or options were changed."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(
    hass: HomeAssistant, entry: CharityCheckerConfigEntry
) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
