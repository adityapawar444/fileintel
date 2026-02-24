from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from fileintel.domain.models import FileRecord
from fileintel.domain.policies import is_path_excluded


class FileSystemAdapter:
    """Filesystem operations isolated behind an adapter."""

    def iter_files(
        self,
        root: Path,
        exclusions: list[Path],
        follow_symlinks: bool = False,
    ) -> Iterator[Path]:
        stack: list[Path] = [root]

        while stack:
            current = stack.pop()
            try:
                with os.scandir(current) as entries:
                    children = sorted(entries, key=lambda e: e.path)
            except (OSError, PermissionError):
                continue

            for entry in children:
                path = Path(entry.path)
                if is_path_excluded(path, exclusions):
                    continue
                try:
                    is_dir = entry.is_dir(follow_symlinks=follow_symlinks)
                    is_file = entry.is_file(follow_symlinks=follow_symlinks)
                except (OSError, PermissionError):
                    continue

                if is_dir:
                    stack.append(path)
                elif is_file:
                    yield path

    def file_record(self, path: Path) -> FileRecord | None:
        try:
            stat = path.stat()
        except (FileNotFoundError, OSError, PermissionError):
            return None

        return FileRecord(
            path=path.resolve(),
            size=stat.st_size,
            created_at=datetime.fromtimestamp(stat.st_ctime, tz=timezone.utc),
            modified_at=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
            accessed_at=datetime.fromtimestamp(stat.st_atime, tz=timezone.utc),
            extension=path.suffix.lower(),
        )
