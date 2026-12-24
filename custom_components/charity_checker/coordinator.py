"""Coordinators and refresh schedule of the Charity Checker integration."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime
import logging

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    CbfError,
    CharityData,
    PageChangedError,
    PostalCodeNotFoundError,
    async_get_collecte,
    async_get_quarter_code,
    async_get_werving,
)
from .const import (
    CONF_GEMEENTE,
    CONF_POSTAL_CODE,
    DOMAIN,
    ISSUES_URL,
    NOTICE_AFTER,
    current_gemeente,
    get_update_time,
    normalize_postal_code,
    refresh_delay,
    refresh_times,
)
from .excerpt import redact

_LOGGER = logging.getLogger(__name__)

# If a refresh fails, retry every RETRY_INTERVAL seconds, at most MAX_RETRIES times
# (30 min x 6 = 3 hours).
RETRY_INTERVAL = 30 * 60
MAX_RETRIES = 6

# Problems that get a repair notice; also the translation keys of the notices
PAGE_CHANGED = "page_changed"
GEMEENTE_UNKNOWN = "gemeente_unknown"


class CharityCoordinator(DataUpdateCoordinator[CharityData]):
    """Coordinator for one CBF roster."""

    config_entry: CharityCheckerConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: CharityCheckerConfigEntry,
        name: str,
        fetch: Callable[[], Awaitable[CharityData]],
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"Charity Checker {name}",
            update_interval=None,  # RefreshSchedule refreshes at fixed times
        )
        self._fetch = fetch
        self._roster = name
        self.last_success: datetime | None = None
        self.last_failure: datetime | None = None
        # What could not be read the last time, without personal data
        self.unreadable_page: str | None = None
        # The current problems and since when they exist
        self.problems: dict[str, datetime] = {}

    async def _async_update_data(self) -> CharityData:
        """Fetch the data (timeouts and connection errors are handled by the base class)."""
        try:
            data = await self._fetch()
        except CbfError as err:
            self.last_failure = dt_util.utcnow()
            if isinstance(err, PageChangedError):
                self._async_page_not_understood(err)
            raise UpdateFailed(f"CBF: {err}") from err
        except Exception:
            self.last_failure = dt_util.utcnow()
            raise
        self.last_success = dt_util.utcnow()
        self.unreadable_page = None
        self._async_set_problem(PAGE_CHANGED, False)
        self._async_set_problem(GEMEENTE_UNKNOWN, not data.gemeente_known)
        return data

    @callback
    def _async_page_not_understood(self, err: PageChangedError) -> None:
        """Keep the page for the diagnostics."""
        stored = self.config_entry.data[CONF_GEMEENTE]
        self.unreadable_page = err.page and redact(
            err.page,
            normalize_postal_code(self.config_entry.data[CONF_POSTAL_CODE]),
            {stored, current_gemeente(stored, dt_util.now().date())},
        )
        if PAGE_CHANGED not in self.problems:
            _LOGGER.warning(
                "The CBF page for %s was not understood. The diagnostics of the "
                "integration show what was read",
                self._roster,
            )
        self._async_set_problem(PAGE_CHANGED, True)

    @callback
    def _async_set_problem(self, problem: str, active: bool) -> None:
        """Remember a problem, and show a repair notice if it lasts for a long time."""
        issue_id = f"{problem}_{self.config_entry.entry_id}_{self._roster.lower()}"
        if not active:
            self.problems.pop(problem, None)
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
            return

        now = dt_util.utcnow()
        if now - self.problems.setdefault(problem, now) < NOTICE_AFTER:
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=problem,
            # Notices are part of the diagnostics: no personal data in the placeholders
            translation_placeholders={"roster": self._roster},
            learn_more_url=ISSUES_URL,
        )

    @callback
    def async_clear_problems(self) -> None:
        """Forget all problems and remove their repair notices."""
        for problem in (PAGE_CHANGED, GEMEENTE_UNKNOWN):
            self._async_set_problem(problem, False)


@dataclass
class CharityCheckerData:
    """Runtime data of a config entry."""

    werving: CharityCoordinator
    collecte: CharityCoordinator

    @property
    def coordinators(self) -> list[CharityCoordinator]:
        """Return both coordinators."""
        return [self.werving, self.collecte]


type CharityCheckerConfigEntry = ConfigEntry[CharityCheckerData]


def create_coordinators(
    hass: HomeAssistant, entry: CharityCheckerConfigEntry
) -> CharityCheckerData:
    """Create the coordinators of a config entry."""
    # Home Assistant's shared HTTP session; it must not be closed here
    session = async_get_clientsession(hass)
    postal_code = normalize_postal_code(entry.data[CONF_POSTAL_CODE])

    # The neighbourhood of a postal code rarely changes: look it up once a day
    quarter_code = ""
    quarter_code_date: date | None = None

    async def _fetch_werving() -> CharityData:
        nonlocal quarter_code, quarter_code_date
        today = dt_util.now().date()
        if quarter_code_date != today:
            try:
                quarter_code = await async_get_quarter_code(session, postal_code)
            except (PageChangedError, PostalCodeNotFoundError):
                raise
            except (CbfError, aiohttp.ClientError, TimeoutError) as err:
                # The search is down: the previous neighbourhood is almost certainly
                # still right. The next refresh tries the search again.
                if not quarter_code:
                    raise
                _LOGGER.debug("Using the previous neighbourhood: %r", err)
            else:
                quarter_code_date = today
        return await async_get_werving(session, quarter_code)

    async def _fetch_collecte() -> CharityData:
        today = dt_util.now().date()
        gemeente = current_gemeente(entry.data[CONF_GEMEENTE], today)
        return await async_get_collecte(session, gemeente, today)

    return CharityCheckerData(
        werving=CharityCoordinator(hass, entry, "Werving", _fetch_werving),
        collecte=CharityCoordinator(hass, entry, "Collecte", _fetch_collecte),
    )


async def async_refresh_all(
    coordinators: list[CharityCoordinator],
) -> list[CharityCoordinator]:
    """Refresh the coordinators and return the ones that failed."""
    await asyncio.gather(*(coordinator.async_refresh() for coordinator in coordinators))
    return [c for c in coordinators if not c.last_update_success]


class RefreshSchedule:
    """Refresh at fixed times of the day and retry after a failure."""

    def __init__(
        self, hass: HomeAssistant, coordinators: list[CharityCoordinator]
    ) -> None:
        """Initialize the schedule."""
        self._hass = hass
        self._coordinators = coordinators
        self._cancel_daily: CALLBACK_TYPE | None = None
        self._cancel_retry: CALLBACK_TYPE | None = None
        self._stopped = False

    @callback
    def async_start(
        self, entry: CharityCheckerConfigEntry, failed: list[CharityCoordinator]
    ) -> None:
        """Start the schedule; coordinators that already failed are retried."""
        times = refresh_times(
            get_update_time(entry.options), refresh_delay(entry.entry_id)
        )
        _LOGGER.debug("Refreshing every day at %s", ", ".join(map(str, times)))
        self._cancel_daily = async_track_time_change(
            self._hass,
            self._async_scheduled_refresh,
            # The times are a whole number of hours apart
            hour=[moment.hour for moment in times],
            minute=times[0].minute,
            second=times[0].second,
        )
        self._schedule_retry(failed, 1)

    @callback
    def async_stop(self) -> None:
        """Stop the schedule, also if a refresh is still running."""
        self._stopped = True
        self._cancel_pending_retry()
        if self._cancel_daily is not None:
            self._cancel_daily()
            self._cancel_daily = None

    @callback
    def _cancel_pending_retry(self) -> None:
        """Cancel the waiting retry, if any."""
        if self._cancel_retry is not None:
            self._cancel_retry()
            self._cancel_retry = None

    async def _async_scheduled_refresh(self, _now: datetime) -> None:
        """Refresh everything at a scheduled time."""
        self._cancel_pending_retry()
        self._schedule_retry(await async_refresh_all(self._coordinators), 1)

    @callback
    def _schedule_retry(self, failed: list[CharityCoordinator], attempt: int) -> None:
        """Retry the failed coordinators after RETRY_INTERVAL."""
        if self._stopped or not failed:
            return
        if attempt > MAX_RETRIES:
            _LOGGER.debug("Giving up after %d retries until the next refresh", MAX_RETRIES)
            return

        async def _retry(_now: datetime) -> None:
            self._cancel_retry = None
            _LOGGER.debug("Retry %d/%d", attempt, MAX_RETRIES)
            self._schedule_retry(await async_refresh_all(failed), attempt + 1)

        self._cancel_pending_retry()
        self._cancel_retry = async_call_later(self._hass, RETRY_INTERVAL, _retry)
