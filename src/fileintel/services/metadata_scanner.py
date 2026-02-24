from __future__ import annotations

from pathlib import Path

from fileintel.domain.models import FileRecord
from fileintel.infra.progress import ProgressReporter
from fileintel.infra.fs_adapter import FileSystemAdapter


class MetadataScanner:
    def __init__(self, fs_adapter: FileSystemAdapter | None = None) -> None:
        self._fs = fs_adapter or FileSystemAdapter()

    def count_files(
        self,
        root: Path,
        exclusions: list[Path],
        follow_symlinks: bool = False,
        progress: ProgressReporter | None = None,
    ) -> int:
        count = 0
        for _ in self._fs.iter_files(
            root=root,
            exclusions=exclusions,
            follow_symlinks=follow_symlinks,
        ):
            count += 1
            if progress:
                progress.update("scan", count=count, total=None)
        return count

    def scan(
        self,
        root: Path,
        exclusions: list[Path],
        follow_symlinks: bool = False,
        progress: ProgressReporter | None = None,
        total: int | None = None,
    ) -> list[FileRecord]:
        records: list[FileRecord] = []
        count = 0
        for path in self._fs.iter_files(root=root, exclusions=exclusions, follow_symlinks=follow_symlinks):
            if progress and getattr(progress, "verbose", False):
                progress.log_file("scan", path)
            record = self._fs.file_record(path)
            if record is not None:
                records.append(record)
                count += 1
                if progress:
                    progress.update("scan", count, total=total)
        return records
