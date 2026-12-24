"""Fetch and parse the pages of the CBF (Centraal Bureau Fondsenwerving)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
import json
import logging
from typing import Any

import aiohttp
from lxml import etree, html

from .const import normalize_postal_code, roster_year
from .excerpt import json_shape, outline

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=10)

SEARCH_URL = "https://wervingsrooster.cbf.nl/Home/SearchMuncipality"
DONATION_URL = "https://wervingsrooster.cbf.nl/DonationInfo/DonationQuarterLevelInfo"
COLLECTE_URL = "https://cbf.nl/collecterooster"

# Shown as the state when there is nothing to report
NOTHING = "-"

# Shown by the CBF in a week without a national collection
FREE_PERIOD_TEXTS = ("vrij periode", "vrije periode")


class CbfError(Exception):
    """The CBF website gave an answer that cannot be used.

    The messages end up in the diagnostics: never put a postal code, neighbourhood
    code or municipality in them.
    """


class PageChangedError(CbfError):
    """The CBF website can be reached, but its page is not understood.

    The page is a description of what could not be read. It can still have personal
    data: the coordinator masks that before it is kept.
    """

    def __init__(self, message: str, page: str | None = None) -> None:
        """Initialize the error."""
        super().__init__(message)
        self.page = page


class PostalCodeNotFoundError(CbfError):
    """The CBF website does not know the postal code."""


class CharityStatus(StrEnum):
    """What the CBF website says about this week."""

    RESERVED = "reserved"
    NONE_KNOWN = "none_known"
    FREE_PERIOD = "free_period"


@dataclass(frozen=True)
class CharityData:
    """The result of one roster."""

    status: CharityStatus
    text: str = NOTHING
    items: list[str] = field(default_factory=list)
    # False if the CBF did not recognise the municipality: the roster then only has
    # the national collections (always True for the recruitment page)
    gemeente_known: bool = True


def _clean(text: str | None) -> str:
    """Collapse all whitespace, including non-breaking spaces."""
    return " ".join((text or "").split())


def _parse_html(page: str) -> html.HtmlElement:
    """Parse a page, raising PageChangedError if it is empty or is not HTML."""
    try:
        return html.fromstring(page)
    except (etree.LxmlError, ValueError) as err:
        raise PageChangedError("the page is empty or is not HTML") from err


def parse_quarter_code(body: str, postal_code: str) -> str:
    """Return the QUARTER_CODE of the record for exactly this postal code.

    The search returns a list of records, for example:
    [{"POSTAL_CODE": "1234AB", "MUNICIPALITY_CODE": "GM0000", "QUARTER_CODE": "BU00000000"}]
    """
    try:
        data: Any = json.loads(body)
    except ValueError as err:
        raise PageChangedError(
            "the postal code search did not return JSON", outline(_parse_html(body))
        ) from err
    if not isinstance(data, list):
        raise PageChangedError(
            "the postal code search returned an unexpected answer", json_shape(data)
        )
    if data and not any(
        isinstance(item, dict) and {"POSTAL_CODE", "QUARTER_CODE"} <= item.keys()
        for item in data
    ):
        # Not the same as an unknown postal code, which gives an empty list
        raise PageChangedError(
            "the postal code search returned unknown fields", json_shape(data)
        )

    # dict.fromkeys removes duplicates but keeps the order
    quarter_codes = list(
        dict.fromkeys(
            str(item["QUARTER_CODE"])
            for item in data
            if isinstance(item, dict)
            and item.get("QUARTER_CODE")
            and normalize_postal_code(str(item.get("POSTAL_CODE", ""))) == postal_code
        )
    )
    if not quarter_codes:
        raise PostalCodeNotFoundError("the postal code is not known at the CBF")
    if len(quarter_codes) > 1:
        _LOGGER.debug("Multiple quarters %s; using the first one", quarter_codes)
    return quarter_codes[0]


def parse_werving(page: str) -> CharityData:
    """Parse the page that tells who recruits donors in a neighbourhood this week.

    The charity names are in <h5> elements. Without a reservation there is no <h5>
    but a sentence ("Het is niet bekend of ..."). Both pages have a table with the
    rows "Gemeente" and "Buurt"; a page without it is something else, for example
    a maintenance page.
    """
    tree = _parse_html(page)
    labels = {_clean(cell.text_content()) for cell in tree.xpath("//td | //th")}
    if not {"Gemeente", "Buurt"} <= labels:
        raise PageChangedError(
            "the recruitment page has an unknown layout", outline(tree)
        )

    items = [
        name for heading in tree.xpath("//h5") if (name := _clean(heading.text_content()))
    ]
    if items:
        return CharityData(CharityStatus.RESERVED, " | ".join(items), items)

    # Only this sentence means that nobody is known; anything else is not understood
    if "niet bekend" not in _clean(tree.text_content()).lower():
        raise PageChangedError(
            "the recruitment page has no name and no known sentence", outline(tree)
        )
    return CharityData(CharityStatus.NONE_KNOWN)


def parse_collecte(page: str) -> CharityData | None:
    """Parse the current collection ("Huidige collecte") of the collection roster.

    The label is followed by an element with the charity ("-" if there is none) and
    one with the dates. Returns None if the page has no current collection at all.

    The title is "Collecterooster <municipality>", or "Landelijk collecterooster" if
    the CBF does not recognise the municipality.
    """
    tree = _parse_html(page)
    values = tree.xpath(
        "//*[normalize-space(text())='Huidige collecte']/following-sibling::*[1]"
    )
    if not values:
        return None

    known = "landelijk collecterooster" not in _clean(tree.text_content()).lower()

    # Every charity has an element of its own: a link, or plain text if it has no page
    # at the CBF. dict.fromkeys removes duplicates but keeps the order.
    texts = dict.fromkeys(_clean(text) for text in values[0].xpath(".//text()"))
    names = [text for text in texts if text not in ("", NOTHING, ",", "|", "&", "en")]
    items = [name for name in names if name.lower() not in FREE_PERIOD_TEXTS]
    if items:
        return CharityData(CharityStatus.RESERVED, " | ".join(items), items, known)
    if names:
        # No national collection; the week is free for local collections
        return CharityData(CharityStatus.FREE_PERIOD, names[0], gemeente_known=known)
    return CharityData(CharityStatus.NONE_KNOWN, gemeente_known=known)


def describe_collecte(page: str) -> str:
    """Describe the part of the collection roster that should have the collection."""
    tree = _parse_html(page)
    lower = "translate(., 'HC', 'hc')"
    labels = tree.xpath(f"//*[text()[contains({lower}, 'huidige collecte')]]")
    if labels:
        # The label with everything around it
        around = list(labels[0].iterancestors())[:2]
        return outline(around[-1] if around else labels[0])
    # The article starts with the title of the roster
    return outline((tree.xpath("//article") or tree.xpath("//main") or [tree])[0])


async def _async_get_text(
    session: aiohttp.ClientSession, url: str, params: dict[str, str]
) -> str:
    """GET a URL and return the body, raising CbfError on a bad status."""
    _LOGGER.debug("Fetching %s with %s", url, params)
    async with session.get(url, params=params, timeout=REQUEST_TIMEOUT) as response:
        if response.status in (404, 410):
            raise PageChangedError(f"HTTP status {response.status} from {url}")
        if response.status != 200:
            raise CbfError(f"HTTP status {response.status} from {url}")
        return await response.text()


async def async_get_quarter_code(
    session: aiohttp.ClientSession, postal_code: str
) -> str:
    """Return the CBF code of the neighbourhood of a postal code."""
    body = await _async_get_text(session, SEARCH_URL, {"query": postal_code})
    return parse_quarter_code(body, postal_code)


async def async_get_werving(
    session: aiohttp.ClientSession, quarter_code: str
) -> CharityData:
    """Return who recruits donors at the door in a neighbourhood this week."""
    page = await _async_get_text(session, DONATION_URL, {"quarter_code": quarter_code})
    return parse_werving(page)


async def async_get_collecte(
    session: aiohttp.ClientSession, gemeente: str, today: date
) -> CharityData:
    """Return who collects money at the door this week."""
    first_page: str | None = None
    # Around New Year the roster year and the calendar year can differ
    for year in dict.fromkeys((roster_year(today), today.year)):
        page = await _async_get_text(
            session,
            COLLECTE_URL,
            {"jaar": str(year), "gemeente": f"gemeente-{gemeente}"},
        )
        if (data := parse_collecte(page)) is not None:
            return data
        first_page = first_page or page
    raise PageChangedError(
        "the collection roster has no current collection",
        describe_collecte(first_page or ""),
    )
