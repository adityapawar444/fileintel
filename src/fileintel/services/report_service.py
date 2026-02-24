from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fileintel.cli_formatter import render as render_cli_text
from fileintel.domain.models import FileRecord, LargeFileResult, OrphanFileResult, TypeBucket
from fileintel.domain.policies import category_for_extension


class ReportService:
    @staticmethod
    def render_json(payload: object) -> str:
        return json.dumps(payload, indent=2, default=_json_default)

    @staticmethod
    def render_text(
        command: str,
        payload: object,
        *,
        options: dict[str, object] | None = None,
    ) -> str:
        return render_cli_text(command, payload, options=options)

    @staticmethod
    def now_utc() -> datetime:
        return datetime.now(UTC)

    @staticmethod
    def large_files(
        records: list[FileRecord], *, min_size: int, top_n: int | None = None
    ) -> list[LargeFileResult]:
        filtered = [r for r in records if r.size >= min_size]
        filtered.sort(key=lambda r: r.size, reverse=True)
        if top_n is not None and top_n > 0:
            filtered = filtered[:top_n]
        return [
            LargeFileResult(path=r.path, size=r.size, modified_at=r.modified_at)
            for r in filtered
        ]

    @staticmethod
    def orphan_files(
        records: list[FileRecord],
        *,
        not_accessed_days: int | None,
        not_modified_days: int | None,
        min_size: int,
    ) -> list[OrphanFileResult]:
        now = datetime.now(UTC)
        access_cutoff = (
            now - timedelta(days=not_accessed_days)
            if not_accessed_days is not None
            else None
        )
        modify_cutoff = (
            now - timedelta(days=not_modified_days)
            if not_modified_days is not None
            else None
        )

        orphans: list[OrphanFileResult] = []
        for r in records:
            if r.size < min_size:
                continue
            if access_cutoff and (r.accessed_at is None or r.accessed_at > access_cutoff):
                continue
            if modify_cutoff and (r.modified_at is None or r.modified_at > modify_cutoff):
                continue
            orphans.append(
                OrphanFileResult(
                    path=r.path,
                    size=r.size,
                    accessed_at=r.accessed_at,
                    modified_at=r.modified_at,
                )
            )
        return orphans

    @staticmethod
    def type_breakdown(records: list[FileRecord]) -> list[TypeBucket]:
        counts: dict[str, int] = {}
        sizes: dict[str, int] = {}
        total_size = sum(r.size for r in records)

        for r in records:
            category = category_for_extension(r.extension)
            counts[category] = counts.get(category, 0) + 1
            sizes[category] = sizes.get(category, 0) + r.size

        buckets: list[TypeBucket] = []
        for category in sorted(counts.keys()):
            size = sizes[category]
            percentage = (size / total_size * 100.0) if total_size else 0.0
            buckets.append(
                TypeBucket(
                    category=category,
                    file_count=counts[category],
                    total_size=size,
                    percentage=round(percentage, 2),
                )
            )
        return buckets


def _json_default(value: object) -> str | dict[str, object]:
    if isinstance(value, (Path, datetime)):
        return str(value)
    return asdict(value)
