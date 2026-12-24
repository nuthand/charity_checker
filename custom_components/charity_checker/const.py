"""Constants and helpers for the Charity Checker integration."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
import hashlib
import re
from typing import Any, Final

# The one and only definition of the domain; it must match "domain" in manifest.json.
DOMAIN: Final = "charity_checker"

CONF_POSTAL_CODE: Final = "postal_code"
CONF_GEMEENTE: Final = "gemeente"

# Option: local time of the first refresh of the day, stored as "HH:MM"
# (older versions stored "HH:MM:SS", which is still understood).
CONF_UPDATE_TIME: Final = "update_time"
DEFAULT_UPDATE_TIME: Final = "08:00"

# After the first refresh the data is refreshed every REFRESH_INTERVAL_HOURS,
# but not later than LAST_REFRESH.
REFRESH_INTERVAL_HOURS: Final = 4
LAST_REFRESH: Final = time(18, 0)

# Every installation adds its own fixed delay (0 to 30 minutes) to these times, so
# that they do not all visit the CBF website at the same moment.
MAX_REFRESH_DELAY: Final = 30 * 60

# "HH:MM", optionally followed by ":SS" (the seconds are ignored)
UPDATE_TIME_REGEX: Final = re.compile(
    r"^([01]?[0-9]|2[0-3]):([0-5][0-9])(?::[0-5][0-9])?$"
)

# Dutch postal code: 4 digits (not starting with 0) + 2 letters.
# The letter combinations SA, SD and SS are not used.
POSTAL_CODE_REGEX: Final = re.compile(r"^[1-9][0-9]{3}(?!SA|SD|SS)[A-Z]{2}$")

# Municipalities that were renamed or merged: old name -> (new name, start date).
# "loser" was a typing error in the list of version 1.8.0 and older.
RENAMED_GEMEENTEN: Final[Mapping[str, tuple[str, date]]] = {
    "loser": ("losser", date.min),
    "wijdemeren": ("hilversum", date(2027, 1, 1)),
}

# Where to report that the CBF website has changed
ISSUES_URL: Final = "https://github.com/nuthand/charity_checker/issues"

# Show a repair notice if a problem lasts this long; shorter maintenance of the CBF
# website does not need attention.
NOTICE_AFTER: Final = timedelta(days=2)

# The two sensors of every config entry
SENSOR_KEYS: Final = ("werving", "collecte")


def normalize_postal_code(value: str | None) -> str:
    """Remove all whitespace and upper-case a postal code (e.g. '1234 ab' -> '1234AB')."""
    return re.sub(r"\s+", "", value or "").upper()


def is_valid_postal_code(value: str) -> bool:
    """Return True if the (already normalized) value is a valid Dutch postal code."""
    return POSTAL_CODE_REGEX.match(value) is not None


def current_gemeente(gemeente: str, today: date) -> str:
    """Return the name a municipality has today (after renames and mergers)."""
    new_name, start = RENAMED_GEMEENTEN.get(gemeente, (gemeente, date.min))
    return new_name if today >= start else gemeente


def roster_year(today: date) -> int:
    """Return the year of the collection roster that contains this day.

    The weeks of the CBF roster run from Sunday to Saturday and belong to the year
    in which they start: 1 January 2027 (a Friday) is still in the 2026 roster.
    """
    return (today - timedelta(days=today.isoweekday() % 7)).year


def parse_update_time(value: Any) -> time | None:
    """Parse 'HH:MM' (or 'HH:MM:SS') into a time without seconds; None if invalid."""
    if not isinstance(value, str):
        return None
    match = UPDATE_TIME_REGEX.match(value.strip())
    return time(int(match[1]), int(match[2])) if match else None


def format_update_time(value: time) -> str:
    """Format a time as 'HH:MM'."""
    return f"{value.hour:02d}:{value.minute:02d}"


def get_update_time(options: Mapping[str, Any]) -> time:
    """Return the configured first refresh time (falls back to the default)."""
    parsed = parse_update_time(options.get(CONF_UPDATE_TIME))
    return parsed or parse_update_time(DEFAULT_UPDATE_TIME)  # type: ignore[return-value]


def refresh_delay(entry_id: str) -> int:
    """Return the delay in seconds of this installation.

    It is calculated from the random entry id, so it differs between installations
    but stays the same after a restart.
    """
    digest = hashlib.sha256(entry_id.encode()).digest()
    return int.from_bytes(digest[:4]) % MAX_REFRESH_DELAY


def refresh_times(first: time, delay: int = 0) -> list[time]:
    """Return the times of all refreshes of a day, each with the delay added.

    08:00 without delay gives 08:00, 12:00 and 16:00. The first refresh always takes
    place, also when it is later than LAST_REFRESH.
    """
    later = range(first.hour + REFRESH_INTERVAL_HOURS, 24, REFRESH_INTERVAL_HOURS)
    hours = [first.hour, *(h for h in later if time(h, first.minute) <= LAST_REFRESH)]
    return [
        (
            datetime.combine(date(2000, 1, 1), time(hour, first.minute))
            + timedelta(seconds=delay)
        ).time()
        for hour in hours
    ]


def sensor_unique_id(key: str, entry_id: str) -> str:
    """Return the unique id of a sensor (unchanged since the first version)."""
    return f"charity_checker_{key}_{entry_id}"


def device_name(postal_code: str) -> str:
    """Return the device name, e.g. 'Charity Checker 1234AB'."""
    return f"Charity Checker {postal_code}"
