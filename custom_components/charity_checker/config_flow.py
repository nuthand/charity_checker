"""Config flow for the Charity Checker integration."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .api import CbfError, PostalCodeNotFoundError, async_get_quarter_code
from .const import (
    CONF_GEMEENTE,
    CONF_POSTAL_CODE,
    CONF_UPDATE_TIME,
    DOMAIN,
    current_gemeente,
    format_update_time,
    get_update_time,
    is_valid_postal_code,
    normalize_postal_code,
    parse_update_time,
)
from .entity_ids import async_rename_default_entity_ids

CITIES_FILE = Path(__file__).parent / "cities.txt"


def load_gemeenten(today: date) -> dict[str, str]:
    """Load the municipalities as {name in the CBF address: name to show}.

    Every line of cities.txt is "name-in-address|Name to show". Municipalities that
    no longer exist today are left out.
    """
    lines = CITIES_FILE.read_text(encoding="utf-8").splitlines()
    gemeenten = dict(line.strip().split("|", 1) for line in lines if line.strip())
    return {k: v for k, v in gemeenten.items() if current_gemeente(k, today) == k}


async def _async_load_gemeenten(hass: HomeAssistant) -> dict[str, str]:
    """Load the municipalities in the executor (this is blocking file I/O)."""
    return await hass.async_add_executor_job(load_gemeenten, dt_util.now().date())


async def _async_check_postal_code(
    hass: HomeAssistant, postal_code: str
) -> dict[str, str]:
    """Check the postal code, also at the CBF, and return a dict of errors."""
    if not postal_code:
        return {CONF_POSTAL_CODE: "postal_code_required"}
    if not is_valid_postal_code(postal_code):
        return {CONF_POSTAL_CODE: "invalid_postal_code"}
    try:
        await async_get_quarter_code(async_get_clientsession(hass), postal_code)
    except PostalCodeNotFoundError:
        return {CONF_POSTAL_CODE: "postal_code_unknown"}
    except (CbfError, aiohttp.ClientError, TimeoutError):
        return {"base": "cannot_connect"}
    return {}


def _postal_code_in_use(
    entries: list[ConfigEntry], postal_code: str, exclude_entry_id: str | None = None
) -> bool:
    """Return True if another entry already uses this postal code.

    Compares the stored postal codes (and not only the unique id) because
    entries created by older versions have no unique id.
    """
    return any(
        normalize_postal_code(entry.data.get(CONF_POSTAL_CODE)) == postal_code
        for entry in entries
        if entry.entry_id != exclude_entry_id
    )


def _entry_title(postal_code: str, gemeente: str) -> str:
    """Return the title of the config entry."""
    return f"Charity Checker - {postal_code} ({gemeente})"


def _base_schema(gemeenten: dict[str, str]) -> dict[Any, Any]:
    """Return the postal code and municipality fields shared by both flows."""
    return {
        vol.Required(CONF_POSTAL_CODE): str,
        vol.Required(CONF_GEMEENTE): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    selector.SelectOptionDict(value=value, label=label)
                    for value, label in gemeenten.items()
                ],
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
    }


class CharityCheckerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Charity Checker."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow (the cogwheel)."""
        return CharityCheckerOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}
        gemeenten = await _async_load_gemeenten(self.hass)

        if user_input is not None:
            postal_code = normalize_postal_code(user_input[CONF_POSTAL_CODE])
            gemeente = user_input[CONF_GEMEENTE]

            # Prevent the same postal code from being added twice
            if postal_code:
                await self.async_set_unique_id(postal_code)
                self._abort_if_unique_id_configured()
                if _postal_code_in_use(self._async_current_entries(), postal_code):
                    return self.async_abort(reason="already_configured")

            errors = await _async_check_postal_code(self.hass, postal_code)
            if not errors:
                return self.async_create_entry(
                    title=_entry_title(postal_code, gemeenten[gemeente]),
                    data={CONF_POSTAL_CODE: postal_code, CONF_GEMEENTE: gemeente},
                )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(_base_schema(gemeenten)), user_input
            ),
            errors=errors,
        )


class CharityCheckerOptionsFlow(OptionsFlow):
    """Options (cogwheel): postal code, municipality and first refresh of the day."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        entry = self.config_entry
        errors: dict[str, str] = {}
        gemeenten = await _async_load_gemeenten(self.hass)

        if user_input is not None:
            postal_code = normalize_postal_code(user_input[CONF_POSTAL_CODE])
            gemeente = user_input[CONF_GEMEENTE]
            changed = postal_code != normalize_postal_code(entry.data[CONF_POSTAL_CODE])

            # An unchanged postal code can be saved while the CBF is unreachable
            if changed:
                if _postal_code_in_use(
                    self.hass.config_entries.async_entries(DOMAIN),
                    postal_code,
                    entry.entry_id,
                ):
                    errors[CONF_POSTAL_CODE] = "postal_code_in_use"
                else:
                    errors = await _async_check_postal_code(self.hass, postal_code)

            update_time = parse_update_time(user_input[CONF_UPDATE_TIME])
            if update_time is None:
                errors[CONF_UPDATE_TIME] = "invalid_update_time"

            if update_time is not None and not errors:
                options = {CONF_UPDATE_TIME: format_update_time(update_time)}
                # Let the generated entity ids follow a changed postal code
                if changed:
                    async_rename_default_entity_ids(self.hass, entry, postal_code)
                # Update data, title, unique id and options in one go, so the
                # update listener in __init__.py reloads the entry only once.
                self.hass.config_entries.async_update_entry(
                    entry,
                    title=_entry_title(postal_code, gemeenten[gemeente]),
                    unique_id=postal_code,
                    data={
                        **entry.data,
                        CONF_POSTAL_CODE: postal_code,
                        CONF_GEMEENTE: gemeente,
                    },
                    options=options,
                )
                return self.async_create_entry(data=options)

        # Show the last input, or else the stored values. The time is always given
        # as "HH:MM", so the time input shows hours and minutes only.
        shown = user_input or {
            CONF_POSTAL_CODE: entry.data[CONF_POSTAL_CODE],
            CONF_GEMEENTE: current_gemeente(
                entry.data[CONF_GEMEENTE], dt_util.now().date()
            ),
        }
        first = parse_update_time(shown.get(CONF_UPDATE_TIME)) or get_update_time(
            entry.options
        )
        schema = vol.Schema(
            {
                **_base_schema(gemeenten),
                vol.Required(CONF_UPDATE_TIME): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.TIME)
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, {**shown, CONF_UPDATE_TIME: format_update_time(first)}
            ),
            errors=errors,
        )
