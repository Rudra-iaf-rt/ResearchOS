"""Unit tests for the allow-listed :mod:`app.api.list_query` contract."""

from __future__ import annotations

import pytest
from app.api.list_query import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    ListQuerySpec,
    normalize_list_query,
    paginated_response,
)
from app.core.errors import AppError, ErrorCode, FieldError
from starlette.requests import Request


def make_request(query: str = "") -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "query_string": query.encode("utf-8"),
            "headers": [],
        }
    )


SPEC = ListQuerySpec(
    sort_fields={"title": "title", "updatedAt": "updated_at"},
    filter_fields={"status": "status", "projectId": "project_id", "year": "year", "title": "title"},
    search_fields=("title", "description"),
    default_sort_by="updatedAt",
    default_sort_order="desc",
)


def _error(callable_: object) -> AppError:
    with pytest.raises(AppError) as excinfo:
        callable_()  # type: ignore[operator]
    return excinfo.value


def _first_error(error: AppError) -> FieldError:
    assert error.errors is not None
    return error.errors[0]


def test_defaults_page_and_sorting() -> None:
    query = normalize_list_query(make_request(""), SPEC)
    assert query.page == 1
    assert query.page_size == DEFAULT_PAGE_SIZE
    assert query.sort_by == "updatedAt"
    assert query.sort_order == "desc"
    assert query.search == ""
    assert query.filters == {}


def test_page_and_page_size_are_parsed() -> None:
    query = normalize_list_query(make_request("page=3&pageSize=10"), SPEC)
    assert query.page == 3
    assert query.page_size == 10


def test_page_size_maximum_accepted() -> None:
    query = normalize_list_query(make_request(f"pageSize={MAX_PAGE_SIZE}"), SPEC)
    assert query.page_size == MAX_PAGE_SIZE


@pytest.mark.parametrize("query", ["page=0", "page=-1", "pageSize=0", "pageSize=-5"])
def test_out_of_range_pagination_is_rejected(query: str) -> None:
    error = _error(lambda: normalize_list_query(make_request(query), SPEC))
    assert error.code is ErrorCode.VALIDATION_ERROR
    assert error.errors is not None
    assert _first_error(error).code == "OUT_OF_RANGE"


def test_page_size_above_maximum_is_rejected() -> None:
    error = _error(
        lambda: normalize_list_query(make_request(f"pageSize={MAX_PAGE_SIZE + 1}"), SPEC)
    )
    assert error.code is ErrorCode.VALIDATION_ERROR
    assert _first_error(error).field == "pageSize"


@pytest.mark.parametrize("query", ["page=abc", "pageSize=1.5"])
def test_non_integer_pagination_is_rejected(query: str) -> None:
    error = _error(lambda: normalize_list_query(make_request(query), SPEC))
    assert _first_error(error).code == "INVALID_INTEGER"


def test_unknown_sort_field_is_rejected() -> None:
    error = _error(lambda: normalize_list_query(make_request("sortBy=password"), SPEC))
    assert error.code is ErrorCode.VALIDATION_ERROR
    assert _first_error(error).code == "UNSUPPORTED_FIELD"


def test_invalid_sort_order_is_rejected() -> None:
    error = _error(lambda: normalize_list_query(make_request("sortOrder=sideways"), SPEC))
    assert _first_error(error).code == "INVALID_VALUE"


def test_ascending_sort_order() -> None:
    query = normalize_list_query(make_request("sortBy=title&sortOrder=asc"), SPEC)
    assert query.sort_by == "title"
    assert query.sort_order == "asc"


def test_json_filters_are_parsed() -> None:
    query = normalize_list_query(make_request('filters={"status":"active","year":2026}'), SPEC)
    assert query.filters == {"status": "active", "year": 2026}


def test_filter_parameter_forms_are_collected() -> None:
    query = normalize_list_query(make_request("filter.status=active&filter%5Byear%5D=2024"), SPEC)
    assert query.filters == {"status": "active", "year": 2024}


def test_individual_filter_overrides_json_filter() -> None:
    query = normalize_list_query(
        make_request('filters={"status":"active"}&filter.status=completed'), SPEC
    )
    assert query.filters["status"] == "completed"


def test_unknown_filter_field_is_rejected() -> None:
    error = _error(lambda: normalize_list_query(make_request("filter.password=x"), SPEC))
    assert _first_error(error).code == "UNSUPPORTED_FIELD"


def test_invalid_filter_json_is_rejected() -> None:
    error = _error(lambda: normalize_list_query(make_request("filters=not-json"), SPEC))
    assert _first_error(error).code == "INVALID_JSON"


def test_non_object_filter_json_is_rejected() -> None:
    error = _error(lambda: normalize_list_query(make_request('filters=["a"]'), SPEC))
    assert _first_error(error).code == "INVALID_TYPE"


def test_supported_operators_are_accepted() -> None:
    query = normalize_list_query(
        make_request(
            'filters={"status":{"in":["active","planning"]},'
            '"title":{"contains":"sleep"},"year":{"neq":0}}'
        ),
        SPEC,
    )
    assert query.filters["status"] == {"in": ["active", "planning"]}
    assert query.filters["title"] == {"contains": "sleep"}
    assert query.filters["year"] == {"neq": 0}


def test_unsupported_operator_is_rejected() -> None:
    error = _error(
        lambda: normalize_list_query(make_request('filters={"status":{"like":"a%"}}'), SPEC)
    )
    assert _first_error(error).code == "UNSUPPORTED_OPERATOR"


def test_operator_value_types_are_validated() -> None:
    error = _error(
        lambda: normalize_list_query(make_request('filters={"status":{"in":"active"}}'), SPEC)
    )
    assert _first_error(error).field == "status.in"


def test_empty_operator_object_is_rejected() -> None:
    error = _error(lambda: normalize_list_query(make_request('filters={"status":{}}'), SPEC))
    assert _first_error(error).code == "MISSING_OPERATOR"


def test_search_without_searchable_fields_is_rejected() -> None:
    spec = ListQuerySpec(sort_fields={}, filter_fields={}, search_fields=())
    error = _error(lambda: normalize_list_query(make_request("search=abc"), spec))
    assert _first_error(error).code == "UNSUPPORTED_SEARCH"


def test_search_is_trimmed() -> None:
    query = normalize_list_query(make_request("search=%20spaced%20"), SPEC)
    assert query.search == "spaced"


def test_paginated_response_computes_page_metadata() -> None:
    query = normalize_list_query(make_request("page=2&pageSize=10"), SPEC)
    response = paginated_response([], 25, query)
    assert response == {
        "items": [],
        "page": 2,
        "page_size": 10,
        "total_items": 25,
        "total_pages": 3,
        "has_next_page": True,
        "has_previous_page": True,
    }


def test_paginated_response_empty_collection() -> None:
    query = normalize_list_query(make_request(""), SPEC)
    response = paginated_response([], 0, query)
    assert response["total_pages"] == 0
    assert response["has_next_page"] is False
    assert response["has_previous_page"] is False
