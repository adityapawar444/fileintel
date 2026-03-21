from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from fileintel.app.scan_orchestrator import ScanOrchestrator
from fileintel.domain.errors import FileIntelError
from fileintel.infra.env_detector import EnvironmentDetector
from fileintel.infra.session_store import SessionStore
from fileintel.services.action_service import OperationSummary
from fileintel.services.action_service import execute_delete
from fileintel.services.action_service import execute_move
from fileintel.services.action_service import resolve_targets
from fileintel.services.metadata_scanner import MetadataScanner
from fileintel.services.report_service import ReportService

EntityType = Literal["group", "large", "orphan"]


def assign_stable_indices(results: list[dict[str, object]]) -> list[dict[str, object]]:
    indexed: list[dict[str, object]] = []
    for index, result in enumerate(results, start=1):
        item = dict(result)
        item["index"] = index
        indexed.append(item)
    return indexed


def _sort_scan_groups(
    groups: list[dict[str, object]],
    *,
    sort_key: str,
) -> list[dict[str, object]]:
    ordered = list(groups)
    if sort_key == "size":
        ordered.sort(
            key=lambda row: (
                int(row.get("file_size", 0)),
                int(row.get("reclaimable", 0)),
            ),
            reverse=True,
        )
    elif sort_key == "count":
        ordered.sort(
            key=lambda row: (
                int(row.get("files_count", 0)),
                int(row.get("reclaimable", 0)),
            ),
            reverse=True,
        )
    else:
        ordered.sort(
            key=lambda row: (
                int(row.get("reclaimable", 0)),
                int(row.get("file_size", 0)),
            ),
            reverse=True,
        )
    return ordered


def scan_path(
    path: str,
    *,
    follow_symlinks: bool = False,
    allow_host_access: bool = False,
    include_system: bool = False,
    sort: str = "reclaimable",
) -> dict[str, Any]:
    root = Path(path)
    detector = EnvironmentDetector()
    env_info = detector.detect()
    detector.validate_scan_path(
        root,
        allow_host_access=allow_host_access,
        include_system=include_system,
    )
    exclusions = [] if include_system else env_info.system_exclusions

    summary, duplicates = ScanOrchestrator().run(
        root=root,
        exclusions=exclusions,
        follow_symlinks=follow_symlinks,
    )

    raw_groups = [
        {
            "full_hash": d.full_hash,
            "file_size": d.file_size,
            "files": [str(f.path) for f in d.files],
            "retain_path": str(d.recommendation.retain_path),
            "delete_candidates": [str(p) for p in d.recommendation.delete_candidates],
            "reasoning": d.recommendation.reasoning,
            "files_count": len(d.files),
            "reclaimable": d.file_size * max(0, len(d.files) - 1),
        }
        for d in duplicates
    ]
    indexed_groups = assign_stable_indices(_sort_scan_groups(raw_groups, sort_key=sort))
    for group in indexed_groups:
        group.pop("files_count", None)
        group.pop("reclaimable", None)

    payload = {
        "scan_path": str(root),
        "environment": {
            "os_name": env_info.os_name,
            "is_wsl": env_info.is_wsl,
        },
        "summary": asdict(summary),
        "duplicate_groups": indexed_groups,
    }
    SessionStore().save_payload("scan", payload)
    return payload


def list_duplicate_groups() -> list[dict[str, Any]]:
    state = SessionStore().load()
    scan_payload = state.get("scan")
    if not isinstance(scan_payload, dict):
        raise FileIntelError("No scan data available. Run scan first.")
    groups = scan_payload.get("duplicate_groups")
    if not isinstance(groups, list):
        raise FileIntelError("No duplicate group data available. Run scan first.")

    output: list[dict[str, Any]] = []
    for group in groups:
        if not isinstance(group, dict):
            continue
        files = group.get("files")
        files_list = [str(item) for item in files] if isinstance(files, list) else []
        file_size = int(group.get("file_size", 0))
        output.append(
            {
                "group_id": int(group.get("index", 0)),
                "files": files_list,
                "reclaimable": file_size * max(0, len(files_list) - 1),
                "retain_path": str(group.get("retain_path", "")),
                "file_size": file_size,
                "delete_candidates": [str(item) for item in group.get("delete_candidates", [])],
                "reasoning": str(group.get("reasoning", "")),
            }
        )
    return output


def get_duplicate_group(group_id: int) -> dict[str, Any]:
    for group in list_duplicate_groups():
        if int(group.get("group_id", 0)) == group_id:
            return group
    raise FileIntelError(f"group item {group_id} not found")


def detect_large_files(
    path: str,
    *,
    min_size: int = 100 * 1024 * 1024,
    limit: int | None = None,
    follow_symlinks: bool = False,
    allow_host_access: bool = False,
    include_system: bool = False,
) -> list[dict[str, Any]]:
    root = Path(path)
    detector = EnvironmentDetector()
    detector.validate_scan_path(
        root,
        allow_host_access=allow_host_access,
        include_system=include_system,
    )
    exclusions = [] if include_system else detector.detect().system_exclusions

    records = MetadataScanner().scan(
        root,
        exclusions=exclusions,
        follow_symlinks=follow_symlinks,
    )
    all_results = ReportService.large_files(records, min_size=min_size, top_n=None)
    indexed = assign_stable_indices([asdict(r) for r in all_results])

    payload = {
        "path": str(root),
        "min_size": min_size,
        "files_found": len(all_results),
        "total_size": sum(result.size for result in all_results),
        "items": indexed,
    }
    SessionStore().save_payload("large", payload)

    items = indexed if not limit or limit < 1 else indexed[:limit]
    output: list[dict[str, Any]] = []
    for item in items:
        size = int(item.get("size", 0))
        output.append(
            {
                "index": int(item.get("index", 0)),
                "path": str(item.get("path", "")),
                "size": size,
                "severity": large_file_severity(size),
            }
        )
    return output


def get_cached_large_files() -> list[dict[str, Any]]:
    state = SessionStore().load()
    payload = state.get("large")
    if not isinstance(payload, dict):
        raise FileIntelError("No large-file data available. Run large detection first.")
    items = payload.get("items")
    if not isinstance(items, list):
        raise FileIntelError("No large-file data available. Run large detection first.")

    output: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        size = int(item.get("size", 0))
        output.append(
            {
                "index": int(item.get("index", 0)),
                "path": str(item.get("path", "")),
                "size": size,
                "severity": large_file_severity(size),
            }
        )
    return output


def run_delete(entity_type: EntityType, identifier: int, *, confirm: bool) -> OperationSummary:
    targets = resolve_targets(
        SessionStore().load(),
        entity_type=entity_type,
        identifiers=[str(identifier)],
    )
    return execute_delete(targets, confirm=confirm)


def run_move(
    entity_type: EntityType,
    identifier: int,
    *,
    destination: str,
    confirm: bool,
) -> OperationSummary:
    targets = resolve_targets(
        SessionStore().load(),
        entity_type=entity_type,
        identifiers=[str(identifier)],
    )
    return execute_move(targets, destination=Path(destination).expanduser(), confirm=confirm)


def large_file_severity(size: int) -> str:
    if size >= 1024 * 1024 * 1024:
        return "high"
    if size >= 250 * 1024 * 1024:
        return "medium"
    return "low"
