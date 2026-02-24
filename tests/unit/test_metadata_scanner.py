from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fileintel.domain.models import FileRecord
from fileintel.services.metadata_scanner import MetadataScanner


class _FakeFSAdapter:
    def __init__(self, files: list[Path], records: dict[Path, FileRecord | None]) -> None:
        self._files = files
        self._records = records

    def iter_files(self, root: Path, exclusions: list[Path], follow_symlinks: bool = False):  # type: ignore[no-untyped-def]
        for file_path in self._files:
            yield file_path

    def file_record(self, path: Path) -> FileRecord | None:
        return self._records.get(path)


class _FakeProgress:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, int | None]] = []

    def update(self, phase: str, count: int, total: int | None = None) -> None:
        self.calls.append((phase, count, total))


def _record(path: Path) -> FileRecord:
    now = datetime.now(tz=timezone.utc)
    return FileRecord(
        path=path,
        size=1,
        created_at=now,
        modified_at=now,
        accessed_at=now,
        extension=path.suffix.lower(),
    )


def test_count_files_counts_all_iterated_files() -> None:
    files = [Path("/tmp/a.txt"), Path("/tmp/b.txt"), Path("/tmp/c.txt")]
    scanner = MetadataScanner(fs_adapter=_FakeFSAdapter(files=files, records={}))

    total = scanner.count_files(root=Path("/tmp"), exclusions=[])

    assert total == 3


def test_count_files_emits_per_file_progress_updates() -> None:
    files = [Path(f"/tmp/{i}.txt") for i in range(300)]
    scanner = MetadataScanner(fs_adapter=_FakeFSAdapter(files=files, records={}))
    progress = _FakeProgress()

    total = scanner.count_files(root=Path("/tmp"), exclusions=[], progress=progress)

    assert total == 300
    assert len(progress.calls) == 300
    assert progress.calls[0] == ("scan", 1, None)
    assert progress.calls[-1] == ("scan", 300, None)


def test_scan_updates_progress_with_total_for_each_record() -> None:
    files = [Path("/tmp/a.txt"), Path("/tmp/b.txt"), Path("/tmp/c.txt")]
    records = {
        files[0]: _record(files[0]),
        files[1]: None,
        files[2]: _record(files[2]),
    }
    scanner = MetadataScanner(fs_adapter=_FakeFSAdapter(files=files, records=records))
    progress = _FakeProgress()

    scanned = scanner.scan(
        root=Path("/tmp"),
        exclusions=[],
        progress=progress,
        total=3,
    )

    assert len(scanned) == 2
    assert progress.calls == [("scan", 1, 3), ("scan", 2, 3)]
