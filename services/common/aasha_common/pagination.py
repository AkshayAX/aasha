"""Cursor (keyset) pagination shared by every service.

A page is `{"items": [...], "next_cursor": "..." | null}`; pass `next_cursor` back as `cursor` for the next
page. The cursor is an opaque, URL-safe token holding the sort-key values of the last row returned, so the
next query is `WHERE (k1, k2, id) < (:v1, :v2, :id) ORDER BY k1 DESC, k2 DESC, id DESC LIMIT n`. Unlike
OFFSET, that is an index seek at any depth, and rows inserted meanwhile never shift a page (no repeats or
gaps). Every sort ends with a unique column, so ties are broken deterministically.
"""
import base64
import json
import uuid
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any, Literal

from fastapi import HTTPException, status
from sqlalchemy import ColumnElement, literal, tuple_

KeyType = Literal["int", "str", "datetime", "date", "uuid"]
VERSION = 1


def _dump(v: Any) -> Any:
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


def _load(v: Any, kind: KeyType) -> Any:
    if kind == "int":
        if not isinstance(v, int) or isinstance(v, bool):
            raise ValueError
        return v
    if kind == "str":
        if not isinstance(v, str):
            raise ValueError
        return v
    if kind == "datetime":
        return datetime.fromisoformat(v)
    if kind == "date":
        return date.fromisoformat(v)
    return uuid.UUID(v)


def encode_cursor(sort: str, values: Sequence[Any]) -> str:
    raw = json.dumps({"v": VERSION, "s": sort, "k": [_dump(v) for v in values]}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(token: str | None, sort: str, kinds: Sequence[KeyType]) -> list[Any] | None:
    """Values from a cursor made for this sort; 400 for anything malformed, stale or from another sort."""
    if not token:
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
        if data.get("v") != VERSION or data.get("s") != sort or len(data["k"]) != len(kinds):
            raise ValueError
        return [None if v is None else _load(v, kind) for v, kind in zip(data["k"], kinds, strict=True)]
    except (ValueError, KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid or expired cursor; start from the first page") \
            from exc


def after(columns: Sequence[ColumnElement], values: Sequence[Any] | None, *, descending: bool = True):
    """Keyset predicate: rows strictly after the cursor in (columns...) order, all in one direction."""
    if values is None:
        return None
    # bind each value with its column's type (UUIDs, tz-aware timestamps) rather than a guessed one
    left = tuple_(*columns)
    right = tuple_(*(literal(v, type_=c.type) for c, v in zip(columns, values, strict=True)))
    return left < right if descending else left > right


def page_of(rows: Sequence[Any], limit: int, sort: str, key) -> tuple[list[Any], str | None]:
    """Split a `limit + 1` fetch into the page and the cursor for the next one (None on the last page)."""
    items = list(rows[:limit])
    if len(rows) <= limit:
        return items, None
    return items, encode_cursor(sort, key(items[-1]))
