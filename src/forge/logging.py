from __future__ import annotations

import logging
from typing import Any, Callable

import structlog

from forge.config import Settings


_REQUIRED_FIELDS = (
    "service",
    "env",
    "request_id",
    "job_id",
    "run_id",
    "attempt_id",
)

_OPTIONAL_FIELDS = (
    "worker_id",
    "component",
)


def _add_default_fields(settings: Settings) -> Callable[[Any, str, dict[str, Any]], dict[str, Any]]:
    def processor(_logger: Any, _method_name: str, event_dict: dict[str, Any]) -> dict[str, Any]:
        event_dict.setdefault("service", settings.service)
        event_dict.setdefault("env", settings.env)
        for key in _REQUIRED_FIELDS:
            event_dict.setdefault(key, None)
        for key in _OPTIONAL_FIELDS:
            event_dict.setdefault(key, None)
        return event_dict

    return processor


def configure_logging(settings: Settings) -> None:
    level = logging.getLevelName(settings.log_level.upper())
    logging.basicConfig(level=level, format="%(message)s")

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            _add_default_fields(settings),
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.make_filtering_bound_logger(level),
        cache_logger_on_first_use=True,
    )


def get_logger(component: str | None = None) -> structlog.stdlib.BoundLogger:
    logger = structlog.get_logger()
    if component:
        return logger.bind(component=component)
    return logger
