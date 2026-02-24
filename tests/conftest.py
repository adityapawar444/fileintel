from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import pytest

from fileintel.domain.models import FileRecord


@pytest.fixture()
def file_record_factory() -> Callable[..., FileRecord]:
    def _factory(path: Path, size: int = 10) -> FileRecord:
        now = datetime.now(timezone.utc)
        return FileRecord(
            path=path,
            size=size,
            created_at=now,
            modified_at=now,
            accessed_at=now,
            extension=path.suffix.lower(),
        )

    return _factory
