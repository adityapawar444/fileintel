from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from fileintel.core import detect_large_files
from fileintel.core import get_cached_large_files
from fileintel.domain.errors import FileIntelError

router = APIRouter(tags=["large"])


class LargeResponse(BaseModel):
    index: int
    path: str
    size: int
    severity: str


@router.get("/large", response_model=list[LargeResponse])
def large(
    path: str | None = Query(default=None),
    min_size: int = Query(default=100 * 1024 * 1024, ge=0),
    limit: int | None = Query(default=None, ge=1),
) -> list[LargeResponse]:
    try:
        if path:
            items = detect_large_files(path, min_size=min_size, limit=limit)
        else:
            items = get_cached_large_files()
            if limit:
                items = items[:limit]
    except FileIntelError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return [LargeResponse(**item) for item in items]
