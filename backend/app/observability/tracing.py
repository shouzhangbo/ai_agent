from contextlib import contextmanager
from typing import Any, Iterator

from app.config import settings

try:  # optional dependency: tracing must never break the API
    from opentelemetry import trace as _otel_trace
except Exception:  # noqa: BLE001
    _otel_trace = None


@contextmanager
def span(name: str, attributes: dict[str, Any] | None = None) -> Iterator[Any]:
    if not settings.otel_enabled or _otel_trace is None:
        yield None
        return
    tracer = _otel_trace.get_tracer(settings.otel_service_name)
    with tracer.start_as_current_span(name) as current:
        for key, value in (attributes or {}).items():
            current.set_attribute(key, value)
        yield current
