from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from send2trash import send2trash

from fileintel.domain.errors import FileIntelError

EntityType = Literal["group", "large", "orphan"]
OPERATION_LOG_PATH = Path("operation.log")


@dataclass(frozen=True)
class ResolvedTarget:
    source: Path
    size: int


@dataclass(frozen=True)
class OperationFailure:
    path: Path
    reason: str


@dataclass(frozen=True)
class OperationSummary:
    files_affected: int
    total_size: int
    success_count: int
    failures: list[OperationFailure]
    dry_run: bool


def resolve_targets(
    state: dict[str, object],
    *,
    entity_type: EntityType,
    identifiers: list[str],
) -> list[ResolvedTarget]:
    if not identifiers:
        raise FileIntelError("at least one identifier is required")
    if entity_type == "group":
        return _resolve_group_targets(state, identifiers)
    if entity_type == "large":
        return _resolve_indexed_targets(state, identifiers, section="large")
    if entity_type == "orphan":
        return _resolve_indexed_targets(state, identifiers, section="orphans")
    raise FileIntelError(f"unsupported entity type '{entity_type}'")


def execute_delete(
    targets: list[ResolvedTarget],
    *,
    confirm: bool,
    permanent: bool = False,
) -> OperationSummary:
    if not confirm:
        return OperationSummary(
            files_affected=len(targets),
            total_size=sum(target.size for target in targets),
            success_count=0,
            failures=[],
            dry_run=True,
        )

    failures: list[OperationFailure] = []
    success_count = 0
    for target in targets:
        try:
            if permanent:
                os.remove(target.source)
            else:
                send2trash(str(target.source))
            _append_operation_log(target.source)
            success_count += 1
        except FileNotFoundError:
            failures.append(OperationFailure(path=target.source, reason="missing"))
        except PermissionError:
            failures.append(OperationFailure(path=target.source, reason="permission denied"))
        except OSError as error:
            failures.append(OperationFailure(path=target.source, reason=str(error)))
    return OperationSummary(
        files_affected=len(targets),
        total_size=sum(target.size for target in targets),
        success_count=success_count,
        failures=failures,
        dry_run=False,
    )


def _append_operation_log(path: Path) -> None:
    with OPERATION_LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(f"{path}\n")


def execute_move(
    targets: list[ResolvedTarget],
    *,
    destination: Path,
    confirm: bool,
) -> OperationSummary:
    if not confirm:
        return OperationSummary(
            files_affected=len(targets),
            total_size=sum(target.size for target in targets),
            success_count=0,
            failures=[],
            dry_run=True,
        )

    failures: list[OperationFailure] = []
    success_count = 0
    destination.mkdir(parents=True, exist_ok=True)

    for target in targets:
        try:
            final_path = _resolve_conflict(destination, target.source.name)
            os.replace(target.source, final_path)
            success_count += 1
        except FileNotFoundError:
            failures.append(OperationFailure(path=target.source, reason="missing"))
        except PermissionError:
            failures.append(OperationFailure(path=target.source, reason="permission denied"))
        except OSError as error:
            failures.append(OperationFailure(path=target.source, reason=str(error)))
    return OperationSummary(
        files_affected=len(targets),
        total_size=sum(target.size for target in targets),
        success_count=success_count,
        failures=failures,
        dry_run=False,
    )


def _resolve_group_targets(state: dict[str, object], identifiers: list[str]) -> list[ResolvedTarget]:
    scan_payload = state.get("scan")
    if not isinstance(scan_payload, dict):
        raise FileIntelError("No scan data available. Run 'fileintel scan' first.")
    groups = scan_payload.get("duplicate_groups")
    if not isinstance(groups, list):
        raise FileIntelError("No scan data available. Run 'fileintel scan' first.")

    targets: list[ResolvedTarget] = []
    for raw_id in identifiers:
        group_id = _parse_identifier(raw_id, entity_type="group")
        group = next(
            (
                entry
                for entry in groups
                if isinstance(entry, dict) and int(entry.get("index", 0)) == group_id
            ),
            None,
        )
        if not isinstance(group, dict):
            raise FileIntelError(f"group item {group_id} not found")
        file_size = int(group.get("file_size", 0))
        candidates = group.get("delete_candidates")
        if not isinstance(candidates, list):
            candidates = []
        for path in candidates:
            targets.append(ResolvedTarget(source=Path(str(path)), size=file_size))
    return _dedupe_targets(targets)


def _resolve_indexed_targets(
    state: dict[str, object],
    identifiers: list[str],
    *,
    section: str,
) -> list[ResolvedTarget]:
    payload = state.get(section)
    if not isinstance(payload, dict):
        command = "orphans" if section == "orphans" else section
        raise FileIntelError(f"No {section.rstrip('s')} data available. Run 'fileintel {command}' first.")
    items = payload.get("items")
    if not isinstance(items, list):
        command = "orphans" if section == "orphans" else section
        raise FileIntelError(f"No {section.rstrip('s')} data available. Run 'fileintel {command}' first.")

    targets: list[ResolvedTarget] = []
    total = len(items)
    for raw_id in identifiers:
        index = _parse_identifier(raw_id, entity_type=section.rstrip("s"))
        if index > total:
            raise FileIntelError(f"{section.rstrip('s')} item {index} not found (valid range: 1-{total})")
        item = next(
            (
                entry
                for entry in items
                if isinstance(entry, dict) and int(entry.get("index", 0)) == index
            ),
            None,
        )
        if not isinstance(item, dict):
            raise FileIntelError(f"{section.rstrip('s')} item {index} not found")
        targets.append(
            ResolvedTarget(
                source=Path(str(item.get("path", "-"))),
                size=int(item.get("size", 0)),
            )
        )
    return _dedupe_targets(targets)


def _dedupe_targets(targets: list[ResolvedTarget]) -> list[ResolvedTarget]:
    seen: set[Path] = set()
    deduped: list[ResolvedTarget] = []
    for target in targets:
        if target.source in seen:
            continue
        seen.add(target.source)
        deduped.append(target)
    return deduped


def _resolve_conflict(destination: Path, original_name: str) -> Path:
    candidate = destination / original_name
    if not candidate.exists():
        return candidate
    stem = Path(original_name).stem
    suffix = Path(original_name).suffix
    index = 1
    while True:
        numbered = destination / f"{stem} ({index}){suffix}"
        if not numbered.exists():
            return numbered
        index += 1


def _parse_identifier(identifier: str, *, entity_type: str) -> int:
    try:
        value = int(identifier)
    except ValueError as error:
        raise FileIntelError(f"{entity_type} identifier must be a number") from error
    if value < 1:
        raise FileIntelError(f"{entity_type} identifier must be >= 1")
    return value
