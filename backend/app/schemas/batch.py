"""Typed DTOs for atomic multi-record batch mutations.

A batch is a single server transaction: every operation is validated and
applied inside one session, and the caller supplied ``Idempotency-Key`` covers
the whole batch. The response echoes one result per operation, in request
order, so a client can map server identities back to local records.
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

BatchOperationKind = Literal["create", "update", "delete"]


class BatchOperation(BaseModel):
    """One create, update, or delete inside a batch."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
    )

    op: BatchOperationKind
    collection: str = Field(min_length=1, max_length=80)
    id: UUID | None = None
    client_ref: str | None = Field(default=None, max_length=200)
    data: dict[str, Any] | None = None
    if_match: str | None = None


class BatchRequest(BaseModel):
    """An ordered list of operations applied atomically."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
    )

    operations: list[BatchOperation] = Field(min_length=1, max_length=200)


class BatchResultItem(BaseModel):
    """Outcome of one applied operation."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
    )

    index: int
    op: BatchOperationKind
    collection: str
    id: UUID
    version: int
    client_ref: str | None = None


class BatchResponse(BaseModel):
    """Outcome of a committed batch."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
    )

    results: list[BatchResultItem]


__all__ = [
    "BatchOperation",
    "BatchOperationKind",
    "BatchRequest",
    "BatchResponse",
    "BatchResultItem",
]
