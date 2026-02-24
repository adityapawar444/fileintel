from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class FileRecord:
    path: Path
    size: int
    created_at: datetime | None
    modified_at: datetime | None
    accessed_at: datetime | None
    extension: str


@dataclass(frozen=True)
class Recommendation:
    retain_path: Path
    delete_candidates: list[Path]
    reasoning: str


@dataclass(frozen=True)
class DuplicateGroup:
    full_hash: str
    file_size: int
    files: list[FileRecord]
    recommendation: Recommendation


@dataclass(frozen=True)
class EnvironmentInfo:
    os_name: str
    is_wsl: bool
    home: Path
    cwd: Path
    system_exclusions: list[Path] = field(default_factory=list)


@dataclass(frozen=True)
class ScanSummary:
    scanned_files: int
    duplicate_groups: int
    reclaimable_bytes: int


@dataclass(frozen=True)
class LargeFileResult:
    path: Path
    size: int
    modified_at: datetime | None


@dataclass(frozen=True)
class OrphanFileResult:
    path: Path
    size: int
    accessed_at: datetime | None
    modified_at: datetime | None


@dataclass(frozen=True)
class TypeBucket:
    category: str
    file_count: int
    total_size: int
    percentage: float
