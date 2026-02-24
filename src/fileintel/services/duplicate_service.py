from __future__ import annotations

from pathlib import Path

from fileintel.domain.models import DuplicateGroup
from fileintel.domain.policies import choose_retention_recommendation
from fileintel.infra.sqlite_repo import SQLiteRepository


class DuplicateService:
    def __init__(self, repo: SQLiteRepository) -> None:
        self._repo = repo

    def duplicate_groups(self, folder_priority: list[Path] | None = None) -> list[DuplicateGroup]:
        groups: list[DuplicateGroup] = []
        for full_hash in self._repo.duplicate_hashes():
            files = self._repo.files_for_hash(full_hash)
            if len(files) < 2:
                continue
            recommendation = choose_retention_recommendation(files, folder_priority=folder_priority)
            groups.append(
                DuplicateGroup(
                    full_hash=full_hash,
                    file_size=files[0].size,
                    files=files,
                    recommendation=recommendation,
                )
            )
        return groups
