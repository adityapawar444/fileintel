from __future__ import annotations

from pathlib import Path

from fileintel.app.scan_orchestrator import ScanOrchestrator
from fileintel.domain.models import FileRecord


class _FakeScanner:
    def count_files(
        self,
        root: Path,
        exclusions: list[Path],
        follow_symlinks: bool = False,
        progress: object | None = None,
    ) -> int:
        return 0

    def scan(
        self,
        root: Path,
        exclusions: list[Path],
        follow_symlinks: bool = False,
        progress: object | None = None,
        total: int | None = None,
    ) -> list[FileRecord]:
        return []


class _FakeHashService:
    def hash_partial_rows(
        self,
        _rows: list[object],
        progress: object | None = None,
    ) -> list[object]:
        return []

    def hash_full_rows(self, _rows: list[object], progress: object | None = None) -> list[object]:
        return []


class _SpyProgress:
    def __init__(self) -> None:
        self.status_calls: list[tuple[str, str, bool]] = []

    def start(self, phase: str, total: int | None = None) -> None:
        return None

    def status(self, phase: str, detail: str, *, force: bool = False) -> None:
        self.status_calls.append((phase, detail, force))

    def update(self, phase: str, count: int, total: int | None = None) -> None:
        return None

    def done(self, phase: str, count: int | None = None, total: int | None = None) -> None:
        return None


def test_scan_status_for_counting_files_forces_immediate_refresh() -> None:
    progress = _SpyProgress()
    orchestrator = ScanOrchestrator(scanner=_FakeScanner(), hash_service=_FakeHashService())

    orchestrator.run(root=Path("."), exclusions=[], progress=progress)

    assert ("scan", "counting files", True) in progress.status_calls
