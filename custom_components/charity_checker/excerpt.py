"""Describe a page that was not understood, without personal data.

The description is part of the diagnostics, which people attach to a public issue.
It shows the structure and the texts of the page. The postal code, neighbourhood and
municipality are replaced by "***", and attributes other than "class" are left out.
"""
from __future__ import annotations

from collections.abc import Iterable
import re
from typing import Any

from lxml import html

MAX_LENGTH = 2000
MASK = "***"

# Tags without useful content; <select> has the list of all municipalities
SKIPPED_TAGS = {"head", "script", "style", "svg", "select", "noscript", "template"}

LABELS = {"gemeente", "buurt", "wijk"}
LABEL_WITH_VALUE = re.compile(r"\b(gemeente|buurt|wijk)\s*:\s*\S[^<]*", re.IGNORECASE)

# Any postal code, and the CBS codes of a neighbourhood, district or municipality
CODES = re.compile(r"\b[1-9]\d{3}\s?[A-Z]{2}\b|\b(?:BU|WK|GM)\d{4,}(?:-\d+)?\b")

# Letters that can have an accent on the page but not in the stored name
ACCENTS = {"a": "aàáâä", "e": "eèéêë", "i": "iìíîï", "o": "oòóôö", "u": "uùúûü"}


def outline(element: html.HtmlElement) -> str:
    """Return the structure and texts of an element."""
    parts: list[str] = []
    # The parent of the last label ("Buurt"): the next text in it is its value
    label_parent: html.HtmlElement | None = None

    def _add_text(text: str | None, parent: html.HtmlElement) -> None:
        nonlocal label_parent
        if not (text := " ".join((text or "").split())):
            return
        if text.rstrip(" :").lower() in LABELS:
            label_parent = parent.getparent()
        elif label_parent is not None:
            if label_parent is parent or label_parent in parent.iterancestors():
                text = MASK
            label_parent = None
        parts.append(LABEL_WITH_VALUE.sub(rf"\1: {MASK}", text))

    def _add(node: html.HtmlElement) -> None:
        # Comments have no string as tag
        if not isinstance(node.tag, str) or node.tag in SKIPPED_TAGS:
            return
        css = f' class="{node.get("class")}"' if node.get("class") else ""
        parts.append(f"<{node.tag}{css}>")
        _add_text(node.text, node)
        for child in node:
            _add(child)
            _add_text(child.tail, node)
        parts.append(f"</{node.tag}>")

    _add(element)
    return "".join(parts)


def json_shape(value: Any) -> str:
    """Return the field names and types of JSON data, never the values."""
    if isinstance(value, dict):
        fields = ", ".join(f"{key}: {json_shape(item)}" for key, item in value.items())
        return f"{{{fields}}}"
    if isinstance(value, list):
        # Records are alike, so every different shape is shown once
        shapes = dict.fromkeys(json_shape(item) for item in value)
        return f"[{', '.join(shapes)}]"
    return type(value).__name__


def _name_pattern(name: str) -> str:
    """Match a municipality as in the address ("bergen-nh") and as shown ("Bergen (NH.)")."""
    words = (
        "".join(f"[{ACCENTS[c]}]" if c in ACCENTS else re.escape(c) for c in word)
        for word in name.split("-")
    )
    return rf"\b{r'\W*'.join(words)}\b"


def redact(text: str, postal_code: str, gemeenten: Iterable[str]) -> str:
    """Mask all codes and the municipality, and shorten the text."""
    patterns = [rf"{re.escape(postal_code[:4])}\W*{re.escape(postal_code[4:])}"]
    patterns += [_name_pattern(name) for name in gemeenten if name]
    text = re.sub("|".join(patterns), MASK, text, flags=re.IGNORECASE)
    text = CODES.sub(MASK, text)
    # Shorten last: half a code would not be recognised
    return text if len(text) <= MAX_LENGTH else f"{text[: MAX_LENGTH - 1]}…"
