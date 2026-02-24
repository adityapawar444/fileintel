from __future__ import annotations

from pathlib import Path

from fileintel.domain.models import DuplicateGroup, ScanSummary
from fileintel.infra.progress import ProgressReporter
from fileintel.infra.sqlite_repo import SQLiteRepository
from fileintel.services.duplicate_service import DuplicateService
from fileintel.services.hash_service import HashService
from fileintel.services.metadata_scanner import MetadataScanner


class ScanOrchestrator:
    def __init__(
        self,
        scanner: MetadataScanner | None = None,
        hash_service: HashService | None = None,
    ) -> None:
        self._scanner = scanner or MetadataScanner()
        self._hash_service = hash_service or HashService()

    def run(
        self,
        root: Path,
        *,
        exclusions: list[Path],
        follow_symlinks: bool = False,
        folder_priority: list[Path] | None = None,
        progress: ProgressReporter | None = None,
    ) -> tuple[ScanSummary, list[DuplicateGroup]]:
        repo = SQLiteRepository()
        try:
            scan_total: int | None = None
            if progress:
                progress.start("scan")
                progress.status("scan", "counting files", force=True)
                scan_total = self._scanner.count_files(
                    root=root,
                    exclusions=exclusions,
                    follow_symlinks=follow_symlinks,
                    progress=progress,
                )
                progress.update("scan", count=0, total=scan_total)
            records = self._scanner.scan(
                root=root,
                exclusions=exclusions,
                follow_symlinks=follow_symlinks,
                progress=progress,
                total=scan_total,
            )
            if progress:
                progress.done("scan", count=len(records), total=scan_total)
            repo.insert_records(records)

            partial_candidates = repo.fetch_size_collision_rows()
            if progress:
                progress.start("hash-partial", total=len(partial_candidates))
                progress.status("hash-partial", "hashing candidates", force=True)
            partial_updates = self._hash_service.hash_partial_rows(partial_candidates, progress=progress)
            if progress:
                progress.done("hash-partial", count=len(partial_candidates), total=len(partial_candidates))
            repo.update_partial_hashes(partial_updates)

            full_candidates = repo.fetch_partial_collision_rows()
            if progress:
                progress.start("hash-full", total=len(full_candidates))
                progress.status("hash-full", "hashing candidates", force=True)
            full_updates = self._hash_service.hash_full_rows(full_candidates, progress=progress)
            if progress:
                progress.done("hash-full", count=len(full_candidates), total=len(full_candidates))
            repo.update_full_hashes(full_updates)

            duplicates = DuplicateService(repo).duplicate_groups(folder_priority=folder_priority)
            summary = ScanSummary(
                scanned_files=repo.count_files(),
                duplicate_groups=len(duplicates),
                reclaimable_bytes=repo.reclaimable_bytes(),
            )
            return summary, duplicates
        finally:
            repo.close()
