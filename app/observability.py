"""Structured logging. One JSON object per line, written to the standard logger named "raapid".

Only metadata is logged: identifiers, status, codes, counts and timings. Query text is redacted before it is logged.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("raapid")


def configure_logging() -> None:
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def log_event(event: str, **fields: Any) -> None:
    record = {"event": event, "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), **fields}
    logger.info(json.dumps(record, default=str, sort_keys=True))
