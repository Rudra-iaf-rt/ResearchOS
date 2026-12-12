"""JavaScript-compatible JSON serialization for source backup checksums.

The v8 workspace backup is produced by the browser with
``sha256(JSON.stringify(payload))`` and one checksum per collection. Python's
``json.dumps`` differs from JavaScript for a few values (for example ``1.0`` is
``"1.0"`` in Python but ``"1"`` in JavaScript). The ETL verifies the source file
it was handed, so the checksum must be reproduced with JavaScript semantics
rather than re-defined in Python.

Object key order is preserved because Python's JSON parser keeps insertion
order, exactly like ``JSON.parse`` followed by ``JSON.stringify``.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any


def _number(value: int | float) -> str:
    """Render a number the way ECMAScript ``JSON.stringify`` does."""
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(value):
        # A real JSON document cannot contain NaN or Infinity; JSON.stringify
        # writes null for both. Keep the same fallback for defensive callers.
        return "null"
    if value.is_integer():
        return str(int(value))
    text = repr(value)
    # Python writes exponents such as ``1e-07``; JavaScript drops the leading
    # zero in the exponent (``1e-7``).
    if "e" in text:
        mantissa, exponent = text.split("e", 1)
        sign = ""
        if exponent.startswith(("+", "-")):
            sign, exponent = exponent[0], exponent[1:]
        exponent = exponent.lstrip("0") or "0"
        text = f"{mantissa}e{sign}{exponent}"
    return text


def _string(value: str) -> str:
    # ensure_ascii=False matches the frontend implementation, which emits
    # literal UTF-8 for non-ASCII characters (including the seed's "Tomás").
    return json.dumps(value, ensure_ascii=False)


def js_json_dumps(value: Any) -> str:
    """Return the ECMAScript ``JSON.stringify`` representation of ``value``."""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, (int, float)):
        return _number(value)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(js_json_dumps(item) for item in value) + "]"
    if isinstance(value, dict):
        parts: list[str] = []
        for key, item in value.items():
            parts.append(f"{_string(str(key))}:{js_json_dumps(item)}")
        return "{" + ",".join(parts) + "}"
    raise TypeError(f"Value of type {type(value).__name__} is not JSON serializable.")


def js_checksum(value: Any) -> str:
    """Return the lowercase SHA-256 of the JavaScript JSON representation."""
    return hashlib.sha256(js_json_dumps(value).encode("utf-8")).hexdigest()


__all__ = ["js_checksum", "js_json_dumps"]
