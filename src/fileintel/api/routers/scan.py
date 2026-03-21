from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fileintel.core import scan_path
from fileintel.domain.errors import FileIntelError

router = APIRouter(tags=["scan"])


class ScanRequest(BaseModel):
    path: str = Field(..., min_length=1)


class ScanResponse(BaseModel):
    files_scanned: int
    duplicate_groups: int
    reclaimable: int


@router.post("/scan", response_model=ScanResponse)
def scan(request: ScanRequest) -> ScanResponse:
    try:
        payload = scan_path(request.path)
    except FileIntelError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    summary = payload.get("summary", {})
    if not isinstance(summary, dict):
        raise HTTPException(status_code=500, detail="invalid scan summary")

    return ScanResponse(
        files_scanned=int(summary.get("scanned_files", 0)),
        duplicate_groups=int(summary.get("duplicate_groups", 0)),
        reclaimable=int(summary.get("reclaimable_bytes", 0)),
    )
