"""Shared HTTP error-translation helper for backend-backed API routes."""

from __future__ import annotations

from contextlib import contextmanager
import logging
from typing import Iterator

from fastapi import HTTPException

logger = logging.getLogger(__name__)


@contextmanager
def translate_backend_errors(
    unavailable_message: str,
    *,
    status_code: int = 503,
    include_exception: bool = True,
) -> Iterator[None]:
    """Translate unexpected backend failures into FastAPI HTTPExceptions."""
    try:
        yield
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("%s: %s", unavailable_message, exc)
        detail = f"{unavailable_message}: {exc}" if include_exception else unavailable_message
        raise HTTPException(status_code=status_code, detail=detail) from exc
