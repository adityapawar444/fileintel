from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fileintel.core import EntityType
from fileintel.core import run_delete
from fileintel.core import run_move
from fileintel.domain.errors import FileIntelError

router = APIRouter(tags=["operations"])


class DeleteRequest(BaseModel):
    type: EntityType
    id: int
    confirm: bool


class MoveRequest(BaseModel):
    type: EntityType
    id: int
    destination: str
    confirm: bool


class FailureResponse(BaseModel):
    path: str
    reason: str


class OperationResponse(BaseModel):
    files_affected: int
    total_size: int
    success_count: int
    failures: list[FailureResponse]
    dry_run: bool


@router.post("/delete", response_model=OperationResponse)
def delete(request: DeleteRequest) -> OperationResponse:
    try:
        summary = run_delete(request.type, request.id, confirm=request.confirm)
    except FileIntelError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return OperationResponse(
        files_affected=summary.files_affected,
        total_size=summary.total_size,
        success_count=summary.success_count,
        failures=[FailureResponse(path=str(f.path), reason=f.reason) for f in summary.failures],
        dry_run=summary.dry_run,
    )


@router.post("/move", response_model=OperationResponse)
def move(request: MoveRequest) -> OperationResponse:
    try:
        summary = run_move(
            request.type,
            request.id,
            destination=request.destination,
            confirm=request.confirm,
        )
    except FileIntelError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return OperationResponse(
        files_affected=summary.files_affected,
        total_size=summary.total_size,
        success_count=summary.success_count,
        failures=[FailureResponse(path=str(f.path), reason=f.reason) for f in summary.failures],
        dry_run=summary.dry_run,
    )
