"""Allow-listed list queries and pagination.

The backend mirrors the Phase 7.2 TypeScript contract in
``src/services/contracts/list-query.ts``: page, pageSize, sortBy, sortOrder,
search, and filters are validated against per-collection allow-lists. A query
string can never become a raw column name, SQL fragment, or ordering
expression.

Accepted query parameters:

- ``page`` (1-based), ``pageSize`` (default 25, max 200)
- ``sortBy``, ``sortOrder`` (``asc`` or ``desc``)
- ``search``
- ``filters`` as a JSON object, or individual ``filter.<field>=<value>`` /
  ``filter[<field>]=<value>`` parameters.

Filter values may be scalars (equality) or operator objects using
``eq``, ``neq``, ``in``, and ``contains``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Select, String, asc, cast, desc, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode, FieldError

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 200
SortOrder = Literal["asc", "desc"]
_ALLOWED_OPERATORS = frozenset({"eq", "neq", "in", "contains"})


class NormalizedListQuery(BaseModel):
    """A validated list query ready to be applied to a collection."""

    model_config = ConfigDict(populate_by_name=True)

    page: int
    page_size: int
    sort_by: str | None
    sort_order: SortOrder
    search: str
    filters: dict[str, Any] = Field(default_factory=dict)


@dataclass(frozen=True)
class ListQuerySpec:
    """Allow-lists for one collection."""

    sort_fields: dict[str, str]
    filter_fields: dict[str, str]
    search_fields: tuple[str, ...]
    default_sort_by: str | None = None
    default_sort_order: SortOrder = "asc"
    default_page_size: int = DEFAULT_PAGE_SIZE
    max_page_size: int = MAX_PAGE_SIZE


def _field_error(field: str, code: str, message: str) -> AppError:
    return AppError(
        ErrorCode.VALIDATION_ERROR,
        "One or more query parameters are invalid.",
        errors=[FieldError(field=field, code=code, message=message)],
    )


def _parse_int(raw: str | None, field_name: str, default: int) -> int:
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise _field_error(
            field_name, "INVALID_INTEGER", f"{field_name} must be an integer."
        ) from exc
    return value


def _coerce_scalar(raw: str) -> Any:
    """Interpret JSON scalars in query strings, otherwise keep the string."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _collect_filters(request: Request) -> dict[str, Any]:
    filters: dict[str, Any] = {}
    raw = request.query_params.get("filters")
    if raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise _field_error("filters", "INVALID_JSON", "filters must be a JSON object.") from exc
        if not isinstance(parsed, dict):
            raise _field_error("filters", "INVALID_TYPE", "filters must be a JSON object.")
        filters.update(parsed)

    for key, value in request.query_params.multi_items():
        if key.startswith("filter."):
            field_name = key[len("filter.") :]
        elif key.startswith("filter[") and key.endswith("]"):
            field_name = key[len("filter[") : -1]
        else:
            continue
        if not field_name:
            raise _field_error(key, "INVALID_FILTER", "A filter field name is required.")
        filters[field_name] = _coerce_scalar(value)
    return filters


def _validate_filter_value(field_name: str, value: Any) -> None:
    if isinstance(value, dict):
        if not value:
            raise _field_error(field_name, "MISSING_OPERATOR", "A filter must specify an operator.")
        unknown = sorted(set(value) - _ALLOWED_OPERATORS)
        if unknown:
            raise _field_error(
                field_name,
                "UNSUPPORTED_OPERATOR",
                f"Unsupported filter operator: {', '.join(unknown)}.",
            )
        if "in" in value and not isinstance(value["in"], list):
            raise _field_error(f"{field_name}.in", "INVALID_TYPE", "in must be an array.")
        if "contains" in value and not isinstance(value["contains"], str):
            raise _field_error(
                f"{field_name}.contains", "INVALID_TYPE", "contains must be a string."
            )


def normalize_list_query(request: Request, spec: ListQuerySpec) -> NormalizedListQuery:
    """Validate and normalise a caller-supplied query."""
    page = _parse_int(request.query_params.get("page"), "page", 1)
    page_size = _parse_int(request.query_params.get("pageSize"), "pageSize", spec.default_page_size)

    if page < 1:
        raise _field_error("page", "OUT_OF_RANGE", "page must be a positive integer.")
    if page_size < 1:
        raise _field_error("pageSize", "OUT_OF_RANGE", "pageSize must be a positive integer.")
    if page_size > spec.max_page_size:
        raise _field_error(
            "pageSize",
            "OUT_OF_RANGE",
            f"pageSize must not exceed {spec.max_page_size}.",
        )

    raw_sort_order = request.query_params.get("sortOrder")
    if raw_sort_order is not None and raw_sort_order not in {"asc", "desc"}:
        raise _field_error("sortOrder", "INVALID_VALUE", 'sortOrder must be "asc" or "desc".')
    sort_order: SortOrder = (
        ("asc" if raw_sort_order == "asc" else "desc")
        if raw_sort_order is not None
        else spec.default_sort_order
    )

    sort_by: str | None = request.query_params.get("sortBy") or spec.default_sort_by
    if sort_by is not None and sort_by not in spec.sort_fields:
        raise _field_error(
            "sortBy",
            "UNSUPPORTED_FIELD",
            f'The sort field "{sort_by}" is not supported for this collection.',
        )

    filters = _collect_filters(request)
    for field_name, value in filters.items():
        if field_name not in spec.filter_fields:
            raise _field_error(
                field_name,
                "UNSUPPORTED_FIELD",
                f'The filter field "{field_name}" is not supported for this collection.',
            )
        _validate_filter_value(field_name, value)

    search = (request.query_params.get("search") or "").strip()
    if search and not spec.search_fields:
        raise _field_error(
            "search",
            "UNSUPPORTED_SEARCH",
            "Search is not supported for this collection.",
        )

    return NormalizedListQuery(
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
        search=search,
        filters=filters,
    )


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _filter_condition(column: Any, value: Any) -> Any:
    if isinstance(value, dict):
        conditions = []
        for operator, operand in value.items():
            if operator == "eq":
                conditions.append(column.is_(None) if operand is None else column == operand)
            elif operator == "neq":
                conditions.append(column.is_not(None) if operand is None else column != operand)
            elif operator == "in":
                conditions.append(column.in_(operand))
            elif operator == "contains":
                pattern = f"%{_escape_like(str(operand))}%"
                conditions.append(cast(column, String).ilike(pattern, escape="\\"))
        return conditions[0] if len(conditions) == 1 else conditions
    if value is None:
        return column.is_(None)
    return column == value


def _base_statement(
    model: Any,
    workspace_id: Any,
    *,
    include_global: bool,
    soft_delete: bool,
) -> Select[Any]:
    statement = select(model)
    if include_global:
        statement = statement.where(
            or_(model.workspace_id == workspace_id, model.workspace_id.is_(None))
        )
    else:
        statement = statement.where(model.workspace_id == workspace_id)
    if soft_delete:
        statement = statement.where(model.deleted_at.is_(None))
    return statement


def apply_list_query(
    session: Session,
    model: Any,
    workspace_id: Any,
    query: NormalizedListQuery,
    spec: ListQuerySpec,
    *,
    include_global: bool = False,
    soft_delete: bool = True,
) -> tuple[list[Any], int]:
    """Apply filtering, search, stable sorting, and pagination."""
    statement = _base_statement(
        model, workspace_id, include_global=include_global, soft_delete=soft_delete
    )

    for field_name, value in query.filters.items():
        column = getattr(model, spec.filter_fields[field_name])
        condition = _filter_condition(column, value)
        if isinstance(condition, list):
            statement = statement.where(*condition)
        else:
            statement = statement.where(condition)

    if query.search:
        needle = f"%{_escape_like(query.search)}%"
        search_conditions = [
            cast(getattr(model, field_name), String).ilike(needle, escape="\\")
            for field_name in spec.search_fields
        ]
        statement = statement.where(or_(*search_conditions))

    count_statement = select(func.count()).select_from(statement.subquery())
    total_items = int(session.execute(count_statement).scalar_one())

    if query.sort_by is not None:
        sort_column = getattr(model, spec.sort_fields[query.sort_by])
        ordering = desc(sort_column) if query.sort_order == "desc" else asc(sort_column)
        statement = statement.order_by(ordering, asc(model.id))

    offset = (query.page - 1) * query.page_size
    statement = statement.offset(offset).limit(query.page_size)
    items = list(session.execute(statement).scalars().all())
    return items, total_items


def paginated_response(
    items: list[Any], total_items: int, query: NormalizedListQuery
) -> dict[str, Any]:
    total_pages = 0 if total_items == 0 else (total_items + query.page_size - 1) // query.page_size
    return {
        "items": items,
        "page": query.page,
        "page_size": query.page_size,
        "total_items": total_items,
        "total_pages": total_pages,
        "has_next_page": query.page < total_pages,
        "has_previous_page": query.page > 1 and total_items > 0,
    }


__all__ = [
    "DEFAULT_PAGE_SIZE",
    "MAX_PAGE_SIZE",
    "ListQuerySpec",
    "NormalizedListQuery",
    "apply_list_query",
    "normalize_list_query",
    "paginated_response",
]
