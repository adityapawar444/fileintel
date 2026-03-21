from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fileintel.core import get_duplicate_group
from fileintel.core import list_duplicate_groups
from fileintel.domain.errors import FileIntelError

router = APIRouter(tags=["duplicates"])


class DuplicateGroupResponse(BaseModel):
    group_id: int
    files: list[str]
    reclaimable: int


class DuplicateGroupDetailResponse(DuplicateGroupResponse):
    retain_path: str
    file_size: int
    delete_candidates: list[str]
    reasoning: str


@router.get("/duplicates", response_model=list[DuplicateGroupResponse])
def duplicates() -> list[DuplicateGroupResponse]:
    try:
        groups = list_duplicate_groups()
    except FileIntelError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return [DuplicateGroupResponse(**group) for group in groups]


@router.get("/duplicates/{group_id}", response_model=DuplicateGroupDetailResponse)
def duplicate_group(group_id: int) -> DuplicateGroupDetailResponse:
    try:
        group = get_duplicate_group(group_id)
    except FileIntelError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return DuplicateGroupDetailResponse(**group)
