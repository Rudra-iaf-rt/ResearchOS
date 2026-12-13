"""Version 00 W3C trace context for HTTP and structured logs."""

import re
from contextvars import ContextVar
from dataclasses import dataclass
from secrets import token_hex

_TRACEPARENT = re.compile(r"00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})")


@dataclass(frozen=True, slots=True)
class TraceContext:
    trace_id: str
    span_id: str
    parent_id: str | None
    flags: str

    @property
    def header(self) -> str:
        return f"00-{self.trace_id}-{self.span_id}-{self.flags}"


def new_trace(parent: str | None) -> TraceContext:
    match = _TRACEPARENT.fullmatch(parent) if parent else None
    if match and int(match[1], 16) and int(match[2], 16):
        return TraceContext(match[1], token_hex(8), match[2], f"{int(match[3], 16) & 1:02x}")
    return TraceContext(token_hex(16), token_hex(8), None, "00")


TRACE_CONTEXT: ContextVar[TraceContext | None] = ContextVar("trace_context", default=None)
